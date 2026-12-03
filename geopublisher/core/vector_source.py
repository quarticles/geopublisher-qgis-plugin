"""Whether a vector layer's file could be imported by Graph straight from its own Azure storage.

Graph's /vector/azure accepts a blob key (.gpkg, .zip shapefile or .geojson) and imports the
original file, so only one layer of it, and none of the plugin's own fixes (filter, repairs).
"""

import os
from dataclasses import dataclass, field

from osgeo import gdal
from qgis.core import QgsProviderRegistry, QgsVectorLayer

from . import raster_source

GRAPH_EXTENSIONS = (".gpkg", ".zip", ".geojson")

# Why a file in Azure can't be used where it is; the dialog uploads a copy instead.
FILTERED = "filter"
UNKNOWN_LAYER = "unknown-layer"


@dataclass
class AzureVector:
    azure_key: str                  # blob name inside the container
    size: int = -1                  # bytes, when GDAL can tell
    input_layer: str = ""           # the layer inside the file Graph should import
    problem: str = ""               # FILTERED / UNKNOWN_LAYER, else ""
    blob_path: str = ""             # GDAL path of the blob itself (no credentials inside)
    credentials: dict = field(default_factory=dict)
    credential_prefix: str = ""


def parse(uri):
    """(blob vsi prefix, blob path, layer name, zip member) of an OGR source in Azure, else None."""
    parts = QgsProviderRegistry.instance().decodeUri("ogr", uri)
    vsi, path = parts.get("vsiPrefix") or "", parts.get("path") or ""
    member = ""
    if vsi == "/vsizip/":                        # /vsizip//vsiaz/container/key.zip[/member.shp]
        member = (parts.get("vsiSuffix") or "").strip("/")
        vsi, _, rest = path[1:].partition("/")
        vsi, path = f"/{vsi}/", rest
    container, key = raster_source._azure_blob(vsi, path)
    if not key or not key.lower().endswith(GRAPH_EXTENSIONS):
        return None
    return vsi, path, parts.get("layerName") or "", member


def resolve(layer: QgsVectorLayer):
    """An AzureVector when the layer reads a .gpkg/.zip/.geojson from Azure Blob, else None."""
    if layer.providerType() != "ogr":
        return None
    parsed = parse(layer.source())
    if parsed is None:
        return None
    vsi, path, layer_name, member = parsed
    parts = QgsProviderRegistry.instance().decodeUri("ogr", layer.source())
    source = AzureVector(
        azure_key=raster_source._azure_blob(vsi, path)[1], blob_path=vsi + path,
        credentials=dict(parts.get("credentialOptions") or {}),
        credential_prefix=vsi + path.split("/")[0] if vsi != "/vsicurl/" else "")
    raster_source.apply_credentials(source)
    stat = gdal.VSIStatL(source.blob_path)
    source.size = stat.size if stat is not None else -1

    if layer.subsetString():
        source.problem = FILTERED
    elif source.azure_key.lower().endswith(".geojson"):
        source.input_layer = ""
    elif layer_name:
        source.input_layer = layer_name
    elif member:
        source.input_layer = os.path.splitext(os.path.basename(member))[0]
    else:
        source.input_layer = only_layer_name(("/vsizip/" if source.azure_key.lower().endswith(".zip") else "")
                                             + source.blob_path)
        if not source.input_layer:
            source.problem = UNKNOWN_LAYER
    return source


def only_layer_name(gdal_path):
    """The name of the file's only layer; "" when it has several or can't be opened."""
    ds = raster_source.open_gdal(gdal_path, gdal.OF_VECTOR)
    if ds is None or ds.GetLayerCount() != 1:
        return ""
    return ds.GetLayer(0).GetName()
