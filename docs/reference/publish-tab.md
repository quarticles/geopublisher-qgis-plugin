# Publish tab

The second tab of the [GeoPublisher panel](geopublisher-panel.md). **Publish with GeoPublisher…** (toolbar,
**Plugins → GeoPublisher**, or a layer's right-click menu) opens it on that layer.

Like the web app's GeoPublisher it has two forms, **Publish a Raster** and **Publish a Vector**, with
different fields. The layer you pick decides which one you get; the **Raster | Vector** switch
at the top right narrows the layer list to that kind.

## Layer

| Field | |
|---|---|
| **Layer \*** | A vector layer with geometry or a raster from the QGIS project |

**Follows the Layers panel.** Click a layer in the QGIS **Layers** panel and the tab selects
it, switching to the raster or vector form. Layers that can't be published (WMS/XYZ, ArcGIS
map services, tables without geometry, groups) are ignored, so the form keeps its layer. While
a publish is showing, or when the tab isn't open, the last layer you clicked is taken when the
form shows again. Picking a layer in this list doesn't change the Layers panel. Switching
layers fills Name, Title and the other fields again from the new layer.

Under it, where the data goes: *… from QGIS · a copy is uploaded*, or *File in the server's cloud
storage: …* when the server reads the file in place ([details](../how-to/publish-from-azure.md)).

## Raster form

| Field | Default | Rules |
|---|---|---|
| **Name \*** | From the QGIS layer name | [Layer name rules](rules.md#layer-name); must not be taken in your workspace |
| **Title** | The layer's title (Layer Properties → QGIS Server), else from its name | Optional: the name is used when empty |
| **SRS** | `EPSG:3857` | The server only accepts uploaded rasters in EPSG:3857, so it can only be changed for a file in the server's cloud storage, which the server converts itself |
| **Style \*** | *This layer's QGIS style* | Or one of your workspace's styles |
| **Use cases** | None, as in the web app | [Use cases](use-cases.md) |
| **Map popup** | *None: the web map's default popup* | **Edit…** opens the Map Popup window ([below](#map-popup)) |

### Map popup

What the web map shows when someone clicks the raster: a GetFeatureInfo template (FTL) that the server
stores with the layer. **None**, **Generate** (from the layer's style) or **Paste or load** a
template; **Shows** is *Classes*, *Categories* or *Value with a unit*, as the style suggests;
**Type** names the value; **Unit** and **Decimals** format it.

The **Preview** shows the popup as the web map draws it today: the title, **Type**, and
**Value**, the pixel value as a number. The web map shows only those since May 2026, so for each
**Example** the preview shows the number the web map shows, and under it what the template holds that
the web map leaves out: the class label (*Classes*, *Categories*) or the value with its unit
(*Value with a unit*). That text stays in the template: batch feature info and PDF reports read
it. For *Classes*, the number is a pixel value inside the class (the middle of
its range, or near a bound when the raster's range isn't known), rounded as the server rounds it (half
up, to **Decimals**), and never the raster's nodata value. Categories that are the nodata value
show *No Data*, as on the web map. A style class labelled *No Data* is still a class: it's listed with
*(class)* after its label and shows a number, as the web map does, and Checks warn about it (make those
pixels the raster's nodata, or hide the class with opacity 0). The **Example** you chose stays
chosen when you change the settings.

| Shows | Example | Value on the web map | In the template, not shown |
|---|---|---|---|
| Classes | *Return period - 100 years* | `60` (a pixel value in that class) | *Return period - 100 years* |
| Categories | *3 · Forest* | `3` | *Forest* |
| Value with a unit | *12.3 m* | `12.3` | *12.3 m* |
| any | *No Data* | *No Data* | |

## Vector form

| Field | Default | Rules |
|---|---|---|
| **Name \*** | From the QGIS layer name | [Layer name rules](rules.md#layer-name); must not be taken in your workspace |
| **Title \*** | The layer's title, else from its name | Required |
| **EPSG Source** | The layer's CRS | A bare EPSG code (`4326`). Change it only when the layer's CRS is wrong: the data is then read as being in this CRS |
| **EPSG Target** | `3857` | A bare EPSG code: the CRS the server stores and serves the layer in |
| **Style \*** | *This layer's QGIS style* | Or one of your workspace's styles |
| **Target Table** | Empty | The PostGIS table; *Defaults to `<workspace>_<name>` when left blank*, shown as the server names it (`myworkspace_natura_2000`). A name the server changes is shown: *The server names the table my_table.* A table over 63 characters is refused in red (see [target table](rules.md#target-table)). |
| **GeoPackage Layer** | The layer QGIS opened | Only for a GeoPackage in the server's cloud storage: *Only needed when the GeoPackage has more than one layer.* |
| **Features** | Unticked | *Only selected features (N of M)*: shown when the layer has features selected. Ticked, only those are published |
| **Use cases** | None, as in the web app | [Use cases](use-cases.md) |

Core fields are on the left, options on the right, as in the web app.

### Common to both

- **Name** shows **Available**, or why it can't be used.
- **Style**: *This layer's QGIS style* converts the QGIS style to SLD and uploads it with the
  layer; a workspace style is used as it is. New styles from the [Styles tab](styles-tab.md)
  appear in the list straight away.
  - A server style [applied to the layer](../how-to/apply-an-sld-to-a-layer.md) from the Styles
    tab is chosen for you, while the layer still draws it as applied: *Applied to this layer from
    the Styles tab: the server's pois-icons is used, and no new style is made.* A style you choose by
    hand stays chosen for the layer, whatever changes afterwards.
  - Once the layer's style changes in QGIS (Symbology, Labels, the scale range, or another style
    in its style list; not fields, forms or the attribute table), *This layer's QGIS style* is
    chosen again, so your changes are published: *pois-icons was applied to this layer, but its
    style has changed since, so a new style is made from it. Choose pois-icons to publish the
    server's style as it is.*
  - Once the server's style is saved again (from the Styles tab, the web app or by someone else), the
    layer no longer draws it, so *This layer's QGIS style* is chosen too: *pois-icons was applied
    to this layer, but it has changed on the server since, …* Formatting alone (indentation, line
    endings) isn't a change.
  - Only in the workspace the style was applied from: another workspace's style of the same name
    isn't chosen.
- **Use cases**: chips for the chosen [use cases](use-cases.md), by short name; **Browse All…** opens the picker, grouped by goal; click a chip to remove it. After
  three chips the rest show as *+N more*. *GeoTIFF* isn't one of them: it's sent with a
  **Map popup**.
- **Only selected features** (vectors): the count follows the selection on the map. The
  features selected when you click **Commit Publish** are the ones published; selecting
  others afterwards doesn't change that publish. Ticked with nothing selected, Checks says
  *No features are selected*. A layer in the server's cloud storage is then uploaded as a copy.
- **Data** (only for files in the server's cloud storage): *Use it where it is, in the server's cloud
  storage (no upload)* or *Upload a copy to the server*.

## Checks

One line summarises what the plugin found:

- *Ready · …* in green: nothing blocks publishing.
- Red lines: problems that must be fixed before you can publish.

**Details** lists notes about what the plugin will do.

The geometries (up to 100,000 features) are checked when you choose the layer, and when the
features to publish change: ticking **Only selected features**, or another selection while it's
ticked. A style change, or a selection while all features are published, keeps that check, so
QGIS doesn't pause on a large layer each time.

Messages you may see:

| Level | Message | Meaning |
|---|---|---|
| Error | *The layer can't be read…* | The data source isn't available |
| Error | *The layer has no geometry…* / *…has no features* | Nothing to publish |
| Error | *…has no coordinate reference system…* | Set one in Layer Properties |
| Error | *This layer comes from a map or tile service…* | WMS/XYZ/ArcGIS layers are pictures, not data |
| Error | *… rasters can't be published yet* | Unsupported raster format |
| Warning | *… features have no geometry and won't show on the map* | Empty geometries |
| Warning | *Large file …* / *Large raster …* | The upload may be rejected by the server |
| Info | *… invalid geometries will be repaired during upload* | Repaired with `makeValid` |
| Info | *Will be reprojected from … to EPSG:…* | Vector reprojection to the Target EPSG |
| Info | *Will be converted to the server's format (…)* | Raster conversion; lists what changes |
| Info | *Geometry checked for the first 100,000 features only* | Large layers are sampled |
| Info | *…a copy of this file will be uploaded* | A cloud file outside the server's cloud storage |
| Info | *This layer has a filter, so a copy…* | In-place import is not possible with a filter |
| Error | *QGIS style: …* | With **This layer's QGIS style**, the style as it would be published fails an [SLD check](styles-tab.md#sld-checks), for example image symbols; choose a server style or change the QGIS style |
| Info | *N SVG icons will be uploaded with the style: …* | The QGIS style has SVG markers; they're uploaded as workspace icons before the style ([details](styles-tab.md#svg-and-image-symbols)) |
| Error | *QGIS style: SVG icon …* | The server would refuse that SVG (a script, a link to another file…) |
| Info | *The web map can't draw some of the QGIS style's markers, so they'll be replaced: …* | With **This layer's QGIS style**, markers the web map can't draw are swapped for the closest one ([list](styles-tab.md#sld-checks)) |
| Error | *No features are selected…* | **Only selected features** is ticked but nothing is selected |
| Info | *N features are selected; tick Only selected features…* | The layer has a selection, but the whole layer would be published |
| Info | *Only the selected features are published, so a copy…* | In-place import is not possible with a selection |
| Info | *…Upload a copy is preselected* | In place, invalid geometries wouldn't be repaired |

## Publish

**Publish** first checks the fields. If something is wrong, the field says what, and the bottom
line says *Fix the highlighted fields before publishing.*

Otherwise **Commit Publish?** shows what is about to be published, as a card like the web app's: the
layer name with its workspace and kind (Raster or Vector) on top, then a section for each part:

| Section | Shows |
|---|---|
| Data | File; SRS (raster); GeoPackage Layer, selected Features, EPSG (source → target, with the reprojection) and Target Table (vector) |
| Layer | Title, Use cases |
| Style and display | Style |
| Map popup | The template (rasters with one) |
| SVG icons | How many are uploaded with the QGIS style, then each icon with a preview and its colours |

Warnings from **Checks** are repeated under the card, so they're seen before committing.
**Commit Publish** starts it; **Rollback / Cancel** returns to the form.

## Publishing steps

The tab then shows each step with ✓ (done), … (running), ✕ (failed), ! (warning) or
• (skipped).

| Step | What happens | Notes |
|---|---|---|
| **Prepare data** | Export to GeoPackage in the Target EPSG / convert to the server's GeoTIFF | *not needed* in place |
| **Upload style** | QGIS style → SLD, saved as `name` (`name-2`, … if taken in any workspace) | With a workspace style, that style is used and nothing is uploaded. A style left by a failed publish of the same QGIS style, with the same SVG icons, is reused |
| **Upload data** | Send the file to the server | *nothing uploaded* in place. A raster upload also tells the server how deep to cache its tiles: zoom 0 to the level matching the raster's resolution (at most 12), so a coarse raster isn't cached at street level |
| **Publishing** | The server imports the data; its status is shown (e.g. *Importing*, *Converting*) | Checked after 1, 2 and 4 s, then every 5 s, up to 30 minutes; a status request that fails is retried for up to 5 minutes. Then the plugin stops waiting, but the server keeps importing. After 2 minutes the step says that large layers can take several minutes |
| **Layer ready** | Wait until the server reports the layer **Ready** | Checked after 1, 2 and 4 s, then every 10 s, up to 10 minutes. While the server is still setting it up, its reason goes to the log; Failed stops publishing with the server's reason |
| **On the web map** | Wait until the map service lists the layer as `<your workspace>:<name>` (another workspace's layer with the same name doesn't count) | Only with a saved WMS token; up to 6 checks, 10 s apart. Runs after the result is shown |

Each finished step shows how long it took. The result is shown as soon as the layer is Ready:
**Add to map** is there at once, while the last step checks the map service.

Publishing runs as a QGIS background task: you can switch tabs or close the panel, and the
message bar tells you the result.

### Stop

**Stop** (while publishing) ends the publish at the next safe point:

- Before the server has the layer: *Stopped. Nothing was published.* A style already uploaded is
  reused the next time you publish the same QGIS style.
- After the server has accepted it: **Stopped waiting for …** *Stopped waiting. The server carries on
  publishing the layer; check the Layers tab.* Stop doesn't unpublish anything, so this isn't a
  failure: the result shows **View status** and **Publish another**, and the Layers tab gets the
  layer's title.
- Between the two, when the whole upload reached the server but its answer hadn't come back yet, the
  plugin asks the server whether it lists the layer: if it does, the message above; if not yet,
  *Stopped after the server received the layer, before it answered. The server may still publish it:
  check the Layers tab before publishing it again.*

A style is reused by the next publish only when no layer can be using it: not after the server has,
or may have, the layer.

A stopped publish has no **Report** button, and when the panel is hidden QGIS's message bar shows
a warning, not an error: you stopped it, nothing went wrong. If the server answers *Failed* just as
you click Stop, that's still shown as a failure, with the server's reason.

A request in progress is cancelled, so Stop doesn't wait for a long upload to finish.

### Log

**Log** shows every step and every request to the server, with the time, the server's answer and how long
it took, for example `POST /geopublisher/vector → 202 in 1.2 s, sent 840 KB`. The copy icon
copies it. The same lines are in QGIS's **Log Messages** panel, tab *GeoPublisher*, and in
issue reports. Tokens, passwords, signed URLs and keys are never written to it.

## Outcomes

| Message | Meaning |
|---|---|
| *Published in 45 s.* | Ready; the time is from Publish to Ready |
| *The server has the layer and is still publishing it…* | Still importing after 30 minutes, or its status couldn't be read for 5; check the [Layers tab](layers-tab.md) |
| *The server has the layer and is still setting it up…* | Not Ready after 10 minutes; check the [Layers tab](layers-tab.md) |
| *Stopped waiting for …* | You clicked **Stop** after the server had the layer; the server carries on publishing it |
| *Stopped publishing …* | You clicked **Stop** before the server had the layer; the message says whether the server may still publish it |
| *Could not publish …* | A step failed; see [Report a problem](../how-to/report-a-problem.md). When the whole upload reached the server but no answer came back (the connection dropped, or a proxy in front of the server answered *502*, *503* or *504*), the message adds *The server may still publish it: check the Layers tab before publishing it again.* |

*On the web map* then says whether the map service lists the layer: *not checked, no WMS token
saved*, *not on the web map yet; it appears after the next refresh*, or *The web map didn't
accept the token*.

Then:

- **View Status** opens the layer in the [Layers tab](layers-tab.md).
- **Add to map** appears once the layer is Ready.
- **Publish another** returns to the form, also while the map check is still running: it carries
  on in the background and, when it ends, only updates the Layers tab (the layer's title) and the
  Style list (a style it made); the form, or the next publish, stays on screen.
- **Signing out or switching server** while a publish runs doesn't stop it: the server carries on, and
  when it ends the layer's title is kept for the server it was published to (the Layers tab shows
  it there).
- After a failure: **Report this problem** and **Copy details**.
