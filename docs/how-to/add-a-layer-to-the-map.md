# Add a published layer to the QGIS map

Add a layer from the server back to your QGIS project, served by the map service (WMS).

## Signed in with an API token

Nothing to set up: the token you signed in with also reads the map service
(`/graph/layers/wms/`), so it sees the layers you publish with it. It needs the
`READ_GEOSERVER` right. The remembered token gets an entry in the QGIS password manager
(`GeoPublisher WMS (API token …1234) @ server`), kept while that token is remembered. Signing in with
another token, or with this one without **Remember me**, removes it, and the layers added with it
stop drawing: add them again. Without **Remember me**, the entry is for this QGIS session only:
it's removed when you sign out or quit QGIS (or at the next start, if QGIS crashed), and the
layers added with it stop drawing (add them again after signing in). Updating the plugin keeps it,
so the project's published layers keep drawing.

The map is asked with the token itself first. Only if it refuses the token (no
`READ_GEOSERVER`) does the plugin use the WMS token saved for this server, or ask for one; nothing
is saved for a token the map refused. The check after publishing and the Layers tab's titles
follow the same order.

## Signed in with a username and password: save a WMS token once

The map service accepts **WMS tokens**, not your password sign-in. Get a WMS token
from the web app, then either:

- click **Add to map** anywhere: the first time, the plugin asks you to paste the token; or
- open the account menu (your username, top right of the GeoPublisher panel) → **Change WMS
  token…**.

The token is saved in the QGIS password manager as an *API Header* configuration, per server.
QGIS 3 and QGIS 4 keep separate settings, so save it in each one you use.

## Add the layer

Any of these:

- After publishing, click **Add to map** in the Publish tab, or in the QGIS message bar if
  you closed the panel. It appears once the layer is Ready. The message bar's button adds the
  layer it names, also once you've started publishing another.
- In the **Layers** tab, select the layer and click **Add to map**, or double-click the row.

The layer is added as a WMS layer, named after its title, in:

- **EPSG:4326** when the QGIS project is in EPSG:4326 (and the web map offers it): the server draws
  the layer in 4326. In 3857, layers that reach the poles stayed blank in a 4326 project.
- **EPSG:3857** otherwise: the web map caches its tiles in 3857, so it's the quickest.

The CRS is chosen when you add the layer. If you change the project's CRS to or from EPSG:4326
afterwards, remove the layer and add it again.

Only your own layer is added: the web map serves it as `<your workspace>:<name>`. All workspaces
share that map, so another workspace's layer with the same name (`OTHER:flood-depth` for your
`flood-depth`) is never added in its place; until yours is listed, Add to map says it isn't on
the map yet.

## When the layer can't be added

- *“…” isn't on the web map yet*: either the map service hasn't refreshed its layer list
  yet (wait a few minutes and try again; another workspace's layer with the same name doesn't
  count), or your WMS token's role has no access to the layer
  (ask your administrator to add the layer to the token's role, or
  [grant access](manage-layer-access.md) yourself).
- *The map service didn't accept the saved WMS token*: paste a new one when asked.
- *The web map didn't accept your API token. Ask your administrator for help, or use a WMS
  token*: the token needs the `READ_GEOSERVER` right (the problem report says so too). Meanwhile, paste a WMS token when asked: it's
  saved (account menu → **Change WMS token…**) and used whenever the map refuses the API token,
  also for the check after publishing and the Layers tab's titles.
