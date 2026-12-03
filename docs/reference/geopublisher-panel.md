# GeoPublisher panel

Everything the plugin does happens in one QGIS panel, laid out like the web app's GeoPublisher:

```
┌ GeoPublisher ─ Publish raster and vector layers, and manage styles…   username ▾ ┐
│ Layers   12 │                                                                 │
│ Publish     │                  the selected tab                               │
│ Access      │                                                                 │
│ Styles   13 │                                                                 │
└─────────────┴─────────────────────────────────────────────────────────────────┘
```

## Opening it

**Publish with GeoPublisher…** on the toolbar, in **Plugins → GeoPublisher**, or in a layer's
right-click menu opens the panel on the **Publish** tab with that layer selected.

The first time, the panel docks at the **bottom** of the QGIS window. Like any QGIS panel you
can drag it to another side, float it, or close it with its ✕, and reopen it with
**Publish with GeoPublisher…**.

## Signing in

While you're signed out, the panel shows the sign-in form instead of the tabs:

| Field | |
|---|---|
| **Server** | The address you open the web app with, for example `https://geopublisher.example.com`. Servers you used before are in the list |
| **Sign in with** | *API token* (the default for a new server), or *Username and password*. The form remembers the choice per server; a server you signed in to with a password before version 1.6 opens on *Username and password*, and its saved password still signs you in |
| **API token** | An API token with `WRITE_PUBLISHING`, and `READ_GEOSERVER` for **Add to map**: the same token reads the web map, so there's no WMS token to set. Its workspace comes from its roles' `geopublisher:workspace` property. Layers published with it belong to the token. The header shows *API token*, and there's no Access tab |
| **Username**, **Password** | Your account. Accounts that only sign in with Microsoft aren't supported yet. **Add to map** then needs a WMS token |
| **Remember me** | Keeps the token or password in the QGIS password manager, so the plugin signs you in on its own next time |

Under the form, one line says where to get what you need: *Need an API token? Ask your
administrator.* or *Need an account? Ask your administrator. Microsoft sign-in isn't
supported.*

A refused sign-in shows one plain sentence, such as *This API token isn't valid. Check it, or ask
your administrator for help.* or *No GeoPublisher server answered at this address. Use the address
you open the web app with.* ([all of them](../troubleshooting.md#signing-in)), and **Report this
problem…**, which sends the exact reason (the server's answer, the missing right) to support.

When you open the panel from **Publish with GeoPublisher…** while signed out, it goes to the Publish
tab with that layer as soon as you sign in.

## Header

**GeoPublisher** and *Publish raster and vector layers, and manage styles, access, and
availability.* on the left; your account (`username ▾`) on the right. Its menu:

| Item | What it does |
|---|---|
| *Workspace: …* | Your publishing workspace (set on your account by your administrator) |
| *Server: …* | The server you're signed in to |
| **Switch server…** | Sign out and show the sign-in form |
| **Change WMS token…** | Save the WMS token **Add to map** uses ([details](../how-to/add-a-layer-to-the-map.md)). Signed in with an API token, the map uses that token, and the WMS token only when the map refuses it (a token without `READ_GEOSERVER`) |
| **Report an issue…** | Email the Quarticle team ([details](../how-to/report-a-problem.md)) |
| **About GeoPublisher…** | Version and credits |
| **Sign out** | Sign out; a remembered password or token is kept for next time |
| **Sign out and forget** | Sign out and remove the remembered password or token for this server, and the map logins kept for API tokens ([details](settings-and-security.md)) |

## Sidebar

| Tab | Count | Reference |
|---|---|---|
| **Layers** | Your published layers | [Layers tab](layers-tab.md) |
| **Publish** | | [Publish tab](publish-tab.md) |
| **Access** | | [Access tab](access-tab.md). Only shown with `WRITE_PUBLISHING` or `MANAGE_ROLES_SUBSET_LAYER_ACCESS`, as in the web app |
| **Styles** | Your workspace's styles | [Styles tab](styles-tab.md) |

Each tab is built the first time you open it after signing in, and dropped when you sign out.
