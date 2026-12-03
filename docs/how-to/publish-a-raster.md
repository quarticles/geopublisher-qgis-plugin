# Publish a raster

Publish a GeoTIFF, COG, GeoPackage raster or VRT from disk or the cloud, or a PostGIS raster.

1. Select the raster in the **Layers** panel and click **Publish with GeoPublisher…** (or right-click →
   **Publish with GeoPublisher…**). The GeoPublisher panel opens on **Publish a Raster**.
   With the panel open, clicking another layer in the **Layers** panel selects it in the
   Publish tab.
2. Check **Name** ([rules](../reference/rules.md#layer-name)).
3. **Title** is optional for rasters. Leave it empty and the server uses the name, as in the web app's
   form.
4. **SRS** is `EPSG:3857`: the server only accepts uploaded rasters in that CRS, and the plugin
   converts them for you. (For a raster in the server's cloud storage you can choose another one;
   see [below](#rasters-in-the-cloud).)
5. Choose a **Style** and, optionally, **Use cases**: where the layer shows up on the server beyond
   the map, grouped by goal ([what each one does](../reference/use-cases.md)). The point hazard
   lookup, points enrichment and the PDF report need a **Map popup**; with one, the plugin
   sends the *GeoTIFF* keyword the web map needs to show it. The raster style is
   built from the QGIS renderer: singleband pseudocolor, paletted, multiband color and
   singleband gray are supported. Type part of a style's name in the **Style** box to list only
   the styles that contain it.
6. Read **Checks**. The first line describes the source, for example
   *GeoTIFF on S3 · 4,000 × 3,000 px · 1 band(s)*. **Details** says what happens next:
   - *Already in the server's format, uploaded as is*: a local GeoTIFF that already meets
     [the server's GeoTIFF rules](../reference/data-formats.md#rasters) is sent unchanged;
   - *Will be converted to the server's format (…)*: the plugin lists what it converts;
   - *Will be exported through QGIS…*: for sources GDAL can't read directly, such as PostGIS
     rasters.
7. Click **Publish**, then **Commit Publish** in the summary.

## Rasters in the cloud

Rasters on S3 (including Wasabi and MinIO), Azure Blob, Google Cloud Storage or https are read
with the same credentials QGIS uses for the layer, converted on your computer and uploaded.

If the raster is in **the server's cloud storage**, it doesn't need to be downloaded or uploaded
at all, and the server converts it to the **SRS** you choose: see
[Publish a file that's already in the server's cloud storage](publish-from-azure.md).

## VRT rasters

A VRT (a GDAL virtual raster, such as a mosaic made with *Raster → Miscellaneous → Build
Virtual Raster*) is published as one raster: the plugin reads the files it points to and
converts the result to the server's format, so the server receives a single GeoTIFF. Checks shows how many
files the VRT uses.

- **Every file the VRT points to must be readable.** If one is missing or moved, Checks names it
  and the layer can't be published. A VRT in the cloud reads its files with the layer's
  credentials, so keep them in the same bucket or container.
- **A VRT is always converted**, never uploaded as is, even when its files are already in
  the server's format.
- **A VRT in the server's cloud storage is downloaded and uploaded**: the server can only publish GeoTIFFs
  and COGs from its storage in place.

## Large rasters

Checks warns when a file or raster is large (over 200 MB on disk, or about 1 GB of pixels
before compression): the upload may be rejected by the server. Put large rasters in the server's
Azure storage and publish them from there.
