# Settings, credentials and privacy

## Where things are stored

| What | Where |
|---|---|
| Your password (with **Remember me**) | QGIS password manager, as a *Basic* authentication configuration named `GeoPublisher · user @ server` |
| API token (with **Remember me**) | QGIS password manager, as an *API Header* configuration named `GeoPublisher API token @ server` |
| WMS token (password sign-in) | QGIS password manager, as an *API Header* configuration named `GeoPublisher WMS @ server` |
| API token, for the web map | With **Remember me**: QGIS password manager, one *API Header* configuration per token, named `GeoPublisher WMS (API token …1234) @ server`, made the first time **Add to map** adds a layer: QGIS layers keep it to draw. Removed when that token is no longer remembered (signed in again without **Remember me**, or another token signed in), so a token you stopped using doesn't stay in the password manager. Without **Remember me**: one named `GeoPublisher WMS (this session only, API token …1234) @ server`, made by **Add to map** and removed when you sign out or quit QGIS, so layers added with it stop drawing then. Updating or disabling the plugin keeps it until QGIS quits, so the project's published layers keep drawing. If QGIS crashed, it's removed at the next start or sign-in, also where every QGIS run gets the same process id (Flatpak); one made by another QGIS window that's still open is kept. If it was removed meanwhile (by hand in the password manager), **Add to map** makes it again. The check after publishing and the Layers tab's titles send the token itself and save nothing. Never used to sign you in |
| Servers you used, last server, username and sign-in method per server | QGIS settings, under `geopublisher/v1/` (versions up to 1.5 used another folder name; the first start of 1.6 copies those settings, see [Upgrading from 1.5](../getting-started.md#upgrading-from-15)) |
| IDs of the configurations above | QGIS settings (IDs only, never the secrets) |
| Titles and use cases of layers published or edited from the plugin | QGIS settings, per server (the server doesn't report titles, nor vector use cases) |

The QGIS password manager is protected by your QGIS master password. If QGIS can't save to it,
the plugin says *the password wasn't saved* and you're asked to sign in next time.

Settings are per QGIS profile, and QGIS 3 and QGIS 4 keep separate profiles: sign in and save
the WMS token (password sign-in) in each.

To remove everything: **Sign out and forget** in the account menu removes the saved password or
API token and the map logins kept for API tokens, for that server, except the session-only
ones of another QGIS window that's still open: its layers keep drawing. The WMS token saved for a
password sign-in stays: delete the `GeoPublisher WMS @ server` entry in **Settings → Options →
Authentication**.

## Sign-in session

The plugin signs in with your username and password and keeps the session token (JWT)
in memory only. It signs in again before the token expires.

With an API token there's no session: the token is sent on every call, and the server checks it
each time (disabled tokens, IP and website allow-lists, rate limits). QGIS sends no website,
so a token limited to some websites is refused. A token is never an admin.

## Network

All requests go through QGIS networking, so QGIS's proxy, SSL and timeout settings apply.
Cloud rasters are read with the credentials QGIS already uses for those layers.

## Problem reports

Reports (see [Report a problem](../how-to/report-a-problem.md)) are only sent when you send
the email yourself. They never include passwords, tokens, cloud credentials or full data
paths; secrets in error messages are masked.
