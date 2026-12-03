# Use cases

Use cases say where a layer shows up in the web app beyond the map: the point hazard lookup,
points enrichment, the PDF report. The server stores them as layer keywords. The **Use Cases** window
(**Browse All…** in the [Publish tab](publish-tab.md), **Edit** next to *Use cases* in the
[Layers tab](layers-tab.md)) shows them by name, in a card per goal, each with what it does.
The window doesn't show the keywords; the table below has them, to match the web app's own publish
form or a support request.

None is selected when you start, as in the web app. All of them are optional.

## The use cases

| Group | Use case | Keyword sent | What it does in the web app | Needs |
|---|---|---|---|---|
| Map | Clickable points when zoomed in | `point` | From zoom level 15 the web map draws the features as points you can click, instead of an image. | A vector layer |
| Map | Select portfolio sites by clicking a shape | `selection:feature` | Clicking one of the layer's shapes on the map selects the portfolio sites inside it. | Polygons, and no map popup (the server refuses the template) |
| Point hazard lookup | Show in the point hazard lookup | `hazardlookup` | The layer is listed in the Point hazard lookup, which shows its value at a chosen point and makes the PDF report. | A map popup template (JSON rows) |
| Points enrichment | Add as a column in points enrichment | `enrichment` | The layer's value at each portfolio site becomes a column in Points enrichment (data table, charts, site coverage). | A map popup template (JSON rows) |
| PDF report | Global risk score | `pdf:hazardlookup:global:risk` | A row in the report's Global Risk Score Layers table and the Hazard Overview chart (0–10). | Show in the point hazard lookup, and a map popup template |
| PDF report | Global additional | `pdf:hazardlookup:global:additional` | A row in the report's Global Additional Layers table. | Show in the point hazard lookup, and a map popup template |
| PDF report | Local | `pdf:hazardlookup:local` | A row in the report's Local Layers table. | Show in the point hazard lookup, and a map popup template |

Keywords are sent exactly as written: the server compares them with exact case.

### PDF report

- A layer is in **one** section of the report, or not in it (*Not in the report*). Choosing a
  section also ticks *Show in the point hazard lookup*, which the report needs; unticking the
  lookup takes the layer out of the report.
- The sections appear only for users whose role has the v2 report. Within a section, rows are
  sorted by layer name.
- A layer published before with more than one section (from the web app's form or an older plugin):
  the server only uses the first of *Global risk score*, *Global additional*, *Local*. The window
  keeps that one and says so; **Apply Use Cases** saves just it.

## The map popup and `GeoTIFF`

`GeoTIFF` isn't a use case you tick: the **Map popup** field decides it. The web map only shows a
layer's popup template on layers with the `GeoTIFF` keyword (the name is historical; it has
nothing to do with the file format).

- **Publish tab**: with a map popup template, `GeoTIFF` is sent; with *None*, it isn't. Map
  popups can be added to rasters only.
- **Layers tab**: while the layer has a map popup, `GeoTIFF` stays on the layer (shown as
  *Map popup* under *Other keywords*, locked). The Layer Status pane also lists it as *Map popup*. Saving use cases replaces the layer's whole keyword list, and the server
  doesn't add `GeoTIFF` back, so the plugin always keeps it there.

## Other keywords

A layer can have keywords the window doesn't offer: `GeoTIFF`; `features` and `selection`, which
nothing in the web app reads any more; `portfolio`, which marks the web app's own portfolio layer; and
keywords set in the web app or GeoServer (`timeseries`, `event_footprint`, …). They're listed under
**Other keywords**, after the cards, ticked, and stay on the layer unless you untick them. They
have no name in the plugin, so they're shown as they are (`GeoTIFF` as *Map popup*).

## Checks

The Publish tab's **Checks** and the Use Cases window say when the use cases don't fit the layer:

| Level | When | Why |
|---|---|---|
| Error | *Select portfolio sites by clicking a shape* with a map popup | The server refuses the template: selecting needs the web map's own popup |
| Error | More than one PDF report section | The server only uses one (only possible on layers published before) |
| Warning | Point hazard lookup, points enrichment or a PDF section without a map popup | They read the layer's template; without one the lookup shows *Error* |
| Warning | *Clickable points* or *Select portfolio sites* on a raster | No effect on rasters |

Errors block **Publish** and **Apply Use Cases**; warnings don't.

## Good to know

- The web app's **layer configurator** can override a layer's keywords. The plugin can't see that
  override, so the use cases it shows and saves are then ignored by the web app.
- A vector layer's template can't be added from the plugin. A vector with the point hazard lookup
  or points enrichment needs one added in GeoServer, until then the warning stays.
