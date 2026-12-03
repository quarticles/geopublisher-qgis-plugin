"""Turn a QGIS layer into the file Graph accepts.

Vector: a GeoPackage in the target CRS (EPSG:3857 unless chosen otherwise) with multi-part
        geometries; invalid geometries are repaired with makeValid().
Raster: a GeoTIFF that passes Graph's validator (EPSG:3857, Float32, NaN nodata,
        DEFLATE, 256×256 tiles, internal overviews, embedded statistics).
"""

import math
from contextlib import contextmanager

from osgeo import gdal
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsProject,
    QgsRasterBlockFeedback,
    QgsRasterFileWriter,
    QgsRasterPipe,
    QgsVectorFileWriter,
    QgsWkbTypes,
)

from .checks import graph_raster_problems
from .raster_source import open_gdal

TARGET_CRS = "EPSG:3857"


class Cancelled(Exception):
    pass


def export_vector(source, fields, crs, wkb_type, geometry_type, feature_count, path, gpkg_layer_name,
                  is_cancelled=lambda: False, progress=lambda p: None, target_crs=TARGET_CRS,
                  feature_ids=None):
    """Write features from `source` (a QgsVectorLayerFeatureSource or a layer) to a GeoPackage:
    all of them, or only `feature_ids` (the selection, captured when publishing started).

    `source` must be thread-safe when called from a QgsTask, hence the feature source
    and the separately captured fields/crs/types instead of the layer itself.
    """
    target = QgsCoordinateReferenceSystem(target_crs)
    context = QgsProject.instance().transformContext()
    transform = QgsCoordinateTransform(crs, target, context)
    out_type = QgsWkbTypes.multiType(QgsWkbTypes.flatType(wkb_type))

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = gpkg_layer_name
    options.fileEncoding = "UTF-8"
    writer = QgsVectorFileWriter.create(path, fields, out_type, target, context, options)
    if writer.hasError() != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(f"Could not write the upload file: {writer.errorMessage()}")

    total = max(feature_count, 1)
    try:
        request = QgsFeatureRequest()
        if feature_ids is not None:
            request.setFilterFids(list(feature_ids))
        for i, feature in enumerate(source.getFeatures(request)):
            if is_cancelled():
                raise Cancelled()
            out = QgsFeature(fields)
            out.setAttributes(feature.attributes())
            geom = feature.geometry()
            if not geom.isNull() and not geom.isEmpty():
                if not geom.isGeosValid():
                    geom = geom.makeValid()
                    if QgsWkbTypes.flatType(geom.wkbType()) == Qgis.WkbType.GeometryCollection:
                        geom.convertGeometryCollectionToSubclass(geometry_type)
                geom.transform(transform)
                geom.convertToMultiType()
                out.setGeometry(geom)
            if not writer.addFeature(out):
                raise RuntimeError(f"Could not write feature {feature.id()}: {writer.errorMessage()}")
            if i % 500 == 0:
                progress(100.0 * i / total)
    finally:
        del writer
    return path


def _overview_levels(width, height):
    levels, factor = [], 2
    while max(width, height) / factor >= 256:
        levels.append(factor)
        factor *= 2
    return levels or [2]


@contextmanager
def _gdal_settings(**settings):
    """GDAL settings for this thread only (QGIS draws the map with GDAL in other threads meanwhile),
    put back as they were afterwards. The GDAL of some QGIS builds has no thread-local setter in
    Python: there the settings hold for the whole process, briefly."""
    if hasattr(gdal, "SetThreadLocalConfigOption"):
        get, set_ = gdal.GetThreadLocalConfigOption, gdal.SetThreadLocalConfigOption
    else:
        get, set_ = gdal.GetConfigOption, gdal.SetConfigOption
    before = {key: get(key) for key in settings}
    for key, value in settings.items():
        set_(key, value)
    try:
        yield
    finally:
        for key, value in before.items():
            set_(key, value)


def export_raster_with_qgis(provider, extent, crs, width, height, out_path, is_cancelled=lambda: False):
    """Write the provider's pixels to a plain GeoTIFF with QGIS (any source QGIS can read).

    `provider` must be a clone made on the main thread (QgsRasterDataProvider.clone()).
    """
    pipe = QgsRasterPipe()
    if not pipe.set(provider):
        raise RuntimeError("QGIS could not read the raster's data.")
    feedback = QgsRasterBlockFeedback()

    writer = QgsRasterFileWriter(out_path)
    writer.setOutputFormat("GTiff")
    if is_cancelled():
        raise Cancelled()
    result = writer.writeRaster(pipe, width, height, extent, crs,
                                QgsProject.instance().transformContext(), feedback)
    success = getattr(getattr(Qgis, "RasterFileWriterResult", None), "Success", 0)
    if result != success:
        raise RuntimeError(f"QGIS could not export the raster (error {result}).")
    return out_path


def prepare_raster(src_path, out_path, local_file="", is_cancelled=lambda: False):
    """Return a local file Graph accepts.

    src_path is anything gdal.Open() reads (a local path, /vsis3/…, GPKG:…). A local GeoTIFF
    that already conforms is uploaded as is; everything else is converted into out_path.
    """
    if local_file and not graph_raster_problems(local_file):
        return local_file

    src = open_gdal(src_path)
    if src is None:
        raise RuntimeError(f"The raster can't be read: {gdal.GetLastErrorMsg() or src_path}")
    src_nodata = src.GetRasterBand(1).GetNoDataValue()
    creation = ["TILED=YES", "BLOCKXSIZE=256", "BLOCKYSIZE=256", "COMPRESS=DEFLATE",
                "PREDICTOR=3", "BIGTIFF=IF_SAFER",
                "NUM_THREADS=ALL_CPUS"]           # compress on every core: ~2× faster on large rasters
    warp_kwargs = dict(
        format="GTiff", dstSRS=TARGET_CRS, outputType=gdal.GDT_Float32,
        dstNodata=float("nan"), creationOptions=creation, multithread=True,
        warpOptions=["NUM_THREADS=ALL_CPUS"],
    )
    if src_nodata is not None and not math.isnan(src_nodata):
        warp_kwargs["srcNodata"] = src_nodata

    def callback(_complete, _message, _data):
        return 0 if is_cancelled() else 1

    try:
        out = gdal.Warp(out_path, src, callback=callback, **warp_kwargs)
    except RuntimeError:     # GDAL exceptions on: a failed or cancelled warp raises
        out = None
    src = None
    if out is None:
        if is_cancelled():
            raise Cancelled()
        raise RuntimeError(f"Raster conversion failed: {gdal.GetLastErrorMsg()}")

    empty = True
    for i in range(out.RasterCount):
        band = out.GetRasterBand(i + 1)
        try:
            band.ComputeStatistics(False)
        except RuntimeError:     # GDAL exceptions on: an all-NoData band has no statistics
            pass
        empty = empty and band.GetMetadataItem("STATISTICS_VALID_PERCENT") in (None, "0", "0.0")
    if empty:
        out = None
        raise RuntimeError("The raster has no data: every pixel is NoData, and the server refuses it.")
    with _gdal_settings(COMPRESS_OVERVIEW="DEFLATE", GDAL_NUM_THREADS="ALL_CPUS"):
        out.BuildOverviews("NEAREST", _overview_levels(out.RasterXSize, out.RasterYSize))
    out.FlushCache()
    out = None

    remaining = graph_raster_problems(out_path)
    if remaining:
        raise RuntimeError("Converted raster still not accepted by the server: " + ", ".join(remaining))
    return out_path
