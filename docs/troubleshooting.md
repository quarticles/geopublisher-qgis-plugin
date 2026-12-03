# Troubleshooting

## Signing in

A refused sign-in says what to do in one sentence. The exact reason (the server's answer, the
missing right) goes into the problem report: click **Report this problem…** under the message to
send it. The notes below are for you or your administrator.

**"Wrong username or password. Check them, or ask your administrator for help."**
Check your credentials in the web app. The account may also be disabled or expired. Accounts that
only sign in with Microsoft aren't supported.

**"This API token isn't valid. Check it, or ask your administrator for help."**
Check the token in the web app: it may be wrong, disabled or deleted. A token limited to some IP
addresses must include yours. A token limited to some websites can't be used from QGIS,
which sends no website. A server version without API tokens for GeoPublisher also refuses
every token this way.

**"This API token can't publish layers."** / **"… can't publish yet: it has no workspace."**
Your administrator must give the token the `WRITE_PUBLISHING` right, and set `geopublisher:workspace`
on one of its roles (for an account: set its publishing workspace).

**"No GeoPublisher server answered at this address."**
Use the address you open the web app with, for example `https://geopublisher.example.com`.

**"Cannot reach https://…"**
Check the server address and your network or proxy. The plugin uses QGIS's proxy settings
(Settings → Options → Network).

**"You aren't allowed to do this. Ask your administrator for help."**
The server refused the action for your account or token. The report has the server's reason.

**I'm asked to sign in every time.**
Tick **Remember me**. If QGIS says the password wasn't saved, set up the QGIS master password
(Settings → Options → Authentication).

## Publishing

**Publish is greyed out.**
Look for red lines in **Checks**: they must be fixed first.

**"Fix the highlighted fields before publishing."**
A field says what's wrong: **Name**, **Title** (required for vectors), or an EPSG code
(**EPSG Source/Target** take a bare code such as `3857`).

**"You already published a layer with this name."**
Choose another name, or unpublish the old layer in the Layers tab first.

**"The server could not import the layer: …" / "The server couldn't set up the layer: …"**
The server's own error is shown after the colon. Use **Report this problem** to send it with all
the details.

**"The server could not import the layer: import job failed"** (a vector)
One cause is a table name over 63 characters: the server names the table `workspace_name`, and its
import refuses longer ones. Version 1.6.0 and later say so before publishing; shorten the **Name**, or
type a shorter **Target Table** (see [target table](reference/rules.md#target-table)).

**"The table name … has … characters; the server's import allows at most 63."**
The vector's table, `workspace_name` or the **Target Table**, is too long for the server's import.
Shorten the **Name**, or type a shorter **Target Table**.

**"The server has the layer and is still publishing it."**
Not an error: the import took more than 30 minutes, or the server didn't answer the status requests
for 5 minutes. The server keeps importing; watch the layer in the **Layers** tab. A status request
that fails now and then is retried, as in the web app.

**"The server has the layer and is still setting it up."**
Not an error: setting it up took more than 10 minutes. Watch the layer in the **Layers** tab; it
turns Ready on its own. The publish log (**Log**) says what the server is waiting for.

**"The file is too large for the server."**
Put the file in the server's cloud storage and [publish it from there](how-to/publish-from-azure.md).

**"The VRT points to files that can't be read: …"**
The VRT names files that were moved, renamed or deleted, or that sit somewhere the layer's
credentials can't reach. Rebuild the VRT from the files where they are now (*Raster →
Miscellaneous → Build Virtual Raster*). See [VRT rasters](how-to/publish-a-raster.md#vrt-rasters).

**I can't change the raster SRS.**
The server only accepts uploaded rasters in EPSG:3857, so the plugin converts them and the field is
locked. Only files in the server's cloud storage, which the server converts itself, can use another SRS.

**The Data choice doesn't appear for my Azure file.**
The file isn't in the server's own container, or its size differs from the one the server lists (a
different file with the same name). Checks → Details explains why a copy is uploaded.

## After publishing

**"On the web map — not checked, no WMS token saved."**
Signed in with a username and password and no WMS token saved. Save one (account menu →
**Change WMS token…**) to have the plugin check the map service, or sign in with an API
token, which reads the map itself. QGIS 3 and 4 keep separate settings.

**"… isn't on the web map yet."**
The map service refreshes its layer list periodically; wait a few minutes. Only your
workspace's layer counts, `<your workspace>:<name>`: another workspace's layer with the same name
on the web map isn't added in its place. If it never
appears, the WMS token's role has no access to the layer: grant it in the
[Access tab](how-to/manage-layer-access.md) or ask your administrator for help.

**There's no Access tab.**
As in the web app, it's only shown with `WRITE_PUBLISHING` or
`MANAGE_ROLES_SUBSET_LAYER_ACCESS`. Ask your administrator.

**"QGIS style: The style uses images on this computer …"**
The layer is styled with image symbols the web map can't read from your computer: PNG or other
images, or SVGs on a server that doesn't store icons yet. Use markers instead, or pick an existing
server style ([details](reference/styles-tab.md#svg-and-image-symbols)).

**"QGIS style: SVG icon … has <script> / links to … / …"**
The server refuses that SVG file. Pick another SVG in QGIS, or fix the file
([the server's rules](reference/styles-tab.md#svg-and-image-symbols)).

**"The web map doesn't have the style's icons yet …"**
The icons were uploaded but the web map hasn't got them in time. Try again a minute later: the
uploaded icons are reused.

**"The style can't be applied to …" / a layer greyed in Apply to QGIS Layer.**
The layer can't show what the style draws (lines on a point layer, a raster style on a vector
layer…). Choose a layer of the matching geometry
([which layers can take a style](how-to/apply-an-sld-to-a-layer.md#good-to-know)).

**"QGIS couldn't read the style: …. The layer's style wasn't changed."**
QGIS's own SLD reader refused it; its reason follows. Nothing changed on the layer.

**An applied style looks different from the web map.**
*Apply Style?* and the line after applying list what QGIS can't read: markers drawn as circles,
functions, labels. See [what QGIS reads](reference/data-formats.md#sld-to-qgis-style).

**"Save failed" in the Styles tab.**
The server refused the style body; its reason follows. Check that the SLD is valid XML.

**The web map says a style is invalid, or the layer's legend fails ("The specified mark … was not found").**
The style uses a QGIS point marker the web map can't draw, such as `star_diamond`. Open it in
the Styles tab, click **Save Style**, then **Replace markers** and save again. Styles the
plugin makes from QGIS layers get the replacement on their own
([list](reference/styles-tab.md#sld-checks)).

**Where did the Publish and My layers windows go?**
Since 1.3.0 everything is in the GeoPublisher panel, docked at the bottom of QGIS: **Publish**
and **Layers** are tabs in its sidebar.

**The Layers tab shows names instead of titles.**
Layers published from the web app, or before the plugin recorded titles, have no known title.
Save a WMS token: titles are then read from the map service.

**A vector layer shows no use cases.**
The server only reports vector layers' use cases from its October 2026 versions. On an older server
they show as none; saving with **Edit** replaces whatever is set.

## Still stuck

Use **Report an issue…** in the account menu (your username, top right of the GeoPublisher
panel).
