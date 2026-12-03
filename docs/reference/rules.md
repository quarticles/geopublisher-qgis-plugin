# Naming rules

These rules mirror what the web app's GeoPublisher enforces, so a layer the plugin accepts is a
layer the server accepts.

## Layer name

- Required, at most **63** characters.
- Lowercase letters `a–z`, digits `0–9` and `-`; dots separate parts.
- Starts and ends with a letter or digit (each part, when there are dots).
- Must not already be used by one of your layers in the workspace.

Formally (an RFC 1123 subdomain):

```
^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$
```

The suggested name is made from the QGIS layer name: lowercased, and every run of other
characters becomes `-`. *Natura_2000 Sites (EU)* → `natura-2000-sites-eu`. For a vector layer,
the suggestion is also short enough for its default table (below) to fit: a long name is cut
where a word ends. A workspace of 62 characters or more leaves no room for any name in that
table: the name is then suggested as for a raster, and the layer needs a shorter **Target Table**.

On the server the layer becomes `workspace:name`. A vector layer's table is the **Target Table**, or
`workspace_name` when it's empty, lowercased, with every run of characters other than `a–z`,
`0–9` and `_` turned into `_`: `MYWORKSPACE` + `natura-2000` → `myworkspace_natura_2000`. The
Publish tab shows the name the server will use.

## Target table

The server's import into PostGIS only accepts a table name of at most **63** characters (PostgreSQL's
limit) that starts with a letter or `_`:

```
^[a-z_][a-z0-9_]{0,62}$
```

The server checks only the layer name before it starts the import, so a valid 63-character name can
still make a table that's too long: `geopublisher` + a 63-character name is 76 characters. The
import then fails after a few minutes with *import job failed*. The Publish tab refuses such a
table before publishing: shorten the **Name**, or type a shorter **Target Table**.

## Title

- **Vector layers:** required.
- **Rasters:** optional; when empty, the name is sent as the title.

The suggested title is the layer's QGIS Server title, or its name with `_` and `-` turned into
spaces and each word capitalised: *flood_depth-ro* → *Flood Depth Ro*.

## Use cases

Use cases are the server's layer keywords: see [Use cases](use-cases.md) for what each one does in
the web app, the keyword it sends and what it needs.

## Style names

A style uploaded from QGIS takes the layer's name. If a style with that name already exists, in
your workspace or in another one (the server's style names are unique across workspaces), `-2`,
`-3`, … is added.

The style is created before the layer. The server can't delete styles, so when the publish then
fails, the style stays in your Style Library; publishing the same QGIS style again uses it
instead of adding another copy.
