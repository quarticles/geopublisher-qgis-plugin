# Publish a file that's already in the server's cloud storage

When a file is already in **the server's own Azure Blob container**, the server can read it from there:
nothing is downloaded to your computer or uploaded, and the server's upload size limit
doesn't apply. This is the way to publish large files.

Supported files:

| Layer | Files | What the server does |
|---|---|---|
| Raster | GeoTIFF / COG | Converts it to a COG next to the original; the web map reads it from Azure |
| Vector | `.gpkg`, `.zip` (shapefile), `.geojson` | Imports the original file into PostGIS |

## Steps

1. Add the file to QGIS from Azure, for example with **Layer → Add Layer → Add Raster/Vector
   Layer… → Protocol: HTTP(S), cloud, etc. → Microsoft Azure Blob**, or through a cloud
   connection in the Browser.
2. Select the layer and click **Publish with GeoPublisher…**.
3. In the Publish tab, a **Data** choice appears, and the line under **Layer** says
   *File in the server's cloud storage: …*:
   - **Use it where it is, in the server's cloud storage (no upload)**
   - **Upload a copy to the server**
4. Choose, then click **Publish**. In place, the **Upload data** step says *nothing uploaded*.

If **Data** doesn't appear, the file isn't in the server's container; **Details** under Checks says
*a copy of this file will be uploaded*. The plugin recognises the server's files by their blob name
and size in the server's Azure listing, so a file with the same name elsewhere doesn't match.

## Vector files: what changes in place

The server imports a vector file **unchanged**, so the fixes the plugin makes when it uploads a copy
don't happen. The plugin protects you from the cases where that matters:

- **Layer with a filter** → a copy is always uploaded, so only the filtered features are
  published. Checks says so.
- **Only selected features ticked** → a copy with just the selected features is uploaded.
  Checks says so.
- **Invalid geometries found by Checks** → *Upload a copy* is preselected so they get repaired.
  You can still choose *Use it where it is*.
- **GeoPackage with several layers** → only the layer you selected is imported (the plugin
  sends its name to the server). If QGIS doesn't say which layer it is, a copy is uploaded instead
  of guessing.
- **Zip with several shapefiles** → only the shapefile QGIS opened is imported.

In place, the server reads the file in the **EPSG Source** given (the file's own CRS by default) and
reprojects it to the **EPSG Target**. For a GeoPackage, **GeoPackage Layer** shows which layer
is imported.

## Rasters: choose the SRS

In place, **SRS** can be changed: the server converts the raster to that CRS (EPSG:3857 by
default). An uploaded raster is always EPSG:3857, because the server's validator accepts nothing
else.

## Files in other storage

Files on S3, Google Cloud Storage or in any other Azure container are always copied: the server can
only read cloud files in place from its own Azure storage.
