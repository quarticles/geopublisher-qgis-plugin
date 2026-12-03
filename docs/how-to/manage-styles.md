# Manage your workspace's styles

The **Styles** tab of the GeoPublisher panel lists your workspace's styles, as in the web
app. A style changed here changes every layer that uses it.

## Edit a style

1. Open the **Styles** tab and click the style (use **Search styles by name** to find it).
2. Edit its SLD on the right.
3. Click **Save Style**.

The plugin checks the SLD first: invalid XML or missing parts are listed under the editor and
nothing is sent. A point marker the web map can't draw, or an image on your computer, doesn't stop
the save (the server accepts it) but is listed as a warning; for a marker, click **Replace markers**
([details](../reference/styles-tab.md#sld-checks)). If the server still refuses the body, its reason
is shown and nothing changes.

## Create a style

1. Click **+ New**.
2. Type a **Style name**.
3. Fill in **Style body**, one of three ways:
   - paste the SLD;
   - click **Open File…** and choose an `.sld` or `.xml` file: the name is set to the
     file's name (replacing one already there), and SVG icons beside the file
     (`icons/plane.svg`) are uploaded with the style. The body shows the file as written; an icon it names that isn't beside the
     file stops **Create Style** and is named;
   - click **From QGIS layer** and choose a layer of your project: its QGIS style is converted
     to SLD (and the name is set to the layer's name; a body already there is replaced only after
     you confirm). QGIS markers the web map can't draw,
     like `star_diamond`, are replaced with the closest one it has, and the plugin says which.
4. Click **Create Style**.

The new style opens in the editor and can be chosen straight away in the Publish tab's
**Style** list, or set as a published layer's default style from the Layers tab
([details](manage-published-layers.md#change-a-layers-style)).

## Good to know

- **Only SLD is accepted** when creating, as in the web app.
- **Styles are checked before they're sent.** The server only checks an SLD's structure; the plugin
  also checks the point markers, so the web map can draw the layer and its legend.
- **Names must be unique** in your workspace; the plugin tells you before sending anything.
  The server also refuses a name another workspace uses, though you can't see those styles.
- The list is read again each time you open this tab, so styles made in the web app appear.
- To set which style a layer **uses**, go to the Layers tab; this tab changes what a style
  **looks like**.
- To see a style on a layer in **QGIS**, click **Apply to QGIS Layer**: see
  [Apply an SLD to a QGIS layer](apply-an-sld-to-a-layer.md).
