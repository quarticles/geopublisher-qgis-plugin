"""Where a raster layer's pixels come from, and how the plugin can read them.

Supported (v1):
- GDAL sources whose format is GeoTIFF/COG, GeoPackage raster or VRT, on disk or in the cloud:
  /vsis3/ (S3, Wasabi, MinIO…), /vsiaz/ and /vsiadls/ (Azure), /vsigs/ (Google Cloud),
  /vsicurl/ (https). GDAL reads them with the same credentials QGIS uses for the layer.
  A VRT is converted like any other source, so its own files must be readable too.
- Database rasters (PostGIS raster): QGIS's own raster writer exports the pixels.
Map/tile services (WMS, XYZ, ArcGIS) are pictures, not data, and are refused.
"""

import os
import re
from dataclasses import dataclass, field
from urllib.parse import unquote

from osgeo import gdal
from qgis.core import QgsProviderRegistry, QgsRasterLayer

SUPPORTED_DRIVERS = {"GTiff": "GeoTIFF", "GPKG": "GeoPackage", "VRT": "VRT"}
DATABASE_PROVIDERS = {"postgresraster": "PostGIS raster"}
MAP_SERVICE_PROVIDERS = {"wms", "arcgismapserver", "xyz", "vectortile"}
CLOUD_PREFIXES = {
    "/vsis3/": "S3", "/vsiaz/": "Azure Blob", "/vsiadls/": "Azure Data Lake",
    "/vsigs/": "Google Cloud Storage", "/vsicurl/": "web (https)",
}


def open_gdal(path, flags=gdal.OF_RASTER):
    """gdal.OpenEx that returns None when the file can't be opened, also when GDAL exceptions
    are on: gdal.UseExceptions() is process-wide, so QGIS or another plugin may have set it."""
    try:
        return gdal.OpenEx(path, flags)
    except RuntimeError:
        return None


@dataclass
class RasterSource:
    reader: str                     # "gdal" | "qgis"
    description: str                # shown in Checks, e.g. "GeoTIFF on S3"
    gdal_path: str = ""             # what gdal.Open() receives (no credentials inside)
    local_file: str = ""            # set when it is a plain .tif on disk
    credentials: dict = field(default_factory=dict)
    credential_prefix: str = ""
    azure_container: str = ""       # set for Azure Blob sources
    azure_key: str = ""             # blob name inside the container
    size: int = -1                  # bytes, when GDAL can tell


class UnsupportedSource(Exception):
    pass


def apply_credentials(source):
    """Give GDAL the layer's cloud credentials, scoped to its bucket/container (as QGIS does)."""
    if source.credentials and source.credential_prefix:
        for key, value in source.credentials.items():
            gdal.SetPathSpecificOption(source.credential_prefix, key, str(value))


def resolve(layer: QgsRasterLayer):
    """Work out how to read the layer. Raises UnsupportedSource with a user-facing message."""
    provider = layer.providerType()
    if provider in DATABASE_PROVIDERS:
        return RasterSource(reader="qgis", description=DATABASE_PROVIDERS[provider])
    if provider in MAP_SERVICE_PROVIDERS:
        raise UnsupportedSource(
            "This layer comes from a map or tile service. Publish the data it was made from instead "
            "(a GeoTIFF, COG or GeoPackage raster).")
    if provider != "gdal":
        raise UnsupportedSource(
            f"Rasters from the “{provider}” source can't be published yet. "
            "Supported: GeoTIFF, COG, GeoPackage and VRT rasters, and PostGIS rasters.")

    registry = QgsProviderRegistry.instance()
    parts = registry.decodeUri("gdal", layer.source())
    credentials = dict(parts.pop("credentialOptions", None) or {})
    gdal_path = registry.encodeUri("gdal", parts)
    vsi = parts.get("vsiPrefix") or ""
    path = parts.get("path") or ""
    prefix = vsi + path.split("/")[0] if vsi and vsi != "/vsicurl/" else ""
    source = RasterSource(reader="gdal", description="", gdal_path=gdal_path,
                          credentials=credentials, credential_prefix=prefix)

    apply_credentials(source)
    ds = open_gdal(gdal_path)
    if ds is None:
        # GDAL can't read it with what it knows; QGIS can (it already shows the layer).
        return RasterSource(reader="qgis", description="raster read through QGIS")
    driver = ds.GetDriver().ShortName
    files = ds.GetFileList() or []
    ds = None
    if driver not in SUPPORTED_DRIVERS:
        raise UnsupportedSource(
            f"{driver} rasters can't be published yet. Supported: GeoTIFF, COG, GeoPackage and VRT rasters.")
    if driver == "VRT":
        missing = [os.path.basename(f) for f in files[1:] if gdal.VSIStatL(f) is None]
        if missing:
            raise UnsupportedSource(
                "The VRT points to files that can't be read: " + ", ".join(missing[:5])
                + (f" and {len(missing) - 5} more" if len(missing) > 5 else "") + ".")

    if driver != "VRT":                 # Graph can't publish a VRT from its storage in place
        source.azure_container, source.azure_key = _azure_blob(vsi, path)
    stat = gdal.VSIStatL(gdal_path)
    source.size = stat.size if stat is not None else -1

    where = CLOUD_PREFIXES.get(vsi, "cloud" if vsi else "disk")
    if source.azure_container and vsi == "/vsicurl/":
        where = "Azure Blob"
    source.description = f"{SUPPORTED_DRIVERS[driver]} on {where}"
    if driver == "VRT" and len(files) > 1:
        source.description = f"VRT of {len(files) - 1} file{'s' if len(files) > 2 else ''} on {where}"
    if not vsi and driver == "GTiff" and os.path.isfile(path):
        source.local_file = path
    return source


def _azure_blob(vsi, path):
    """(container, blob key) for Azure sources, else ("", "")."""
    if vsi in ("/vsiaz/", "/vsiadls/"):
        container, _, key = path.partition("/")
        return container, key
    if vsi == "/vsicurl/":
        m = re.match(r"https?://[^/]+\.blob\.core\.windows\.net/([^/?]+)/([^?]+)", path)
        if m:
            return m.group(1), unquote(m.group(2))
    return "", ""


def graph_azure_key(source, graph_files):
    """The blob key to give Graph when this file sits in Graph's own Azure container, else "".

    Graph's listing has no container or account name, so a blob matches when its key exists
    in the listing and, where both sizes are known, the sizes are equal.
    """
    if not source or not source.azure_key:
        return ""
    for item in graph_files:
        if item.get("key") == source.azure_key:
            size = item.get("size")
            if source.size < 0 or size is None or int(size) == source.size:
                return source.azure_key
    return ""
