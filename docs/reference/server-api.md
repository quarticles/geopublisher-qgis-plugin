# Server API calls

The plugin only uses the server's existing public API; it needs no change on the server side. All
paths are relative to the server, for example `https://geopublisher.example.com`.

## Authentication

| Call | Purpose |
|---|---|
| `POST /graph/api/v1/login` `{"username", "password"}` → `{"jwt"}` | Sign in |

Every other call sends `Authorization: Bearer <jwt>`. The plugin signs in again on its own two
minutes before the token expires, and once more if the server answers 401.

The token's claims include the user's rights (`{"rights": {"rights": [{"name": …}]}}`). The
plugin reads them, without verifying the token, only to decide whether to show the Access tab
(`WRITE_PUBLISHING` or `MANAGE_ROLES_SUBSET_LAYER_ACCESS`, as the web app does).

**API tokens.** Signed in with an API token, the plugin skips `/login` and sends the token
bare: `Authorization: <token>`, without `Bearer`, which the server reads as a JWT. The server answers
401 for an unknown or disabled token, or one outside its IP or website allow-lists. It
answers 403 without `WRITE_PUBLISHING`, or when no role of the token sets
`geopublisher:workspace`. A 401 isn't retried. The server refuses `/layer-access` to tokens (403).

The map service, `/graph/layers/wms/`, is separate: it takes a **WMS token**
(sent as an `Authorization` header through a QGIS *API Header* authentication configuration),
not the sign-in token.

## GeoPublisher endpoints

Base path: `/graph/api/v1/geopublisher`. `{name}` is the layer name without the workspace
prefix.

### Reading

| Call | Used for |
|---|---|
| `GET /styles/workspace` → `{"workspace", "styles"}` | The publishing workspace (sign-in) and its styles (Styles tab, Style lists) |
| `GET /styles/{style}` → `{"name", "workspace", "format", "body"}` | Open a style in the Styles tab |
| `GET /layers` → `{"layers": [{"name", "layer_type", "status", "enabled"}]}` | Layers and Access tabs, name availability |
| `GET /layers/{name}` → `{"status", "enabled", "keywords"}` | Waiting for Ready (a condition's message says what the server waits for; it goes to the publish log); raster use cases (vectors return none) |
| `GET /styles/layer/{name}` → `{"default_style", "styles"}` | Styles in the Layer Status pane |
| `GET /raster/azure/files` → `{"files": [{"key", "size"}]}` | Recognising files in the server's cloud storage |
| `GET /layer-access?layer_name=ws:name` → `{"with_access", "without_access"}` | Access tab (needs `MANAGE_ROLES_SUBSET_LAYER_ACCESS`) |

`status` is `{"ready", "conditions": [{"type", "status", "message"}]}`; a condition
`Failed=True` means the layer failed, with its `message` as the reason.

### Publishing

| Call | Used for |
|---|---|
| `POST /publish/style` `{"name", "params": {"body", "format": "sld"}}` | Upload the QGIS style; New Style in the Styles tab |
| `POST /vector` (multipart: `file`, `name`, `title`, `default_style`, `keywords` comma-separated, `input_layer`, `target_srid`, optional `target_table`) → 202 `{"import_id"}` | Upload a vector GeoPackage (already in the target CRS, so no `source_srid`) |
| `GET /vector/status?import_id=` → `{"status", "last_error"}` | Follow a vector import (`Importing`, `Imported`, `Published`, `Failed`) |
| `POST /raster` (multipart: `file`, `name`, `title`, `srs=EPSG:3857`, `default_style`, repeated `keywords`, `ftl`, `zoom_start=0`, `zoom_stop`) → 201 | Upload a raster (the server's validator only accepts EPSG:3857); `zoom_stop` (1–12) follows the raster's resolution, so the server doesn't cache tiles past it |
| `POST /raster/azure` `{"key", "name", "title", "default_style", "target_srid", "keywords"}` → 202 `{"import_id"}` | Raster in place; `target_srid` from the SRS field |
| `GET /raster/azure/status?import_id=` | Follow a raster conversion (`Converting`, `Converted`, `Published`, `Failed`) |
| `POST /vector/azure` `{"key", "name", "title", "default_style", "keywords", "input_layer", "target_srid", "source_srid", "target_table"}` → 202 `{"import_id"}` | Vector in place; optional fields only when set |

EPSG codes are sent as bare numbers (`3857`); the server uses `3857` and the table
`<workspace>_<name>` when they're left out.

### Changing a published layer

| Call | Used for |
|---|---|
| `PATCH /layers/{name}/style` (raster) or `/vector/{name}/style` `{"style"}` | Change the default style |
| `PATCH /layers/{name}/keywords` or `/vector/{name}/keywords` `{"keywords": [...]}` | Replace the use cases |
| `POST /layer-access` `{"layer_name", "role_ids"}` | Set which of the roles you manage have access |
| `PUT /styles/{style}` `{"body", "format"}` | Save a style's body in the Styles tab |
| `DELETE /raster/{name}` or `/vector/{name}` | Unpublish |

PATCH is sent through `QgsNetworkAccessManager` because `QgsBlockingNetworkRequest` has no
PATCH (PUT uses `QgsBlockingNetworkRequest.put`); all calls go through QGIS networking, so QGIS's proxy and SSL settings apply.
The server's answers are always read live, never from QGIS's network cache: `QgsBlockingNetworkRequest`
answers a failed request with the cached answer to the same URL, so the plugin removes the URL
from the cache before each call.

## Map service

| Call | Used for |
|---|---|
| `GET /graph/layers/wms/?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities` | Find the layer's WMS name and titles; *On the web map* step |
| WMS `GetMap` (by QGIS) | Showing a layer added with **Add to map** |

## Error messages

The server answers errors as `{"message": "…"}`; the plugin shows that message. Some statuses get a
clearer text: 401 *The server ended the session. Sign in again.* (with an API token: *This API
token isn't valid. Check it, or ask your administrator for help.*), 403 *You aren't allowed to do
this. Ask your administrator for help.* (*… can't publish layers* when publishing or signing in),
409 *A layer with this name already exists: …*, 413 *The file is too large for the server.* The
call, its status and the server's message aren't in the text: they're kept for the problem report
(*Recent problems*) and, while publishing, written to the publish log.
