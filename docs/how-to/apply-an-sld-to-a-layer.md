# Apply an SLD to a QGIS layer

Turn an SLD into a QGIS style, for a vector layer or a raster: one from your workspace's Style
Library, or one you paste. The layer's own style is kept, so you can switch back at any time.
Nothing is sent to the server.

Use it to see a server style on your own data in QGIS, to start a QGIS style from an SLD someone
sent you, or to check what an SLD does before creating it on the server.

1. Open the **Styles** tab.
   - **A server style:** click it in the Style Library.
   - **A pasted SLD:** click **+ New** and paste it into **Style body**. The line under the body
     checks it as you type: *✓ Valid SLD · points style · 4 rules · labels · fields: cat, name*,
     or what's wrong with it.
2. Click **Apply to QGIS Layer** and choose a layer of the project. The layers that can take the
   style come first; the others are greyed, with the reason (*line layer · this style draws
   points*, *raster layer · this is a vector style*).
3. Read **Apply Style?**: what carries over (rules, scale ranges, labels, the fields the style
   uses) and what QGIS can't read. Click **Apply Style**.

The line under the editor says *Applied to pois at 14:02 as "Pasted SLD".* Click **Undo** there
to put the layer's style back.

## Good to know

- **The layer's style is kept.** The SLD becomes a new style in the layer's style list (Layer
  Properties → Style, at the bottom: *default* and *Pasted SLD*), named *GeoPublisher: <style name>* for
  a server style. Switch between them there at any time; remove the one you don't need there too.
  Applying again replaces it, and doesn't add another copy; **Undo** then goes back one step, to
  the style before that apply, and puts back the copy it replaced, with any change you made to it. Only the last apply has **Undo**.
- **Save the project** to keep the new style, as with any style change in QGIS.
- **Publishing the layer uses the server's style.** After applying a style from the Style Library,
  the Publish tab chooses that style for the layer, so publishing doesn't make a copy of it. If
  you change the style in QGIS afterwards (symbols, labels, scale range or opacity: not fields,
  forms or the attribute table), or the server's style is saved again on the server, the Publish tab goes
  back to *This layer's QGIS style* and publishes what the layer draws as a new style. A style with
  edits you haven't saved to the server, and a pasted SLD, are published as the layer's QGIS style.
  This is saved with the project, for the workspace the style was applied from.
- **Which layers can take a style.** A style draws points, lines, areas or only labels:
  - points on point layers, and at each polygon's centroid on polygon layers;
  - lines on line layers, and as outlines on polygon layers;
  - areas on polygon layers;
  - labels only, on any vector layer;
  - a raster style (RasterSymbolizer) on rasters, when the raster has the bands it uses.
- **Raster styles** become QGIS's own raster renderers, so you can keep editing them in the
  Symbology tab:

  | In the SLD | In QGIS (Symbology) |
  |---|---|
  | ColorMap `ramp` | Singleband pseudocolor, *Linear* |
  | ColorMap `intervals` | Singleband pseudocolor, *Discrete* |
  | ColorMap `values` with a band | Singleband pseudocolor, *Exact* |
  | ColorMap `values` without a band | Paletted/Unique values |
  | Red, green and blue channels | Multiband color |
  | A gray channel, or nothing | Singleband gray, stretched to the band's minimum and maximum |

  Each entry keeps its colour, label and opacity (*opacity="0"* is a transparent class), and
  *Opacity* becomes the layer's opacity. Nodata still comes from the file, not the style.
- **Fields are matched in any case:** a style made for `name` labels a layer with `NAME`. A field
  the layer doesn't have is listed before you apply: rules using it match no feature.
- **QGIS reads most of an SLD**, not all of it. *Apply Style?* lists what it can't read:
  - markers it doesn't have (`shape://`, `ttf://`, `horline`…) are drawn as circles: fills with
    hatching come back as dot patterns;
  - colours or sizes from a function (`Recode`, `Categorize`…) use QGIS's defaults;
  - a label from a function (`Concatenate`) gives no labels; a label mixing text and a field
    keeps only the field;
  - an SLD with several styles: QGIS uses the first;
  - The server's icons are drawn as "?": they aren't on your computer. An SLD opened with **Open
    File…** draws the icons beside its file (`icons/plane.svg`), from where they are: keep them
    there; one that isn't there is listed and drawn as "?";
  - for rasters: *ContrastEnhancement* with Normalize or Histogram (QGIS stretches to the band's
    minimum and maximum), ShadedRelief, ImageOutline, functions, SE 1.1 *Categorize* /
    *Interpolate* colour maps (drawn in gray), scale ranges (a raster style has none), any raster
    symbolizer after the first, a channel named without a band number (`nir`: band 1 is used), and
    red/green/blue channels unless all three are given without a ColorMap.

  After applying, the line under the editor also says when the labels or some rules didn't come
  through.

See the [Styles tab reference](../reference/styles-tab.md#apply-to-qgis-layer) and
[what QGIS reads from an SLD](../reference/data-formats.md#sld-to-qgis-style).
