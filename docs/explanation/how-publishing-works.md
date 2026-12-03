# How publishing works

## Through the server, not around it

The plugin doesn't write to the server's database or map server itself. It signs in with your
account and calls the same GeoPublisher API as the web app. The server then imports the data, sets
the layer up on its map (with its style and tile cache) and records **you as the owner**.

That's why a layer published from QGIS shows up in the web app's GeoPublisher like any other, why it
lands in **your publishing workspace** (set on your account by your administrator, and created on
your first publish), and why the plugin needs no database or map server credentials. The server's own permission checks apply to everything the plugin does.

Earlier versions (0.x) wrote to the database and map server directly; 1.0 replaced that.

## The plugin does the preparation the server expects

The server accepts a narrow format: a GeoPackage for vectors, and for rasters a GeoTIFF with a
specific CRS, pixel type, nodata, compression, tiling and overviews (see
[data formats](../reference/data-formats.md)). The web app expects you to bring files
in that shape. The plugin instead prepares them on your computer from whatever QGIS can read,
so you don't have to:

```
QGIS layer ──► Prepare data ──► Upload style ──► Upload data ──► Publishing ──► Layer ready ──► On the web map
              GeoPackage /      QGIS style      one HTTP        the server      the server      the map lists
              GeoTIFF           → SLD           request         imports it      sets it up      the layer
```

Everything read from the QGIS layer (features, style) is captured when you click Publish; the
rest runs as a QGIS background task, so you can keep working or close the panel.

## Why the plugin waits for "Ready"

When the server accepts an import, the layer exists on the server but the server may still be setting it up on
its map. The server reports this as a status: **Pending** until it's **Ready**, or **Failed** with a
reason. The web app shows the layer as Pending and polls
until it's Ready; the plugin does the same, and only then offers **Add to map**: a layer that
isn't Ready can't be shown.

The map service (`/graph/layers/wms/`) refreshes its own list of layers periodically, so a
Ready layer can take a little longer to appear there. That's the last step, *On the web map*;
the result (and **Add to map**) is shown before it, as soon as the layer is Ready.

## Checking status

Small layers are often done in seconds, so the plugin checks the server's status after 1, 2 and 4
seconds, then at the web app pace (every 5 s while importing, every 10 s for Ready). Every
request and answer is written to the publish log, which is what you send with an issue
report.

## Files that stay in Azure

The server can read files directly from its own Azure Blob container. For those, uploading would
mean downloading a file only to send it back to where it came from, and large files would hit
the upload size limit. So the plugin asks the server to use the file where it is.

The trade-off: the server then imports the original file as it is, so the plugin's preparation
(applying the layer filter, repairing geometries) doesn't happen. The plugin only offers
in-place publishing when that's safe or when you choose it knowingly; see
[Publish from Azure](../how-to/publish-from-azure.md).

## Following the web app

The plugin follows the web app's GeoPublisher: one panel with the same four tabs (Layers, Publish,
Access, Styles), the same raster and vector forms with their own fields, the same rules for
names and titles, the same use cases, the same Layers list with status chips, the same Layer
Status pane, the same Commit Publish? summary and the same 10-second refresh. A user who knows one can use the other, and the
plugin never accepts something the server would refuse.

Where the server has a gap, the plugin works around it without changing the server:

- The server's layer list has no titles → titles come from the map service or from what the plugin
  published.
- The server can't delete styles → a style left by a failed publish is reused by the next one, as long
  as the QGIS style and its SVG icons haven't changed.
