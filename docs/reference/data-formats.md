# Supported data and what the server receives

## Summary

| Layer | Sources | What the server receives |
|---|---|---|
| Vector | Anything QGIS opens as a vector layer with geometry: files on disk or in the cloud, PostGIS, WFS… | GeoPackage in the Target EPSG (3857 by default), multi-part geometries, invalid geometries repaired, layer filter applied |
| Raster | GeoTIFF, COG, GeoPackage and VRT rasters on disk, S3 (incl. Wasabi/MinIO), Azure Blob, Google Cloud Storage or https; PostGIS rasters | GeoTIFF in the server's format ([below](#rasters)) |
| Style | The layer's QGIS style | SLD 1.0 |
| File in the server's cloud storage | Rasters: GeoTIFF/COG. Vectors: `.gpkg`, `.zip` (shapefile), `.geojson` | Nothing is sent; the server reads the file in place ([details](../how-to/publish-from-azure.md)) |

Not supported: map and tile services (WMS, XYZ, ArcGIS MapServer, vector tiles), which are
pictures rather than data; NetCDF and other raster formats.

## Vectors

The plugin writes the layer's features to a GeoPackage with one layer named after the published
layer:

- reprojected to the **Target EPSG** (EPSG:3857 unless you choose another), from the layer's
  CRS or the **Source EPSG** you give;
- geometries converted to **multi-part** (one geometry type per layer);
- **invalid geometries repaired** (`makeValid`);
- only the features that pass the layer's **filter**, with the layer's **fields**.

The server then imports it into its database (the **Target Table**, `<workspace>_<name>` by default)
and publishes it on its map.

## Rasters

The server only accepts GeoTIFFs that are:

| Requirement | Value |
|---|---|
| CRS | EPSG:3857 |
| Pixel type | Float32 |
| Nodata | NaN |
| Compression | DEFLATE |
| Tiling | 256 × 256 |
| Overviews | Internal overviews |

A local GeoTIFF that already meets these is uploaded as is. Anything else is converted with
GDAL (warp to EPSG:3857, Float32, NaN nodata, DEFLATE with predictor 3, 256 × 256 tiles,
BigTIFF if needed), then gets statistics and DEFLATE-compressed nearest-neighbour overviews
down to 256 px. Conversion, reprojection and overviews use all CPU cores. Sources GDAL can't
read directly (such as PostGIS rasters) are first exported through QGIS.

A VRT is always converted, from the files it points to; each of them must be readable.

Cloud rasters are read with the same credentials QGIS uses for the layer.

## Styles

| Layer | How the SLD is made |
|---|---|
| Vector | From the QGIS renderer, then the layer's labels (Layer Properties → Labels: field or expression, scale range, buffer, placement, rule-based labels), as QGIS's own *Save as SLD* writes them. The layer's scale range (Layer Properties → Rendering → *Scale dependent visibility*) goes on every rule, symbols and labels, keeping a rule's own range inside it; property names are lowercased to match PostGIS columns |
| Raster | A `RasterSymbolizer` built from the renderer: singleband pseudocolor, paletted/unique values, multiband color, or singleband gray. A class's opacity in the Symbology tab becomes its `ColorMapEntry` `opacity` (transparent classes stay transparent on the web map; 50 % → `0.502`). Values made transparent in the Transparency tab aren't exported: nodata comes from the file's own nodata value |

## SLD to QGIS style

**Apply to QGIS Layer** in the Styles tab ([how-to](../how-to/apply-an-sld-to-a-layer.md)) uses
QGIS's own SLD reader for vector styles, the one behind Layer Properties → Style → *Load Style*,
after checking the layer can take the style. QGIS doesn't read raster SLDs (*Layer type 1 not
supported*), so the plugin makes the raster renderer itself. Checked on QGIS 3.44 and 4.2:

| In the SLD | In QGIS |
|---|---|
| SLD 1.0 or SE 1.1, with or without prefixes | Read |
| Rules with filters, ElseFilter, scale ranges | A rule-based style; the ELSE rule and the scales are kept |
| Labels (TextSymbolizer): field, halo, scale range, rules | Labels (rule-based when they have a scale range) |
| Field names in another case (`cat` vs `CAT`) | Still match |
| Point markers QGIS has (`circle`, `square`, `star`…), SVG and image symbols by URL | Read |
| `shape://`, `ttf://`, hatch names (`horline`, `slash`…) in a fill | Circles (a dot pattern in a fill) |
| Colours or sizes from a function (`Recode`, `Categorize`, `Interpolate`) | QGIS's defaults (grey) |
| A label from a function (`Concatenate`) / text around a label's field | No labels / only the field |
| Several UserStyles | The first |
| The server's icons (a bare file name such as `plane-3f2a9c1b.svg`) | "?": the file isn't on this computer |
| Icons beside an SLD opened from a file (`icons/plane.svg`) | Drawn from that folder (QGIS keeps their full path) |
| RasterSymbolizer: ColorMap `ramp` / `intervals` / `values` | Singleband pseudocolor (*Linear* / *Discrete* / *Exact*); `values` without a band: Paletted/Unique values |
| RasterSymbolizer: red, green, blue channels / a gray channel | Multiband color / Singleband gray |
| ColorMapEntry colour, label, opacity; Opacity | The class's colour, label and opacity; the layer's opacity |
| ColorMapEntry order | Sorted by quantity, as QGIS needs |
| ContrastEnhancement Normalize/Histogram, ShadedRelief, ImageOutline, SE Categorize/Interpolate, scale ranges, a second RasterSymbolizer | Not kept (listed before applying) |

A style made by the plugin, applied to a new layer, exports to the same SLD again: single,
categorized, rule-based and labelled vector styles, and every raster style the plugin writes.
For `intervals`, the plugin writes each class's upper bound one step up (GeoServer takes values
below an entry's quantity) and reads it one step back.
