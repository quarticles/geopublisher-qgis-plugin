# Publish a vector layer

Publish any vector layer QGIS can open (a file, a PostGIS table, a WFS layer…) to the server.

1. Select the layer in the **Layers** panel and click **Publish with GeoPublisher…** on the toolbar, or
   right-click the layer → **Publish with GeoPublisher…**. The GeoPublisher panel opens on
   **Publish a Vector**; sign in if asked.
   With the panel open, clicking another layer in the **Layers** panel selects it in the
   Publish tab.
2. Check **Name**. It becomes the layer's name on the server and on its map, so it must be unique
   in your workspace and follow [the naming rules](../reference/rules.md#layer-name). The line
   under it says **Available** when it's fine.
3. Check **Title**. It's required for vector layers.
4. Check the projection:
   - **EPSG Source** is the layer's CRS; leave it unless the layer's CRS is wrong.
   - **EPSG Target** is the CRS the server keeps the layer in, `3857` by default.
5. Choose a **Style**: *This layer's QGIS style* (default) is converted to SLD and uploaded;
   or pick one of your workspace's styles. Type part of a style's name in the box to list only
   the styles that contain it.
6. Optionally:
   - **Target Table**: the PostGIS table name; the server uses `<workspace>_<name>` when empty. The server
     lowercases it and turns other characters into `_`; the hint shows the name it will use.
   - **Use cases**: click **Browse All…** to choose where the layer shows up on the server (clickable
     points, shape selection, point hazard lookup, points enrichment, PDF report); click a chip
     to remove it. See [what each one does](../reference/use-cases.md).
   - **Only selected features**: shown when features are selected on the map; tick it to
     publish just those.
7. Read **Checks**: red lines (for example *The layer has no features*) must be fixed first;
   **Details** lists what the plugin does for you: reprojection, repairing invalid geometries.
8. Click **Publish**, check the summary in **Commit Publish?** and click **Commit Publish**.
   Follow the steps until **Published**; you can keep working meanwhile.

Then **View Status** shows the layer in the Layers tab.

## Good to know

- **Filters are respected.** If the layer has a filter (Layer Properties → Source → Query
  Builder), only the filtered features are published.
- **Publish part of a layer** by selecting features on the map and ticking **Only selected
  features**. It's unticked by default, as in QGIS's *Save only selected features*; Checks
  reminds you when the layer has a selection. The selection at **Commit Publish** is what's
  published.
- **Zoom levels carry over.** When *This layer's QGIS style* is used, the layer's scale range
  (Layer Properties → Rendering → *Scale dependent visibility*) and its labels' scale range
  (Labels → Rendering → *Visible only between scales*) are part of the published style, so
  The web map shows the layer and its labels only between those scales. A rule-based rule's own
  range is kept, within the layer's range. The web map measures scale at the equator and QGIS
  at the map's centre, so away from the equator the layer switches on and off at a slightly
  different zoom than in QGIS: about half a zoom level in central Europe.
- **Only the layer's fields are sent**, with geometries as multi-part geometries in the Target
  EPSG. See [what the server receives](../reference/data-formats.md).
- **Large files**: the upload goes to the server in one request, so the server's upload limit
  applies. For big files, put them in the server's cloud storage and
  [publish them from there](publish-from-azure.md).
- **A name that's taken** can't be reused. Choose another name, or unpublish the old layer in
  the [Layers tab](manage-published-layers.md#unpublish-a-layer) first.
