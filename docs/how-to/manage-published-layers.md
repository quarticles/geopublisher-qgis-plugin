# Manage your published layers

The **Layers** tab of the GeoPublisher panel lists the layers you published, from the plugin
or from the web app, and works like the Layers tab of the web app's GeoPublisher.

Open the panel with **Publish with GeoPublisher…** and click **Layers** in the sidebar.

## Find a layer

- Type in **Search layers by name or title**.
- Click a **Status** chip (Ready, Pending, Failed) or an **Availability** chip (Available,
  Unavailable) to show only those layers. Click the chip again, or **Clear Filter**, to show
  all.
- Click the **Status** column header to put Ready or Failed layers first.

The list refreshes every 10 seconds while the tab is on screen; the time of the last refresh is
under **Refresh**. Click **Refresh** to update it now.

## Check a layer's status

Select the layer. The **Layer Status** pane on the right shows, under **Details**:

- **Name**: the full name, `workspace:name`.
- **Status**:
  - **Ready**: the layer is on the web map.
  - **Pending**: the server is still setting it up. It turns Ready on its own.
  - **Failed**: the server couldn't set it up. The reason the server gives is shown under the status.
  - **Unknown**: the server didn't report a status.

## Change a layer's style

1. Select the layer and click **Edit** next to **Styles**.
2. In the **Styles** window, either:
   - pick one of your workspace's styles (search by name; the current one is listed first) and
     click **Apply Style**, or
   - click **From a QGIS layer…** and choose a layer in your project: its QGIS style is
     converted to SLD (QGIS markers the web map can't draw are replaced with the closest one),
     saved on the server as `layer-name` (or `layer-name-2`, … if taken in any workspace) and applied.

The new default style is listed with *(default)*, and the pane says *Default style set to …*.
To change what a style looks like, edit it in the [Styles tab](manage-styles.md).

## Change a layer's use cases

1. Select the layer and click **Edit** next to **Use cases**.
2. Tick the use cases you want, grouped by goal, choose the layer's **PDF report** section (or
   *Not in the report*), and click **Apply Use Cases**.

Saving replaces all of the layer's use cases. Keywords the window doesn't offer are listed under
*Other keywords* and kept unless you untick them
([what each use case does](../reference/use-cases.md)).

While the layer has a map popup, **GeoTIFF** stays on it (locked, under *Other keywords*):
The web map only shows popups on GeoTIFF layers, and doesn't add it back when use cases are
saved.

## Change a raster's map popup

The map popup is what the web map shows when someone clicks the layer.
Changing it doesn't publish the layer again: no upload, and the layer keeps its name, map
cache and access. Typical reasons:

- **Fix a template that's live:** the wrong title (layer name), gaps between class ranges, a
  formatting error, or NoData shown as a number instead of *No Data*.
- **Match a changed style:** after the layer's style changes on the server (class bounds, labels,
  more classes), **Generate** builds the popup again from the default style, so the map's
  legend and popup agree. A class the style draws transparent (opacity 0) keeps its place and
  its label: clicking those pixels still names their class.
- **Add a popup later** to a raster published without one; the server adds the GeoTIFF keyword.
  The point hazard lookup, points enrichment and the PDF report need one.
- **Change the wording:** the title, the *Type* label, the unit or decimals, or the labels people
  read, without changing the style.
- **Recover from a refused template:** when the server refused the template at publish time, the
  layer was published without it; fix it here.


1. Select the raster and click **Edit…** next to **Map popup**. The window opens on the template
   the server has now (or on **Generate**, from the layer's default server style, when it has none).
   When that template was generated (by GeoPublisher or process-data), **Generate** starts from
   its *Shows*, *Type*, unit, decimals (also more than 6) and No Data values (all of them), and
   keeps the band it reads, the extra rows process-data added after the pixel value (a *Source*
   row, for example), and its range row while the style has the same number of classes, so it
   gives the same template until you change something. When the class count differs, the range
   row is left out and Checks say so. Generate doesn't write spaces around the *Type* or unit, a
   rounding that isn't a whole number of decimals, or extra rows that were edited by hand into a
   form it can't read: when the server's template has one of these, Checks say what changes.
2. Edit the FTL, paste or load another, or **Generate** one, then click **Review Changes…**.
3. **Replace Map Popup?** shows what changes: removed lines in red with −, added ones in green
   with +, around each change or the **Whole template**. Each change's heading gives its lines in
   the new template (*Lines 12–18 of the new template*), or in the old one when the change only
   removes lines. **Back to Editing** returns to the
   window as you left it; **Replace on the server** saves it.

Nothing changes on the server before **Replace on the server**. The server checks the template first; if it
refuses it, the pane says why and **Edit…** shows the line. The server can't remove a layer's map
popup, only replace it, so there's no *None* here. Vector layers have no map popup, as on the
Publish tab.

## Choose who can see a layer

Use the **Access** tab: see [Choose which roles can see a layer](manage-layer-access.md).

## Unpublish a layer

1. Select the layer, open the **Unpublish** tab and click **Unpublish Layer**.
2. Confirm.

The layer is removed from the server and its map for everyone, together with its access
settings. This can't be undone.

If layers in your QGIS project show it from the map service (added with **Add to map**, or
by hand from the same server), the confirmation lists them, with **Also remove N layers
from this project** ticked. They are removed once the server has unpublished the layer; untick it
to keep them. If unpublishing fails, nothing is removed. The layer you published from (your
file or database table) is never among them, nor are WMS layers that show other layers too.
Only the layer's own name counts, bare or with your workspace prefix (`flood-depth` or
`<your workspace>:flood-depth`): another workspace's layer with the same name, such as
`OTHER:flood-depth`, stays.

## Add a layer to the map

Select it and click **Add to map** (or double-click the row). See
[Add a published layer to the map](add-a-layer-to-the-map.md). Failed layers can't be added.
