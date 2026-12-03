"""Pre-publish checks. Each check returns Check(level, text).

level: "error" blocks publishing, "warning" needs attention, "ok"/"info" are informative.
Anything Graph would reject but the plugin can repair (invalid geometries, CRS, raster
format) is reported as info and fixed automatically while preparing the upload.
"""

import math
import os
from dataclasses import dataclass

from osgeo import gdal, osr
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeatureRequest,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
)

from . import raster_source

LARGE_FILE_BYTES = 200 * 1024 * 1024
LARGE_RASTER_PIXELS_BYTES = 1024 * 1024 * 1024
VECTOR_SCAN_LIMIT = 100000


@dataclass
class Check:
    level: str
    text: str
    code: str = ""          # machine-readable kind, for checks other code reacts to


def features(n):
    return f"{n:,} feature" + ("" if n == 1 else "s")


def has_errors(checks):
    return any(c.level == "error" for c in checks)


# ── vector ──────────────────────────────────────────────────────────────────

def scan_geometries(layer: QgsVectorLayer, request):
    """(invalid, empty, scanned): the features' geometries, the first VECTOR_SCAN_LIMIT of them.
    The slow part of check_vector."""
    invalid = empty = scanned = 0
    for feature in layer.getFeatures(request):
        geom = feature.geometry()
        if geom.isNull() or geom.isEmpty():
            empty += 1
        elif not geom.isGeosValid():
            invalid += 1
        scanned += 1
        if scanned >= VECTOR_SCAN_LIMIT:
            break
    return invalid, empty, scanned


def check_vector(layer: QgsVectorLayer, selected_only=False, scan=scan_geometries):
    """Check the features that would be published: all of them, or only the selected ones.
    `scan(layer, request)` reads their geometries (scan_geometries)."""
    out = []
    if not layer.isValid():
        return [Check("error", "The layer can't be read. Check that its data source is available.")]
    if not layer.isSpatial():
        return [Check("error", "The layer has no geometry. Only spatial layers can be published.")]
    if not layer.crs().isValid():
        out.append(Check("error", "The layer has no coordinate reference system. Set one in Layer Properties."))

    total = layer.featureCount()
    request = QgsFeatureRequest()
    if selected_only:
        ids = layer.selectedFeatureIds()
        if not ids:
            out.append(Check("error", "No features are selected. Select some on the map, or untick "
                                      "Only selected features."))
            return out
        request.setFilterFids(list(ids))
        count = len(ids)
    else:
        count = total
    if count == 0:
        out.append(Check("error", "The layer has no features."))
        return out

    invalid, empty, scanned = scan(layer, request)

    if selected_only:
        out.append(Check("ok", f"{count:,} selected of {features(total)}"))
    else:
        out.append(Check("ok", features(count)))
        selected = layer.selectedFeatureCount()
        if selected:
            out.append(Check("info", f"{features(selected)} {'is' if selected == 1 else 'are'} selected; tick "
                                     "Only selected features to publish just those.", "selection"))
    if invalid:
        out.append(Check("info", f"{invalid:,} invalid geometries will be repaired during upload.",
                         "invalid-geometries"))
    if empty:
        out.append(Check("warning", f"{empty:,} features have no geometry and won't show on the map."))
    if scanned < count:
        out.append(Check("info", f"Geometry checked for the first {scanned:,} features only."))
    if layer.crs().authid() != "EPSG:3857":
        out.append(Check("info", f"Will be reprojected from {layer.crs().authid() or 'its CRS'} to EPSG:3857.",
                         "reproject"))     # the Publish tab says the Target EPSG chosen there
    return out


# ── raster ──────────────────────────────────────────────────────────────────

# Values that usually mark "no data" when a file doesn't declare a NoData value.
NODATA_MARKERS = (-9999.0, -99999.0, -32768.0, -3.4028234663852886e38, -1.7976931348623157e308)
FLOAT32_MAX = 3.4028234663852886e38
MERCATOR_MAX_LAT = 85.0511
STATS_SAMPLE = 250000                      # pixels QGIS reads to estimate a band's min/max


def graph_raster_problems(path):
    """What stops Graph from accepting this GeoTIFF as is (mirrors layer.ValidateRasterFile)."""
    ds = raster_source.open_gdal(path)
    if ds is None:
        return ["file can't be opened"]
    problems = []
    if (ds.GetMetadata("IMAGE_STRUCTURE") or {}).get("COMPRESSION", "").upper() != "DEFLATE":
        problems.append("DEFLATE compression")
    band = ds.GetRasterBand(1)
    if band.GetBlockSize() != [256, 256]:
        problems.append("256×256 tiles")
    if any(ds.GetRasterBand(i + 1).DataType != gdal.GDT_Float32 for i in range(ds.RasterCount)):
        problems.append("Float32 values")
    nodata = band.GetNoDataValue()
    if nodata is None or not math.isnan(nodata):
        problems.append("NaN as nodata")
    # Graph reads the GeoTIFF's EPSG code (ProjectedCSTypeGeoKey), not a CRS that merely
    # looks like 3857, so don't guess one with AutoIdentifyEPSG.
    srs = osr.SpatialReference(wkt=ds.GetProjection() or "")
    if srs.GetAuthorityName(None) != "EPSG" or srs.GetAuthorityCode(None) != "3857":
        problems.append("EPSG:3857")
    if band.GetOverviewCount() == 0:
        problems.append("overviews")
    if band.GetMetadataItem("STATISTICS_VALID_PERCENT") in ("0", "0.0"):
        problems.append("pixels with data")       # Graph refuses a raster that is all NoData
    return problems


def _band_range(provider, band):
    """(min, max) of a sample of the band's pixels, NoData left out; None when the sample has
    no data at all."""
    flags = Qgis.RasterBandStatistic.Min | Qgis.RasterBandStatistic.Max
    stats = provider.bandStatistics(band, flags, QgsRectangle(), STATS_SAMPLE)
    if stats.minimumValue > stats.maximumValue:
        return None
    return stats.minimumValue, stats.maximumValue


def _is_marker(value):
    return any(math.isclose(value, marker, rel_tol=1e-6) for marker in NODATA_MARKERS)


def check_values(layer: QgsRasterLayer):
    """Checks on the pixel values: NoData, data type, colour table. They apply whichever way the
    raster is published."""
    provider = layer.dataProvider()
    out = []
    ranges = []
    for band in range(1, layer.bandCount() + 1):
        values = _band_range(provider, band)
        ranges.append(values)
        if values and not provider.sourceHasNoDataValue(band) and _is_marker(values[0]):
            name = f"Band {band} has" if layer.bandCount() > 1 else "The raster has"
            out.append(Check("warning", f"{name} no NoData value, but its lowest value is {values[0]:g}, "
                                        "which usually marks NoData; it would be published as data. Set the "
                                        "NoData value on the file, for example with Raster → Conversion → "
                                        "Translate (“Assign a specified NoData value to output bands”)."))
    if ranges and all(values is None for values in ranges):
        out.append(Check("warning", "No data found in a sample of the raster: it may be all NoData. "
                                    "The server refuses a raster without data."))

    data_type = provider.dataType(1)
    if data_type == Qgis.DataType.Float64:
        too_big = any(values and max(abs(values[0]), abs(values[1])) > FLOAT32_MAX for values in ranges)
        out.append(Check("warning" if too_big else "info",
                         "Values beyond ±3.4e38 become infinite in Float32." if too_big else
                         "Float64 values are stored as Float32 (about 7 significant digits).", "upload"))
    elif data_type != Qgis.DataType.Float32:
        out.append(Check("info", "The server takes uploaded rasters as Float32 only, so the whole-number values "
                                 "are stored as Float32; they don't change. To keep the data type, put the "
                                 "file in the server's cloud storage and publish it from there.", "upload"))
    if provider.colorInterpretation(1) == Qgis.RasterColorInterpretation.PaletteIndex:
        out.append(Check("warning", "The colour table in the file is lost in Float32; the layer is drawn with "
                                    "its style.", "upload"))
    return out


def _cut_at_mercator_limit(layer):
    """True when part of the raster lies beyond the ±85.05° latitudes EPSG:3857 can show."""
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    try:
        transform = QgsCoordinateTransform(layer.crs(), wgs84, QgsProject.instance())
        extent = transform.transformBoundingBox(layer.extent())
    except QgsCsException:
        return False
    return extent.yMaximum() > MERCATOR_MAX_LAT or extent.yMinimum() < -MERCATOR_MAX_LAT


def _converted_size(layer, source):
    """Bytes of Float32 pixels after reprojecting to EPSG:3857, before compression."""
    width, height = layer.width(), layer.height()
    if source.reader == "gdal" and layer.crs().authid() != "EPSG:3857":
        ds = raster_source.open_gdal(source.gdal_path)
        try:
            vrt = gdal.AutoCreateWarpedVRT(ds, None, QgsCoordinateReferenceSystem("EPSG:3857").toWkt()) \
                if ds is not None else None
        except RuntimeError:
            vrt = None
        if vrt is not None:
            width, height = vrt.RasterXSize, vrt.RasterYSize
    return width * height * max(layer.bandCount(), 1) * 4


def check_raster(layer: QgsRasterLayer):
    """Checks for a raster. Those with code "upload" only apply when the plugin uploads a copy,
    not when Graph publishes the file from its own Azure storage."""
    if not layer.isValid():
        return [Check("error", "The layer can't be read. Check that its source is available.")]
    try:
        source = raster_source.resolve(layer)
    except raster_source.UnsupportedSource as e:
        return [Check("error", str(e))]
    out = [Check("ok", f"{source.description} · {layer.width():,} × {layer.height():,} px · "
                       f"{layer.bandCount()} band(s)")]
    if not layer.crs().isValid():
        out.append(Check("error", "The raster has no coordinate reference system."))
        return out

    as_is = False
    if source.reader == "gdal":
        problems = graph_raster_problems(source.gdal_path)
        as_is = bool(source.local_file) and not problems
        if as_is:
            out.append(Check("ok", "Already in the server's format, uploaded as is.", "upload"))
        elif problems:
            out.append(Check("info", "Will be converted to the server's format (" + ", ".join(problems) + ").",
                             "upload"))
        else:
            out.append(Check("info", "Will be downloaded and uploaded to the server.", "upload"))
    else:
        out.append(Check("info", "Will be exported through QGIS and converted to the server's format.", "upload"))

    crs = layer.crs().authid() or "its CRS"
    if crs != "EPSG:3857":
        out.append(Check("info", f"The server takes uploaded rasters in EPSG:3857 only, so it's reprojected from {crs}. "
                                 "To keep its CRS, put the file in the server's cloud storage and publish it from "
                                 "there.", "upload"))
        if _cut_at_mercator_limit(layer):
            out.append(Check("warning", "Part of the raster lies beyond 85° north or south, which EPSG:3857 "
                                        "can't show; that part is cut off.", "upload"))
    out += check_values(layer)

    if as_is:
        size = os.path.getsize(source.local_file)
        if size > LARGE_FILE_BYTES:
            out.append(Check("warning", f"Large file ({size / 1048576:,.0f} MB). "
                                        "The upload may be rejected by the server.", "upload"))
    else:
        estimate = _converted_size(layer, source)
        big_file = bool(source.local_file) and os.path.getsize(source.local_file) > LARGE_FILE_BYTES
        if estimate > LARGE_RASTER_PIXELS_BYTES or big_file:
            out.append(Check("warning", f"Large raster: about {estimate / 1048576:,.0f} MB of Float32 pixels "
                                        "after conversion, before compression. Preparing it takes a while and "
                                        "the upload may be rejected by the server.", "upload"))
    return out
