"""Rasters from the cloud (read like S3/Azure/GCS via HTTP ranges), GeoPackage rasters,
the QGIS-export fallback (used for PostGIS rasters), and refused sources."""

import os
import tempfile
import unittest
from unittest import mock

from qgis_env import app, close_widget

app()

from osgeo import gdal  # noqa: E402
from qgis.core import QgsRasterLayer, QgsVectorLayer  # noqa: E402

from fake_graph import FakeGraph, RangeFileServer  # noqa: E402
from geopublisher.core import checks, publisher, raster_source, vector_source  # noqa: E402
from geopublisher.core.client import GraphClient, GraphError  # noqa: E402
from geopublisher.core.publisher import PublishJob, PublishTask  # noqa: E402
from test_publish import make_raster, make_vector_layer  # noqa: E402


def fake_layer(provider, source):
    layer = mock.MagicMock(spec=QgsRasterLayer)
    layer.providerType.return_value = provider
    layer.source.return_value = source
    return layer


class SourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        cls.folder = tempfile.mkdtemp()
        make_raster(os.path.join(cls.folder, "dem.tif"))
        cls.files = RangeFileServer(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.files.close()

    def setUp(self):
        self.graph = FakeGraph()
        self.client = GraphClient(self.graph.url, "analyst1", "secret")
        self.client.sign_in()

    def tearDown(self):
        self.graph.close()

    def _publish(self, layer, name):
        job = PublishJob.from_layer(layer, name, name.title(), ["GeoTIFF"])
        task = PublishTask(self.client, job)
        ok = task.run()
        self.assertTrue(ok, task.error)
        uploaded = os.path.join(tempfile.mkdtemp(), "uploaded.tif")
        with open(uploaded, "wb") as f:
            f.write(self.graph.last_upload["files"]["file"][1])
        self.assertEqual(checks.graph_raster_problems(uploaded), [])
        return job

    def test_cloud_geotiff(self):
        layer = QgsRasterLayer(f"/vsicurl/{self.files.url}/dem.tif", "dem", "gdal")
        self.assertTrue(layer.isValid())
        result = checks.check_raster(layer)
        self.assertFalse(checks.has_errors(result), result)
        self.assertIn("GeoTIFF on web (https)", result[0].text)
        job = self._publish(layer, "cloud-dem")
        self.assertEqual(job.raster["source"].reader, "gdal")
        self.assertEqual(job.raster["source"].local_file, "")

    def test_geopackage_raster(self):
        gpkg = os.path.join(tempfile.mkdtemp(), "elevation.gpkg")
        gdal.Translate(gpkg, os.path.join(self.folder, "dem.tif"), format="GPKG",
                       outputType=gdal.GDT_Float32, creationOptions=["RASTER_TABLE=elevation"])
        layer = QgsRasterLayer(f"GPKG:{gpkg}:elevation", "elevation", "gdal")
        self.assertTrue(layer.isValid())
        result = checks.check_raster(layer)
        self.assertFalse(checks.has_errors(result), result)
        self.assertIn("GeoPackage on disk", result[0].text)
        self._publish(layer, "gpkg-elevation")

    def _vrt(self):
        """A VRT mosaic of two GeoTIFFs, next to them."""
        tmp = tempfile.mkdtemp()
        dem = gdal.Open(os.path.join(self.folder, "dem.tif"))
        width = dem.RasterXSize // 2
        for i, name in enumerate(("west.tif", "east.tif")):
            gdal.Translate(os.path.join(tmp, name), dem, srcWin=[i * width, 0, width, dem.RasterYSize])
        vrt = os.path.join(tmp, "mosaic.vrt")
        gdal.BuildVRT(vrt, [os.path.join(tmp, "west.tif"), os.path.join(tmp, "east.tif")]).FlushCache()
        return vrt

    def test_vrt(self):
        layer = QgsRasterLayer(self._vrt(), "mosaic", "gdal")
        self.assertTrue(layer.isValid())
        result = checks.check_raster(layer)
        self.assertFalse(checks.has_errors(result), result)
        self.assertIn("VRT of 2 files on disk", result[0].text)
        self.assertIn("Will be converted", " ".join(c.text for c in result))     # never uploaded as is
        job = self._publish(layer, "mosaic")
        self.assertEqual(job.raster["source"].local_file, "")

    def test_vrt_with_a_missing_file(self):
        vrt = self._vrt()
        layer = QgsRasterLayer(vrt, "mosaic", "gdal")
        os.remove(os.path.join(os.path.dirname(vrt), "east.tif"))
        with self.assertRaisesRegex(raster_source.UnsupportedSource, "can't be read: east.tif"):
            raster_source.resolve(layer)

    def test_vrt_is_never_published_in_place(self):
        layer = QgsRasterLayer(self._vrt(), "mosaic", "gdal")
        with mock.patch.object(raster_source, "_azure_blob", return_value=("geopublisher", "mosaic.vrt")):
            source = raster_source.resolve(layer)
        self.assertEqual((source.azure_container, source.azure_key), ("", ""))

    def test_local_conforming_geotiff_is_uploaded_as_is(self):
        tmp = tempfile.mkdtemp()
        from geopublisher.core import prepare
        ready = prepare.prepare_raster(os.path.join(self.folder, "dem.tif"), os.path.join(tmp, "ready.tif"))
        layer = QgsRasterLayer(ready, "ready", "gdal")
        self.assertIn("Already in the server's format", " ".join(c.text for c in checks.check_raster(layer)))
        with open(ready, "rb") as f:
            original = f.read()
        self._publish(layer, "ready")
        self.assertEqual(self.graph.last_upload["files"]["file"][1], original)

    def test_gdal_exceptions_on(self):
        """gdal.UseExceptions() is process-wide; QGIS or another plugin may have turned it on."""
        gdal.UseExceptions()
        try:
            missing = os.path.join(tempfile.mkdtemp(), "gone.tif")
            make_raster(missing)
            layer = QgsRasterLayer(missing, "gone", "gdal")
            os.remove(missing)
            self.assertEqual(raster_source.resolve(layer).reader, "qgis")
            checks.check_raster(layer)
            self.assertEqual(checks.graph_raster_problems(missing), ["file can't be opened"])

            layer = QgsRasterLayer(f"/vsicurl/{self.files.url}/dem.tif", "dem", "gdal")
            self._publish(layer, "dem-exceptions")
        finally:
            gdal.DontUseExceptions()

    def test_qgis_export_fallback(self):
        """The path used for PostGIS rasters: QGIS writes the pixels, then Graph's conversion runs."""
        layer = QgsRasterLayer(os.path.join(self.folder, "dem.tif"), "dem", "gdal")
        with mock.patch.object(raster_source, "resolve",
                               return_value=raster_source.RasterSource(reader="qgis", description="PostGIS raster")):
            job = self._publish(layer, "db-dem")
        self.assertEqual(job.raster["source"].reader, "qgis")

    def test_map_services_are_refused(self):
        for provider in ("wms", "arcgismapserver"):
            with self.assertRaises(raster_source.UnsupportedSource) as ctx:
                raster_source.resolve(fake_layer(provider, "url=https://example.com/wms"))
            self.assertIn("map or tile service", str(ctx.exception))

    def test_unsupported_format_is_refused(self):
        path = os.path.join(tempfile.mkdtemp(), "dem.img")
        gdal.Translate(path, os.path.join(self.folder, "dem.tif"), format="HFA")
        with self.assertRaises(raster_source.UnsupportedSource) as ctx:
            raster_source.resolve(QgsRasterLayer(path, "img", "gdal"))
        self.assertIn("HFA rasters can't be published yet", str(ctx.exception))
        with self.assertRaises(GraphError):
            PublishJob.from_layer(QgsRasterLayer(path, "img", "gdal"), "img", "Img", [])

    def test_cloud_credentials_are_scoped_to_the_bucket(self):
        layer = fake_layer("gdal", "/vsis3/my-bucket/rasters/dem.tif"
                                   "|credential:AWS_S3_ENDPOINT=s3.wasabisys.com|credential:AWS_REGION=eu-central-2")
        with mock.patch.object(raster_source.gdal, "OpenEx", return_value=None), \
                mock.patch.object(raster_source.gdal, "SetPathSpecificOption") as set_option:
            source = raster_source.resolve(layer)
        # GDAL couldn't open it here, so it falls back to reading through QGIS.
        self.assertEqual(source.reader, "qgis")
        set_option.assert_any_call("/vsis3/my-bucket", "AWS_S3_ENDPOINT", "s3.wasabisys.com")
        set_option.assert_any_call("/vsis3/my-bucket", "AWS_REGION", "eu-central-2")



class InPlaceTest(unittest.TestCase):
    """COGs that stay in Graph's own Azure container: nothing is downloaded or uploaded."""

    def setUp(self):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        self.graph.azure_files = [{"key": "rasters/dem.tif", "size": 1000}]
        self.client = GraphClient(self.graph.url, "analyst1", "secret")
        self.client.sign_in()

    def tearDown(self):
        self.graph.close()

    def test_azure_locations_are_recognised(self):
        parse = raster_source._azure_blob
        self.assertEqual(parse("/vsiaz/", "geopublisher/rasters/dem.tif"), ("geopublisher", "rasters/dem.tif"))
        self.assertEqual(parse("/vsiadls/", "geopublisher/a b.tif"), ("geopublisher", "a b.tif"))
        self.assertEqual(parse("/vsicurl/", "https://acct.blob.core.windows.net/geopublisher/r/a%20b.tif?sv=x"),
                         ("geopublisher", "r/a b.tif"))
        self.assertEqual(parse("/vsis3/", "bucket/dem.tif"), ("", ""))

    def test_matching_graph_container(self):
        source = raster_source.RasterSource(reader="gdal", description="", azure_key="rasters/dem.tif", size=1000)
        files = self.client.azure_files()
        self.assertEqual(raster_source.graph_azure_key(source, files), "rasters/dem.tif")
        source.size = 999   # same key, different file: not Graph's blob
        self.assertEqual(raster_source.graph_azure_key(source, files), "")
        s3 = raster_source.RasterSource(reader="gdal", description="", size=1000)
        self.assertEqual(raster_source.graph_azure_key(s3, files), "")

    def test_publish_in_place_uploads_nothing(self):
        layer = QgsRasterLayer(make_raster(os.path.join(tempfile.mkdtemp(), "dem.tif")), "dem", "gdal")
        job = PublishJob.from_layer(layer, "dem-azure", "DEM", ["GeoTIFF"], azure_key="rasters/dem.tif")
        task = PublishTask(self.client, job)
        steps = []
        task.step_changed.connect(lambda s, state, d: steps.append((s, state, d)))
        self.assertTrue(task.run(), task.error)
        self.assertEqual(self.graph.azure_requests[0]["key"], "rasters/dem.tif")
        self.assertEqual(self.graph.azure_requests[0]["keywords"], "GeoTIFF")
        self.assertFalse(hasattr(self.graph, "last_upload"))
        self.assertIn(("import", "running", "Converting"), steps)
        self.assertEqual(self.graph.layers.get("dem-azure"), "raster")
        self.assertNotIn("ftl", self.graph.azure_requests[0])        # no popup: no field

    def test_publish_in_place_sends_the_map_popup(self):
        layer = QgsRasterLayer(make_raster(os.path.join(tempfile.mkdtemp(), "dem.tif")), "dem", "gdal")
        job = PublishJob.from_layer(layer, "dem-popup", "DEM", [], azure_key="rasters/dem.tif", ftl="<#-- t -->")
        task = PublishTask(self.client, job)
        self.assertTrue(task.run(), task.error)
        self.assertEqual(self.graph.azure_requests[0]["ftl"], "<#-- t -->")
        self.assertEqual(self.client.layer_detail("dem-popup")["ftl"], "<#-- t -->")
        self.assertFalse(task.popup_dropped)

    def test_dialog_offers_in_place_only_for_graph_blobs(self):
        from qgis.core import QgsProject
        from geopublisher.ui import session as session_module
        from geopublisher.ui.publish_tab import PublishTab
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        layer = QgsRasterLayer(make_raster(os.path.join(tempfile.mkdtemp(), "dem.tif")), "dem", "gdal")
        QgsProject.instance().addMapLayer(layer)
        try:
            azure = raster_source.RasterSource(reader="gdal", description="GeoTIFF on Azure Blob",
                                               gdal_path="/vsiaz/geopublisher/rasters/dem.tif",
                                               azure_container="geopublisher", azure_key="rasters/dem.tif", size=1000)
            with mock.patch.object(raster_source, "resolve", return_value=azure):
                dialog = PublishTab(mock.MagicMock())
                self.addCleanup(close_widget, dialog)
                dialog.select_layer(layer)
                self.assertFalse(dialog.data_row.isHidden())
                self.assertEqual(dialog._azure_key, "rasters/dem.tif")
                self.assertTrue(dialog.srs.isEnabled())               # Graph converts Azure files itself
                self.assertNotIn("EPSG:3857 only", dialog.checks_details.text())   # upload-only checks
                dialog.srs.setText("EPSG:4326")
                self.assertTrue(dialog._validate())
                dialog.srs.setText("WGS 84")
                self.assertFalse(dialog._validate())
                dialog.data_upload.setChecked(True)                   # an upload must be EPSG:3857
                self.assertEqual(dialog.srs.text(), "EPSG:3857")
                self.assertFalse(dialog.srs.isEnabled())
                self.assertIn("EPSG:3857 only", dialog.checks_details.text())
                self.assertEqual(self.client.publish_raster_from_azure(
                    "rasters/dem.tif", "dem-4326", "DEM", "raster", [], srs="EPSG:4326"), "az-1")
                self.assertEqual(self.graph.azure_requests[-1]["target_srid"], "4326")
            s3 = raster_source.RasterSource(reader="gdal", description="GeoTIFF on S3",
                                            gdal_path="/vsis3/bucket/dem.tif", size=1000)
            with mock.patch.object(raster_source, "resolve", return_value=s3), \
                    mock.patch.object(checks.raster_source, "resolve", return_value=s3), \
                    mock.patch.object(checks, "graph_raster_problems", return_value=["EPSG:3857"]):
                dialog._last_layer_id = None
                dialog._on_layer_changed(layer)
                self.assertTrue(dialog.data_row.isHidden())
                self.assertIn("a copy of this file will be uploaded", dialog.checks_details.text())
        finally:
            QgsProject.instance().removeAllMapLayers()


class VectorInPlaceTest(unittest.TestCase):
    """Vector files in Graph's own Azure container: Graph imports them from there."""

    def setUp(self):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        self.graph.azure_files = [{"key": "vectors/roads.gpkg", "size": 2000}]
        self.client = GraphClient(self.graph.url, "analyst1", "secret")
        self.client.sign_in()

    def tearDown(self):
        self.graph.close()

    def test_azure_vector_locations(self):
        parse = vector_source.parse
        self.assertEqual(parse("/vsiaz/geopublisher/vectors/roads.gpkg|layername=roads"),
                         ("/vsiaz/", "geopublisher/vectors/roads.gpkg", "roads", ""))
        self.assertEqual(parse("/vsizip//vsiaz/geopublisher/v/roads.zip/roads.shp"),
                         ("/vsiaz/", "geopublisher/v/roads.zip", "", "roads.shp"))
        self.assertEqual(parse("/vsicurl/https://acct.blob.core.windows.net/geopublisher/v/zones.geojson")[1],
                         "https://acct.blob.core.windows.net/geopublisher/v/zones.geojson")
        self.assertIsNone(parse("/vsiaz/geopublisher/v/roads.shp"))           # not a format Graph takes
        self.assertIsNone(parse("/vsis3/bucket/roads.gpkg|layername=roads"))  # not Azure
        self.assertIsNone(parse("/tmp/roads.gpkg|layername=roads"))

    def test_which_layer_of_the_file(self):
        def layer(uri, subset=""):
            lyr = QgsVectorLayer(uri, "x", "ogr")
            if subset:
                lyr.setSubsetString(subset)
            return lyr

        with mock.patch.object(vector_source.gdal, "VSIStatL", return_value=None):
            src = vector_source.resolve(layer("/vsiaz/geopublisher/vectors/roads.gpkg|layername=roads"))
            self.assertEqual((src.azure_key, src.input_layer, src.problem), ("vectors/roads.gpkg", "roads", ""))
            src = vector_source.resolve(layer("/vsizip//vsiaz/geopublisher/v/all.zip/rivers.shp"))
            self.assertEqual((src.azure_key, src.input_layer), ("v/all.zip", "rivers"))
            with mock.patch.object(vector_source, "only_layer_name", return_value=""):
                src = vector_source.resolve(layer("/vsiaz/geopublisher/vectors/roads.gpkg"))
            self.assertEqual(src.problem, vector_source.UNKNOWN_LAYER)        # several layers, none named
            with mock.patch.object(QgsVectorLayer, "subsetString", return_value='"id" > 3'):
                src = vector_source.resolve(layer("/vsiaz/geopublisher/vectors/roads.gpkg|layername=roads"))
            self.assertEqual(src.problem, vector_source.FILTERED)

        folder = tempfile.mkdtemp()
        one = make_gpkg(os.path.join(folder, "one.gpkg"), ["roads"])
        two = make_gpkg(os.path.join(folder, "two.gpkg"), ["roads", "rivers"])
        self.assertEqual(vector_source.only_layer_name(one), "roads")
        self.assertEqual(vector_source.only_layer_name(two), "")

    def test_publish_vector_in_place_uploads_nothing(self):
        job = PublishJob.from_layer(make_vector_layer(False), "roads", "Roads", ["features"],
                                    azure_key="vectors/roads.gpkg", azure_input_layer="roads")
        task = PublishTask(self.client, job)
        steps = []
        task.step_changed.connect(lambda s, state, d: steps.append((s, state, d)))
        self.assertTrue(task.run(), task.error)
        request = self.graph.azure_requests[0]
        self.assertEqual(request["path"], "/graph/api/v1/geopublisher/vector/azure")
        self.assertEqual((request["key"], request["input_layer"], request["keywords"], request["target_srid"]),
                         ("vectors/roads.gpkg", "roads", "features", "3857"))
        self.assertFalse(hasattr(self.graph, "last_upload"))
        self.assertIn(("upload", "done", "nothing uploaded"), steps)
        self.assertEqual(self.graph.layers.get("roads"), "vector")

    def test_dialog_rules_for_vectors_in_place(self):
        from qgis.core import QgsProject
        from geopublisher.ui import session as session_module
        from geopublisher.ui.publish_tab import PublishTab
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        layer = make_vector_layer(False)
        QgsProject.instance().addMapLayer(layer)
        azure = vector_source.AzureVector(azure_key="vectors/roads.gpkg", size=2000, input_layer="roads")
        try:
            dialog = PublishTab(mock.MagicMock())
            self.addCleanup(close_widget, dialog)
            with mock.patch.object(vector_source, "resolve", return_value=azure):
                dialog.select_layer(layer)
                self.assertFalse(dialog.data_row.isHidden())
                self.assertTrue(dialog.data_in_place.isChecked())
                self.assertFalse(dialog.input_layer.isHidden())        # a GeoPackage read where it is
                self.assertEqual(dialog.input_layer.text(), "roads")
                with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"), \
                        mock.patch.object(PublishTab, "_confirm", return_value=True):
                    dialog._publish()
                job = dialog.task.job
                self.assertEqual((job.azure_key, job.azure_input_layer, job.source_srid, job.target_srid),
                                 ("vectors/roads.gpkg", "roads", "4326", "3857"))
                self.assertTrue(dialog.task.run(), dialog.task.error)
                request = self.graph.azure_requests[-1]
                self.assertEqual((request["source_srid"], request["target_srid"]), ("4326", "3857"))
                self.assertNotIn("target_table", request)             # Graph's default
                dialog._back_to_form()

                bad = checks.Check("info", "2 invalid geometries will be repaired during upload.",
                                   "invalid-geometries")
                with mock.patch.object(checks, "check_vector", return_value=[bad]):
                    dialog._last_layer_id = None
                    dialog._on_layer_changed(layer)
                self.assertFalse(dialog.data_row.isHidden())
                self.assertTrue(dialog.data_upload.isChecked())                # repairs need the upload
                self.assertIn("Upload a copy is preselected", dialog.checks_details.text())

            azure.problem = vector_source.FILTERED
            with mock.patch.object(vector_source, "resolve", return_value=azure):
                dialog._on_layer_changed(layer)
            self.assertTrue(dialog.data_row.isHidden())
            self.assertIn("has a filter", dialog.checks_details.text())

            azure.problem = ""                                                 # only the selection: a copy
            layer.selectByIds(layer.allFeatureIds())
            with mock.patch.object(vector_source, "resolve", return_value=azure):
                dialog.selected_only.setChecked(True)
            self.assertTrue(dialog.data_row.isHidden())
            self.assertFalse(dialog._in_place())
            self.assertIn("Only the selected features are published, so a copy", dialog.checks_details.text())
            dialog.selected_only.setChecked(False)
            layer.removeSelection()

            azure.problem, azure.size = "", 1999                               # not Graph's blob
            with mock.patch.object(vector_source, "resolve", return_value=azure):
                dialog._on_layer_changed(layer)
            self.assertTrue(dialog.data_row.isHidden())
            self.assertIn("a copy of this file will be uploaded", dialog.checks_details.text())
        finally:
            QgsProject.instance().removeAllMapLayers()


def make_gpkg(path, layer_names):
    from osgeo import ogr
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    for name in layer_names:
        ds.CreateLayer(name, geom_type=ogr.wkbPoint)
    ds = None
    return path


if __name__ == "__main__":
    unittest.main()
