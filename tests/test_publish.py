"""Checks, data preparation and the full publish task against FakeGraph."""

import math
import os
import tempfile
import unittest
from unittest import mock

from qgis_env import app

app()

from osgeo import gdal, osr  # noqa: E402
from qgis.core import QgsFeature, QgsGeometry, QgsRasterLayer, QgsVectorLayer  # noqa: E402

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import checks, prepare, publisher, wms  # noqa: E402
from geopublisher.core.client import GraphClient  # noqa: E402
from geopublisher.core.publisher import PublishJob, PublishTask  # noqa: E402

BOWTIE = "POLYGON((0 0, 1 1, 1 0, 0 1, 0 0))"  # self-intersecting = invalid


def make_vector_layer(with_invalid=True):
    layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=name:string", "Natura 2000", "memory")
    feats = []
    for i, wkt in enumerate(["POLYGON((10 45, 11 45, 11 46, 10 46, 10 45))"] + ([BOWTIE] if with_invalid else [])):
        f = QgsFeature(layer.fields())
        f.setAttributes([f"site {i}"])
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    layer.updateExtents()
    return layer


def make_raster(path, epsg=4326, dtype=gdal.GDT_Int16, size=600, nodata=(-9999,), fill=(5,), transform=None):
    """One band per nodata value; fill: the value of each band (the left half, when it's a pair
    (left, right))."""
    ds = gdal.GetDriverByName("GTiff").Create(path, size, size, len(nodata), dtype, ["COMPRESS=LZW"])
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(epsg)
    ds.SetProjection(srs.ExportToWkt())
    ds.SetGeoTransform(transform or ([24.0, 0.001, 0, 46.0, 0, -0.001] if epsg == 4326
                                     else [2.6e6, 10, 0, 5.8e6, 0, -10]))
    for i, (value, filled) in enumerate(zip(nodata, fill)):
        band = ds.GetRasterBand(i + 1)
        if value is not None:
            band.SetNoDataValue(value)
        left, right = filled if isinstance(filled, tuple) else (filled, filled)
        band.Fill(right)
        band.WriteRaster(0, 0, size // 2, size, bytes(gdal.GetDataTypeSize(dtype) // 8 * (size // 2) * size)
                         if left == 0 else _pixels(left, dtype, size // 2 * size))
    ds = None
    return path


def _pixels(value, dtype, count):
    import struct
    code = {gdal.GDT_Byte: "B", gdal.GDT_Int16: "h", gdal.GDT_Float32: "f", gdal.GDT_Float64: "d"}[dtype]
    return struct.pack(f"<{count}{code}", *([value] * count))


class CheckTest(unittest.TestCase):
    def test_vector_checks(self):
        result = checks.check_vector(make_vector_layer())
        texts = " ".join(c.text for c in result)
        self.assertFalse(checks.has_errors(result))
        self.assertIn("1 invalid geometries will be repaired", texts)
        self.assertIn("reprojected", texts)

    def test_empty_layer_blocks(self):
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "empty", "memory")
        self.assertTrue(checks.has_errors(checks.check_vector(layer)))

    def test_raster_needs_conversion(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "dem.tif"))
        problems = checks.graph_raster_problems(path)
        for expected in ("DEFLATE compression", "Float32 values", "NaN as nodata", "EPSG:3857", "overviews"):
            self.assertIn(expected, problems)
        result = checks.check_raster(QgsRasterLayer(path, "dem"))
        self.assertFalse(checks.has_errors(result))
        texts = " ".join(c.text for c in result)
        self.assertIn("reprojected from EPSG:4326", texts)
        self.assertIn("stored as Float32", texts)
        self.assertNotIn("NoData", texts)
        self.assertEqual({c.code for c in result if "Float32" in c.text or "EPSG:3857 only" in c.text}, {"upload"})

    def test_nodata_marker_without_nodata(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "dem.tif"), nodata=(None,), fill=((-9999, 5),))
        layer = QgsRasterLayer(path, "dem")
        warnings = [c.text for c in checks.check_raster(layer) if c.level == "warning"]
        self.assertTrue(any("lowest value is -9999" in t for t in warnings), warnings)

    def test_all_nodata_raster(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "empty.tif"), fill=(-9999,))
        texts = " ".join(c.text for c in checks.check_raster(QgsRasterLayer(path, "empty")))
        self.assertIn("may be all NoData", texts)
        with self.assertRaisesRegex(RuntimeError, "no data"):
            prepare.prepare_raster(path, os.path.join(tempfile.mkdtemp(), "out.tif"))

    def test_float64_beyond_float32(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "big.tif"), dtype=gdal.GDT_Float64, fill=((1e39, 5.0),))
        warnings = [c.text for c in checks.check_raster(QgsRasterLayer(path, "big")) if c.level == "warning"]
        self.assertTrue(any("infinite" in t for t in warnings), warnings)

    def test_colour_table_is_lost(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "rp.tif"), dtype=gdal.GDT_Byte, nodata=(0,),
                           fill=((10, 50),))
        ds = gdal.Open(path, gdal.GA_Update)
        table = gdal.ColorTable()
        table.SetColorEntry(10, (255, 0, 0, 255))
        ds.GetRasterBand(1).SetRasterColorTable(table)
        ds = None
        warnings = [c.text for c in checks.check_raster(QgsRasterLayer(path, "rp")) if c.level == "warning"]
        self.assertTrue(any("colour table" in t for t in warnings), warnings)

    def test_beyond_mercator_latitudes(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "arctic.tif"), size=100,
                           transform=[0.0, 0.5, 0, 90.0, 0, -0.5])
        warnings = [c.text for c in checks.check_raster(QgsRasterLayer(path, "arctic")) if c.level == "warning"]
        self.assertTrue(any("85°" in t for t in warnings), warnings)

    def test_large_raster_estimate_counts_conversion(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "dem.tif"))
        with mock.patch.object(checks, "LARGE_RASTER_PIXELS_BYTES", 1):
            warnings = [c.text for c in checks.check_raster(QgsRasterLayer(path, "dem")) if c.level == "warning"]
        self.assertTrue(any("after conversion" in t for t in warnings), warnings)



class PrepareTest(unittest.TestCase):
    def test_raster_conversion_passes_graph_rules(self):
        tmp = tempfile.mkdtemp()
        src = make_raster(os.path.join(tmp, "dem.tif"))
        out = prepare.prepare_raster(src, os.path.join(tmp, "out.tif"))
        self.assertEqual(checks.graph_raster_problems(out), [])
        ds = gdal.Open(out)
        band = ds.GetRasterBand(1)
        self.assertTrue(math.isnan(band.GetNoDataValue()))
        self.assertIsNotNone(band.GetMetadataItem("STATISTICS_VALID_PERCENT"))
        self.assertGreater(band.GetOverviewCount(), 0)
        # Already conforming: used as is, no second conversion.
        self.assertEqual(prepare.prepare_raster(out, os.path.join(tmp, "again.tif"), local_file=out), out)

    def test_graph_refuses_rasters_without_data(self):
        tmp = tempfile.mkdtemp()
        out = prepare.prepare_raster(make_raster(os.path.join(tmp, "dem.tif")), os.path.join(tmp, "out.tif"))
        ds = gdal.Open(out, gdal.GA_Update)
        ds.GetRasterBand(1).SetMetadataItem("STATISTICS_VALID_PERCENT", "0")
        ds = None
        self.assertEqual(checks.graph_raster_problems(out), ["pixels with data"])

    def test_crs_that_only_looks_like_3857(self):
        tmp = tempfile.mkdtemp()
        out = prepare.prepare_raster(make_raster(os.path.join(tmp, "dem.tif")), os.path.join(tmp, "out.tif"))
        ds = gdal.Open(out, gdal.GA_Update)
        srs = osr.SpatialReference()
        srs.ImportFromProj4("+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=0 +x_0=0 +y_0=0 +k=1 +units=m "
                            "+nadgrids=@null +wktext +no_defs")
        ds.SetProjection(srs.ExportToWkt())          # no EPSG code in the file
        ds = None
        self.assertEqual(checks.graph_raster_problems(out), ["EPSG:3857"])

    def test_small_raster_still_gets_an_overview(self):
        tmp = tempfile.mkdtemp()
        src = make_raster(os.path.join(tmp, "small.tif"), size=100)
        out = prepare.prepare_raster(src, os.path.join(tmp, "out.tif"))
        self.assertEqual(checks.graph_raster_problems(out), [])

    def test_overview_settings_stay_in_this_thread(self):
        """Overviews use every core, set for the publishing thread only: QGIS draws the map with
        GDAL in other threads meanwhile."""
        tmp = tempfile.mkdtemp()
        prepare.prepare_raster(make_raster(os.path.join(tmp, "dem.tif")), os.path.join(tmp, "out.tif"))
        self.assertIsNone(gdal.GetConfigOption("GDAL_NUM_THREADS"))
        self.assertIsNone(gdal.GetConfigOption("COMPRESS_OVERVIEW"))

    def test_gdal_without_thread_local_settings(self):
        """The GDAL of some QGIS builds (3.42.1 on macOS) has no SetThreadLocalConfigOption in
        Python: the raster is still prepared and the process-wide settings come back as they were."""
        tmp = tempfile.mkdtemp()
        src = make_raster(os.path.join(tmp, "dem.tif"))
        saved = gdal.SetThreadLocalConfigOption
        del gdal.SetThreadLocalConfigOption
        gdal.SetConfigOption("GDAL_NUM_THREADS", "2")
        try:
            out = prepare.prepare_raster(src, os.path.join(tmp, "out.tif"))
            self.assertEqual(gdal.GetConfigOption("GDAL_NUM_THREADS"), "2")
            self.assertIsNone(gdal.GetConfigOption("COMPRESS_OVERVIEW"))
        finally:
            gdal.SetThreadLocalConfigOption = saved
            gdal.SetConfigOption("GDAL_NUM_THREADS", None)
        self.assertEqual(checks.graph_raster_problems(out), [])

    def test_vector_export_repairs_and_reprojects(self):
        layer = make_vector_layer()
        path = os.path.join(tempfile.mkdtemp(), "natura.gpkg")
        prepare.export_vector(layer, layer.fields(), layer.crs(), layer.wkbType(), layer.geometryType(),
                              layer.featureCount(), path, "natura")
        out = QgsVectorLayer(f"{path}|layername=natura", "out", "ogr")
        self.assertTrue(out.isValid())
        self.assertEqual(out.crs().authid(), "EPSG:3857")
        self.assertEqual(out.featureCount(), 2)
        for f in out.getFeatures():
            self.assertTrue(f.geometry().isGeosValid())
            self.assertTrue(f.geometry().isMultipart())


class PublishTaskTest(unittest.TestCase):
    def setUp(self):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        self.client = GraphClient(self.graph.url, "analyst1", "secret")
        self.client.sign_in()

    def tearDown(self):
        self.graph.close()

    def _run(self, job, wms_authcfg=""):
        task = PublishTask(self.client, job, [wms.MapLogin(authcfg=wms_authcfg)] if wms_authcfg else None)
        steps = []
        task.step_changed.connect(lambda s, state, d: steps.append((s, state, d)))
        ok = task.run()
        return ok, task, steps

    def test_import_status_errors_are_retried(self):
        self.graph.status_errors = 2                 # as Graph's web app: a failed poll isn't a failed import
        job = PublishJob.from_layer(make_vector_layer(), "retried", "Retried", [])
        ok, task, steps = self._run(job)
        self.assertTrue(ok, task.error)
        self.assertTrue(task.ready)
        self.assertTrue(any(s == "import" and "retrying" in d for s, _state, d in steps))

    def test_import_stops_waiting_without_failing(self):
        publisher.POLL_ERRORS_S = 0
        self.addCleanup(setattr, publisher, "POLL_ERRORS_S", 5 * 60)
        self.graph.status_errors = 1
        job = PublishJob.from_layer(make_vector_layer(), "unreadable", "Unreadable", [])
        ok, task, steps = self._run(job)
        self.assertTrue(ok, task.error)                 # Graph accepted it and keeps importing
        self.assertFalse(task.ready)
        self.assertEqual(steps[-1][:2], ("import", "warning"))
        self.assertIn("check the Layers tab", steps[-1][2])

    def test_vector_publish_end_to_end(self):
        layer = make_vector_layer()
        job = PublishJob.from_layer(layer, "natura2000-sites", "Natura 2000 sites", ["selection:feature"])
        ok, task, steps = self._run(job)
        self.assertTrue(ok, task.error)
        self.assertIn("natura2000-sites", self.graph.layers)
        values = dict(self.graph.last_upload["fields"])
        self.assertEqual(values["default_style"], "natura2000-sites")
        self.assertEqual(values["keywords"], "selection:feature")
        self.assertEqual(values["input_layer"], "natura2000-sites")
        self.assertEqual(self.graph.last_upload["files"]["file"][0], "natura2000-sites.gpkg")
        self.assertIn("PolygonSymbolizer", self.graph.last_style["params"]["body"])
        self.assertIn(("import", "running", "Imported"), steps)

    def test_style_name_is_made_unique(self):
        self.graph.styles.add("parks")
        job = PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", [])
        ok, task, _ = self._run(job)
        self.assertTrue(ok, task.error)
        self.assertEqual(task.style_used, "parks-2")

    def test_existing_style_is_not_uploaded(self):
        job = PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", [], existing_style="polygon-blue")
        ok, task, _ = self._run(job)
        self.assertTrue(ok, task.error)
        self.assertFalse(any(p.endswith("/publish/style") for _, p in self.graph.requests))

    def test_failed_import_shows_graph_error(self):
        self.graph.import_steps = ["Importing", "Failed"]
        job = PublishJob.from_layer(make_vector_layer(False), "broken", "Broken", [])
        ok, task, steps = self._run(job)
        self.assertFalse(ok)
        self.assertIn("ogr2ogr exited with code 1", task.error)
        self.assertEqual(steps[-1][:2], ("import", "failed"))

    def test_raster_publish_end_to_end(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "flood.tif"))
        layer = QgsRasterLayer(path, "flood")
        job = PublishJob.from_layer(layer, "flood-depth", "Flood depth", ["GeoTIFF"])
        ok, task, _ = self._run(job)
        self.assertTrue(ok, task.error)
        self.assertEqual(self.graph.layers.get("flood-depth"), "raster")
        values = dict(self.graph.last_upload["fields"])
        self.assertEqual(values["srs"], "EPSG:3857")
        uploaded = os.path.join(tempfile.mkdtemp(), "uploaded.tif")
        with open(uploaded, "wb") as f:
            f.write(self.graph.last_upload["files"]["file"][1])
        self.assertEqual(checks.graph_raster_problems(uploaded), [])

    def test_raster_publish_sends_the_map_popup(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "flood.tif"))
        ftl = '<#ftl output_format="JSON">\n<#list features as f>[]<#sep>,</#sep></#list>'
        job = PublishJob.from_layer(QgsRasterLayer(path, "flood"), "flood-rp", "Flood RP", [], ftl=ftl)
        ok, task, steps = self._run(job)
        self.assertTrue(ok, task.error)
        self.assertEqual(dict(self.graph.last_upload["fields"])["ftl"], ftl)
        self.assertEqual(self.graph.layer_ftl["flood-rp"], ftl)
        self.assertEqual(self.graph.layer_keywords["flood-rp"], ["GeoTIFF"])      # Graph adds it
        self.assertIn(("ready", "done", ""), steps)
        self.assertFalse(task.popup_dropped)

    def test_older_graph_drops_the_map_popup(self):
        self.graph.stores_ftl = False                # before Graph task 3211: the field is ignored
        path = make_raster(os.path.join(tempfile.mkdtemp(), "flood.tif"))
        job = PublishJob.from_layer(QgsRasterLayer(path, "flood"), "flood-rp", "Flood RP", [], ftl="<#-- t -->")
        ok, task, steps = self._run(job)
        self.assertTrue(ok, task.error)              # the layer is published, without its popup
        self.assertTrue(task.popup_dropped)
        self.assertTrue(any(s == "ready" and state == "warning" and "didn't store the map popup" in d
                            for s, state, d in steps))

    def test_waits_until_geoserver_serves_the_layer(self):
        self.graph.status_steps["parks"] = [{"ready": False}, {"ready": False}, {"ready": True}]
        ok, task, steps = self._run(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        self.assertTrue(ok, task.error)
        self.assertTrue(task.ready)
        self.assertEqual(len([p for _, p in self.graph.requests if p.endswith("/layers/parks")]), 3)
        self.assertIn(("ready", "done", ""), steps)
        self.assertIn(("map", "info", "not checked, no WMS token saved"), steps)    # no token: not checked
        self.assertFalse(task.on_map)

    def test_failed_on_geoserver_shows_reason(self):
        self.graph.status_steps["parks"] = [{"ready": False, "conditions": [
            {"type": "Failed", "status": "True", "message": "datastore not found"}]}]
        ok, task, steps = self._run(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        self.assertFalse(ok)
        self.assertIn("datastore not found", task.error)
        self.assertEqual(steps[-1][:2], ("ready", "failed"))

    def test_still_pending_after_timeout_is_a_warning(self):
        self.graph.status_steps["parks"] = [{"ready": False}]
        with mock.patch.object(publisher, "READY_TIMEOUT_S", 0):
            ok, task, steps = self._run(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        self.assertTrue(ok, task.error)
        self.assertFalse(task.ready)
        self.assertEqual(steps[-1][:2], ("ready", "warning"))
        self.assertFalse(any(s == "map" for s, _, _ in steps))

    def test_api_token_checks_the_map_with_the_token(self):
        """An API token session checks Graph's map with the token itself: no password manager login."""
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}}
        self.graph.wms_token = "01JTOKEN"
        self.graph.wms_layers = ["GRAPHVECTOR:parks"]
        self.client = GraphClient.with_api_token(self.graph.url, "01JTOKEN")
        self.client.sign_in()
        ok, task, steps = self._run(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []))
        self.assertTrue(ok, task.error)
        self.assertTrue(task.on_map)
        self.assertIn(("map", "done", "GRAPHVECTOR:parks"), steps)

    def test_map_check_falls_back_to_the_saved_wms_token(self):
        """An API token without READ_GEOSERVER: the check after publishing uses the saved WMS token."""
        from geopublisher.core import settings
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        self.graph.wms_token = "WMS-TOKEN"
        self.graph.wms_layers = ["GRAPHVECTOR:parks"]
        self.client = GraphClient.with_api_token(self.graph.url, "01JTOKEN")
        self.client.sign_in()
        saved = settings.save_wms_token(self.graph.url, "WMS-TOKEN")
        task = PublishTask(self.client, PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []),
                           wms.map_logins(self.client, saved))     # the API token, then the saved one
        steps = []
        task.step_changed.connect(lambda s, state, d: steps.append((s, state, d)))
        self.assertTrue(task.run(), task.error)
        self.assertTrue(task.on_map)
        self.assertIn(("map", "done", "GRAPHVECTOR:parks"), steps)

    def test_map_check_ignores_another_workspaces_layer(self):
        """Another workspace's layer with the same name on Graph's shared map isn't this one: the
        check says it isn't on the map yet."""
        from geopublisher.core import settings
        authcfg = settings.save_wms_token(self.graph.url, "WMS-TOKEN")
        self.graph.wms_layers = ["OTHER:parks"]
        with mock.patch.object(publisher, "MAP_ATTEMPTS", 1):
            ok, task, steps = self._run(
                PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []), authcfg)
        self.assertTrue(ok, task.error)
        self.assertFalse(task.on_map)
        self.assertEqual(steps[-1], ("map", "warning", "not on the web map yet; it appears after the next refresh"))

    def test_waits_until_the_map_service_lists_it(self):
        from geopublisher.core import settings
        authcfg = settings.save_wms_token(self.graph.url, "WMS-TOKEN")
        calls = []

        def find_layer(*args, **kwargs):
            calls.append(args)
            self.graph.wms_layers = ["GRAPHVECTOR:parks"] if len(calls) == 3 else []
            return real_find_layer(*args, **kwargs)
        real_find_layer = publisher.wms.find_layer
        with mock.patch.object(publisher.wms, "find_layer", find_layer):
            ok, task, steps = self._run(
                PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []), authcfg)
        self.assertTrue(ok, task.error)
        self.assertTrue(task.on_map)
        self.assertEqual(len(calls), 3)
        self.assertIn(("map", "done", "GRAPHVECTOR:parks"), steps)

        self.graph.wms_layers = []                                   # never listed: gives up after 6
        del self.graph.layers["parks"]
        ok, task, steps = self._run(PublishJob.from_layer(make_vector_layer(False), "parks", "Parks", []), authcfg)
        self.assertTrue(ok, task.error)
        self.assertFalse(task.on_map)
        self.assertEqual(steps[-1][:2], ("map", "warning"))


if __name__ == "__main__":
    unittest.main()
