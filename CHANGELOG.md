# Changelog

All notable changes to GeoPublisher are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[semantic versioning](https://semver.org).

## [Unreleased]

### Changed

- The README links to the plugin's page in the official QGIS plugin repository.

## [1.6.2] - 2026-12-03

### Changed

- The plugin manager's **About** text, the About window, the README and the docs describe what
  the plugin publishes to, Quarticle's cloud-based location intelligence platform, instead of "a
  GeoPublisher server". The sign-in error for a wrong address now reads *Nothing answered at this
  address. Use the address you open the platform with.*

### Fixed

- The plugin passes the plugins.qgis.org security scan, which blocked 1.6.1.

### Security

- XML (SLDs, SVG icons, QGIS styles, WMS capabilities) is read with the plugin's own safe reader:
  entities that point outside the document and entity-expansion bombs are refused, as defusedxml
  does. Styles, icons and the hashes stored in projects come out exactly as before.
- Errors the plugin carries on after (tidying up at sign-in, start or quit, a style colour it
  can't read) are written to the GeoPublisher log instead of being dropped silently.

## [1.6.1] - 2026-12-03

### Changed

- The repository is now `quarticles/geopublisher-qgis-plugin`: the plugin manager's links
  (code, issues, home page) and the docs' Releases links use the new address.
- **Report this problem** sends the email to contact@quarticle.ch only, with no hidden copy to a
  personal address.
- The plugin manager's **About** text and the README say how to get an account: ask your
  organisation's administrator or write to contact@quarticle.ch. The docs explain installing
  from the QGIS plugin repository, and use `geopublisher.example.com` as the example server.
- **No server is filled in** before your first sign-in: type your server's address (the box shows
  an example). The development server was pre-filled and always listed among your servers.
- **Needs QGIS 3.44 or later** (the current long-term release), the oldest version the plugin
  is tested on. It said 3.40, but 3.40 and 3.42 were never tested, and a 3.42 build failed to
  publish rasters.

### Fixed

- Publishing a raster failed at **Prepare data** in QGIS builds with an older GDAL (seen in
  QGIS 3.42.1 on macOS): `module 'osgeo.gdal' has no attribute 'SetThreadLocalConfigOption'`.

## [1.6.0] - 2026-12-02

### Added

- **Use-case checks**, in the Publish tab's Checks and the Use Cases window: *Select portfolio
  sites by clicking a shape* with a map popup, or more than one PDF report section, is an error;
  the point hazard lookup, points enrichment or a PDF section without a map popup, and *Clickable
  points* or *Select portfolio sites* on a raster, are warnings.
- A [Use cases](docs/reference/use-cases.md) reference page: what each use case does on the server,
  the keyword it sends and what it needs.
- The plugin is licensed under the **GNU GPL, version 2 or later** (`LICENSE`, also in the
  plugin zip), as the QGIS plugin repository requires.

- **VRT rasters** (GDAL virtual rasters, such as a mosaic from *Build Virtual Raster*) can be
  published, from disk or the cloud: the plugin converts them to one GeoTIFF in the server's format.
  Checks shows how many files the VRT uses and names any it can't read.
- **Open an SLD file** in the Styles tab's New Style form (**Open File…**): the file fills the
  style body as written and names the style after the file (replacing a name already there), in
  the encoding it declares (UTF-8, UTF-16, UTF-32 or another one its declaration names). SVG
  icons beside the file are uploaded with the style; one that's missing is named before anything is sent. A body already typed is replaced only once
  you confirm. **Apply to QGIS Layer** draws those icons from the file's folder too.
- **Apply an SLD to a QGIS layer** from the Styles tab (**Apply to QGIS Layer**), for a style from
  the Style Library or a pasted one, on vector layers and rasters. Raster colour maps become
  QGIS's pseudocolor, paletted, multiband or gray renderers (QGIS can't read raster SLDs itself). The line under a pasted SLD checks it as you type; the menu
  lists the layers that can take it first and greys the others with the reason; **Apply Style?**
  shows what carries over and what QGIS can't read. The SLD becomes a new style in the layer's
  style list, so the layer's own style is kept, and **Undo** puts it back (applying the same style
  again keeps its earlier copy for Undo). After a server style is applied, the Publish tab chooses
  it for that layer, so publishing doesn't make a new style from it, until the layer's symbols,
  labels or scale range change in QGIS or the style is saved on the server again; it's remembered with
  the project, and a style chosen by hand stays.
- **Unpublish** lists the layers in your QGIS project that show the layer from the web map
  (Add to map's, or added by hand) and, with **Also remove N layers from this project** ticked,
  removes them once the server has unpublished it.
- **Edit a published raster's map popup** in Layer Status (Map popup, **Edit…**): the window opens
  on the template the server has now, **Review Changes…** shows what changes (− and + lines, or the
  whole template), and **Replace on the server** saves it. Nothing is sent before that.
- While a raster has a map popup, **GeoTIFF** is locked in its use cases: the web map only shows
  popups on GeoTIFF layers.

- **SVG markers and SVG fills** in QGIS styles are uploaded with the style, as the workspace's icons, with the
  symbol's colours in each file: when publishing with the QGIS style, creating or saving a style in
  the Styles tab, and changing a layer's style from a QGIS layer. The server's rules for icons are
  checked first. Needs a server version that stores icons; on an older one such
  styles are still refused.
- **Stop** while publishing. Before the server has the layer nothing is published; after, the plugin
  stops waiting and the server carries on.
- **Log** on the Publish tab: every step and request to the server with the server's answer and timings,
  with a copy icon. Also in QGIS's Log Messages (tab *GeoPublisher*) and in issue reports.
  Tokens, passwords and signed URLs are redacted.
- While the server sets up a layer, its reason (e.g. a missing dependency) goes to the log.
- **Map popup** for rasters, in the Publish tab's options: what the web map shows when the layer is
  clicked. It's generated from the layer's style with process-data's templates (classes,
  categories, or the value with a unit), or pasted, with a preview of the server's popup and the text
  checks process-data runs. It's sent with the publish and the server adds the GeoTIFF use case with it.
  Needs a server version that stores map popups; on an older one the plugin says so
  instead of publishing without it.
- **Sign in with an API token**: under **Sign in with**, choose *API token* and paste the
  token. It needs the server's `WRITE_PUBLISHING` right, and a workspace set on one of its roles
  (`geopublisher:workspace`). Layers published with a token belong to the token, not to a
  user. The Access tab isn't shown, because the server only lets users manage layer access. With
  **Remember me**, the token is kept in the QGIS password manager. **Add to map** and the check
  after publishing read the web map with the same token (it needs `READ_GEOSERVER`), even when
  a WMS token is saved, so the map shows the layers the token owns; **Change WMS token…** is only
  in the menu after a password sign-in. *API token* is the default way to sign in.
  Needs a server version with API tokens for GeoPublisher.
- Line numbers in the map popup's FTL. When the server refuses a template with an error on a given line,
  Map popup → Edit… opens with that line selected and the server's error in Checks.

### Changed

- **The plugin's folder is now `geopublisher`** (the name of the zip, of the folder in your QGIS
  profile's plugins and of the plugin's settings), ready for the QGIS plugin repository, where
  the folder is the plugin's permanent id. Upgrading from 1.5 or earlier installs GeoPublisher as
  a new plugin next to the old one: uninstall the old one once (the plugin says so at start).
  Remembered servers, usernames, sign-in methods and saved logins carry over: the first start
  copies the earlier settings, which point at the same password manager entries
  ([Upgrading from 1.5](docs/getting-started.md#upgrading-from-15)).
- **Neutral wording**: the plugin is GeoPublisher and talks to a GeoPublisher server. Menus,
  messages, checks and docs say *the server*, *the web map* and *your administrator*. The toolbar
  and layer menu entry is **Publish with GeoPublisher…**, the sign-in form says **Sign in**, and
  applied styles and password manager entries are named *GeoPublisher: style* and
  *GeoPublisher · user @ server* (entries saved before keep their old names).
- **Sign-in and permission messages say what to do in one sentence**, the same in the sign-in
  form, the Layers and Access tabs and when publishing: *This API token isn't valid. Check it, or
  ask your administrator for help.*, *Wrong username or password. Check them, or ask your
  administrator for help.*, *This API token can't publish layers. Ask your administrator for
  help.*, *No GeoPublisher server answered at this address. Use the address you open the web app
  with.* The technical reason (the call, its status, the server's answer, the missing right) goes
  to the problem report's *Recent problems*, not the message. Under the sign-in form, one line:
  *Need an API token? Ask your administrator.* or *Need an account? Ask your administrator.*
- A refused sign-in has **Report this problem…** under the message, so it can be reported while
  signed out, with the server address tried.
- Ready for the official QGIS plugin repository: the plugin manager shows a PNG icon, the
  homepage link goes to the plugin's README, and `metadata.txt` no longer has `supportsQt6`
  (QGIS 4 support is read from `qgisMaximumVersion=4.99`).
- The Publish tab's checks of a QGIS style with **SVG icons** are quicker: each icon is prepared
  once while its content is unchanged (an icon edited just before publishing is sent as edited,
  though QGIS itself may draw the old one for up to 30 s), selecting features on the map no longer checks the style
  again, and a server that didn't answer whether it stores icons is asked again after a minute
  instead of on every check (each with a wait cursor).
- The **Publish** tab's **Style** box is searchable: type part of a style's name, in any case,
  to list only the styles that contain it. Text that names no style is never published; the
  box goes back to the chosen style.
- **Use cases are grouped by goal**, with names that say what they do in the web app:
  *Map* (Clickable points when zoomed in, Select portfolio sites by clicking a shape), *Point
  hazard lookup*, *Points enrichment* and *PDF report*, each in its own card with what it's for,
  and each use case with what it does and needs. The window, chips, checks, Commit Publish and
  the Layer Status pane name use cases instead of showing keywords; the
  [reference page](docs/reference/use-cases.md) lists the keywords. The keywords sent to the server
  are unchanged.
  - The **PDF report** section is one choice (Not in the report, Global risk score, Global
    additional, Local); choosing one also ticks the point hazard lookup, which the report needs.
  - **GeoTIFF** is no longer a use case to tick: the **Map popup** decides it (a template sends
    it, *None* doesn't). Editing a layer's use cases in the Layers tab keeps it while the layer
    has a map popup.
  - `features`, `selection` and `portfolio` are no longer offered; layers that have them keep
    them, listed under *Other keywords* with any other keyword the picker doesn't offer.
- **Commit Publish?** is a card like the web app's: the layer name with its workspace and kind on top,
  sections for Data, Layer, Style and display, Map popup and SVG icons (each icon with a
  preview), use cases as chips, and the Checks' warnings repeated before you commit.
- Messages and docs no longer name GeoServer: they say the server or the web map
  (unpublish warning, marker and image checks, SVG icons, the Map popup's selection check).
- Raster preparation uses all CPU cores (conversion, reprojection and overviews): a 12000×8000
  raster in Stereo70 took 3.5 s instead of 8.5 s.
- A raster upload tells the server how deep to cache its tiles (zoom 0 up to the raster's resolution,
  at most 12) instead of the server's default 0–12 for every raster.
- Publishing shows the result as soon as the layer is Ready, with **Add to map**, while the map
  service check carries on. The first status checks come after 1, 2 and 4 seconds, so small
  layers finish sooner.
- Steps are named **Publishing** and **Layer ready**, and each shows how long it took; the result
  says *Published in …*. A step running for over 2 minutes says that large layers take longer.
- Support and issue reports go to contact@quarticle.ch (also in the plugin manager).
- **About** and the plugin manager's description mention signing in with an API token, and no
  longer describe what the server does behind the scenes.
- **From QGIS layer** in the Styles tab's New Style form names the style after the layer even
  when a name is already there, so the layer's style isn't created under another style's name.
- **From QGIS layer** asks *Replace the Style Body?* before replacing a body already there, as
  **Open File…** does.

### Fixed

- Clicking another layer in the **Layers** tab while a new default style, use cases or map popup
  was being saved no longer mixes the two up: the pane showed the other layer with *Use cases
  saved at …* under it, and the saved layer's use cases stayed as before until **Refresh**.
  Clicks and typing now wait until the server answers, as they already did for every other
  request.
- The **Layers** tab's automatic refresh (every 10 seconds) no longer asks the server again for
  the selected layer's styles and use cases when it couldn't read them: QGIS waited for each
  (up to a minute when the server didn't answer), every 10 seconds. Select the layer again, or
  click **Refresh**, to ask again. The automatic refresh also keeps what the Layer Status pane
  said (*Use cases saved at …*, an error) instead of clearing it, and redraws a long list faster.
- **QGIS no longer pauses on a large vector layer each time its style or selection changes** while
  the Publish tab shows it: the geometries (up to 100,000 features) are checked again only when the
  layer is chosen or the features to publish change (**Only selected features**), not for a
  style edit or a selection that isn't published.
- **Typing in the Publish tab with a raster map popup** makes the popup once per keystroke, not
  three times (each read the raster's statistics). When the server couldn't say whether it stores
  map popups, it's asked again at the next sign-in, not on every keystroke.
- **Add to map** in QGIS's message bar, after a publish ended with the panel closed, adds the
  layer under its own title: clicked once another publish had started, it used the new one's title.
- A *502*, *503* or *504* from a proxy in front of the server, once the whole upload went out, is no
  longer taken as the server's answer: the message says *The server may still publish it: check the
  Layers tab before publishing it again.*, the Layers tab gets the layer's title, and its style isn't
  offered to the next publish. The same goes for a connection that drops after the upload.
- **Replace Map Popup?** headings count lines in one template (*Lines 12–18 of the new template*);
  they mixed the old and the new template's line numbers.
- Typing in the sign-in form's **Server** box keeps the cursor there: it moved to the API
  token box after every character, so an address couldn't be typed. The cursor still moves on when
  you pick a remembered server from the list or change *Sign in with*.
- The sign-in form has no empty gap under **Sign in with** (QGIS 3): the hidden username and
  password rows, or the hidden API token row, no longer take space.
- The **Publish** tab and the **Map popup** window have no empty gaps between their rows (QGIS 3):
  rows that don't apply (SRS or EPSG, Target Table, GeoPackage Layer, Data, Features, Map popup,
  Unit, Decimals) and hints with nothing to say no longer take space.
- **Add to map** no longer adds another workspace's layer that has the same name (for example
  `OTHER:flood-depth` when yours, just published, isn't on the web map yet): it says the layer
  isn't in the map service yet. All workspaces share the web map, and it serves your layer as
  `<your workspace>:<name>`. The *On the web map* check after publishing and the Layers tab's
  titles follow the same rule.
- **Unpublish** no longer lists, or removes from the project, another workspace's layer that has
  the same name (for example `OTHER:flood-depth` when you unpublish your `flood-depth`). All
  workspaces share the web map, so only the layer's own name, bare or with your workspace
  prefix, counts as showing it.
- **Generate** in **Edit…** under **Map popup** (Layer Status) keeps what process-data's
  generator wrote in the server's template: its extra rows (Replace on the server deleted them), the band it
  reads (it became `GRAY_INDEX`) and more than 6 decimals (they became 6), so an unchanged
  template gives *No changes*. Spaces around the *Type* or unit, which Generate leaves out, are
  now a warning in Checks instead of a silent change.
- **Open File…** or **From QGIS layer** on the Styles tab no longer blanks the **Style name** you
  typed when the file or layer name has no letters a–z or digits (*Карта Зон.sld*, *地図*): the
  name stays as it was.
- A vector layer's **scale range** (Layer Properties → Rendering → *Scale dependent visibility*)
  is published with its style, as QGIS's own *Save as SLD* writes it: the web map draws the layer
  and its labels only between those scales. It used to draw the layer at every zoom.
- The **Map popup** preview shows what the web map shows: *Type* and the pixel value as a number.
  It showed the class label (or the value with its unit) as *Value*, but the web map leaves that
  out of a raster's popup since May 2026; the preview now says what the template holds that the web map
  doesn't show.
- The **Layers tab** no longer shows an older layer list after **Refresh**, a publish or an
  unpublish: a background refresh that was still running then put the older list back for up to
  10 seconds (an unpublished layer reappeared). A failed **Refresh** error now clears once the
  list is read again.
- After signing out, the old **Publish** tab no longer keeps following the project: its layer
  box reacted to each layer added and checked that layer against the server with the next account.
- A **password saved with version 1.5** or earlier signs you in again after the upgrade. Those
  versions didn't record how you signed in, and API token became the default, so the saved
  password wasn't tried and the form opened on *API token*.
- A raster map popup generated from a **server style with a transparent class** (opacity 0) gives
  every class its own label again. The transparent class was left out, so the classes after it
  were shown for the wrong values (from Layer Status → Map popup, or Publish with a server style).
- **Report this problem** with a long publish log no longer opens a cut-off email: mail apps
  truncate long email links. The full report is copied to the clipboard, and the email has the
  details, the log's last lines and a note to paste the rest.
- A style left by a failed publish is no longer reused after an **SVG icon file** it uses was
  edited (same file, same QGIS style): publishing again makes a new style with the edited icon.
- **Stop** just after an upload reached the server no longer says *Nothing was published*: the plugin
  asks the server whether it has the layer and says so, or that the server may still publish it. The
  style made for that publish is no longer reused by the next one, so two layers don't end up
  sharing one server style.
- **Stop** after the server has the layer is no longer shown as a failure (*Could not publish*, with
  **Report**): it says *Stopped waiting for …*, the server carries on, and the Layers tab gets the
  layer's title. A Stop before that isn't a failure either: no **Report**, and a warning instead
  of an error in QGIS's message bar. Stop also reaches the upload of the style's SVG icons.
- **Signing out or switching server** while a publish is still running (or checking the web map)
  no longer raises an error in the Publish tab when it ends: it carries on, and the layer's title is
  kept for the server it was published to.
- **Publish another** while the map check of the previous layer was still running no longer
  jumps back to that layer's result when the check ends, and no longer takes over (or breaks) a
  publish started meanwhile. A style it made is in the Style list once it ends.

- After signing out, the old **Publish** tab no longer keeps following the project: its layer
  box reacted to each layer added and checked that layer against the server with the next account.
- Signed in with an API token that the web map refuses (no `READ_GEOSERVER`), **Add to map**
  asks for a WMS token again, or uses the one already saved, instead of only saying to ask an
  admin. The check after publishing and the Layers tab's titles follow the same order (the API
  token, then the saved WMS token only when the map refuses it), and **Change WMS token…** is in
  the account menu with an API token as well. No password manager login is made for a token the
  map refused.
- The **Layers tab** reads layer titles from the web map in the background, once per sign-in and
  on **Refresh**, instead of freezing QGIS while the map service answers (up to a minute, twice
  with an API token the map refused).
- An API token signed in **without Remember me** is no longer saved in the QGIS password
  manager: the check after publishing and the Layers tab's titles send the token itself, and
  **Add to map** makes a login for this QGIS session only, removed at sign-out, when QGIS
  quits, and at the next start if QGIS crashed (also under Flatpak, where every run has the same
  process id). Updating the plugin keeps it, so the project's published layers keep drawing, and one
  removed meanwhile is made again. Only the remembered token keeps a login: signing in again
  without Remember me, or with another token, removes the one kept for the earlier token.
  **Sign out and forget** (account menu) removes the saved password or token and the map logins
  kept for API tokens, except those of another QGIS window that's still open.

- An **SVG icon saved in another encoding** than UTF-8 (`encoding="ISO-8859-1"`, with an accented
  letter) is read in its encoding and uploaded as UTF-8; it was refused as unreadable, which
  blocked Publish and Create Style.
- **Commit Publish?** opens for an SVG icon without a size or view box (or one QGIS can't draw):
  the dialog failed with a Python error, so Publish did nothing. Such an icon shows *?* as its
  preview.
- **Save Style** saves a style that names SVG files on the server (`symbols/pin.svg`,
  `file:/var/geoserver/…`) again, with a warning that they're left as they are. Since SVG icons
  are uploaded with styles, such a file was refused as unreadable and the style couldn't be saved.
- An SVG icon whose SLD gives only some of its colours (`?fill=…` without an outline, in a
  hand-written SLD) keeps the SVG's own outline colour, width and opacity when it's uploaded; they
  used to become black, 1 wide and opaque. An SLD that gives only a width or an opacity
  (`?outline-width=3`) gets it too, an opacity given without a colour applies to the black QGIS
  draws instead of being dropped, and SVGs saved as UTF-16 or UTF-32 keep their defaults. The
  Checks and *Commit Publish?* name every parameter an icon is drawn with, so two icons made from
  the same file read differently.
- **Edit…** under **Map popup** (Layer Status) on a template made by process-data's generator
  showed `${TITLE?json_string}` as the popup's title; it reads the template's title.
- **Generate** in that window starts from what the server's template was made with (*Shows*, *Type*,
  unit, decimals, every No Data value, and the range row while the class count matches the style)
  when it was generated, so it gives the same template; it started from an empty *Type* and 3
  decimals.
- The Map popup preview's **Example** list had two *No Data* entries when a style class is
  labelled *No Data*, and changing a setting switched the preview to the first (the class, which
  shows a number). That class is listed with *(class)* after its label, Checks warn that it's a real
  class, and the chosen example stays chosen.
- A vector layer whose table would be over 63 characters (`workspace_name`, or the **Target
  Table**) can't be published: Publish says so and asks for a shorter Name or Target Table.
  The server accepted it and its import failed after minutes with *import job failed*. The name
  suggested for a vector is short enough for its table.
- A vector layer's **labels** are published with its QGIS style, including a label scale range
  (*Visible only between scales*), the buffer, the placement and rule-based labels. Only the
  symbols were exported before, so the web map had no labels.
- **Add to map** in a QGIS project in EPSG:4326 asks the web map for EPSG:4326 images, so layers
  that reach the poles (world countries, global rasters) show instead of staying blank. Other
  projects still use EPSG:3857, which the server caches.
- A server address pasted with `/graph/ui/…` (or a query) is cut back to the server, instead of
  failing with *This account has no publishing workspace*. An answer that isn't a GeoPublisher server's now
  says so.
- When signing in with the saved password or token fails, the sign-in form shows the server's
  reason instead of an empty form.
- **Add to map** no longer fails with *Cannot calculate extent* for a layer published after
  another one was added in the same QGIS session. QGIS reused the map service's capabilities
  from its cache, which didn't list the new layer yet.
- A raster class set transparent in QGIS's Symbology tab (its opacity) is transparent on
  The web map too; every class used to be exported fully opaque.
- The **Name** suggested for a vector layer in a workspace of 62 characters or more is a valid
  name: it was empty or longer than 63 characters. Such a workspace leaves no room for the
  default table, so the layer needs a shorter **Target Table**.
- When the server fails to answer (an error such as 500), the plugin says so instead of taking an
  earlier answer to the same request from QGIS's network cache: for example, a server that
  stored icons once was still said to store them while it was failing.

## [1.5.3] - 2026-11-12

### Fixed

- Publishing a raster with its QGIS style no longer fails at *Upload style* with *invalid SLD XML*
  when a class label has `<`, `>` or `&`, such as QGIS's own *Discrete* labels (`<= 10 days`,
  `> 250 days`), or when the layer name does. The plugin also checks the SLD it builds before
  sending it.

### Added

- Line numbers in the **Styles** tab's SLD editor. When the server refuses a style with an error on a
  given line, the editor selects that line.

## [1.5.2] - 2026-11-12

### Fixed

- Raster styles made from QGIS draw on GeoServer as they do in QGIS:
  - a *Discrete* colour ramp is published as classes (`ColorMap type="intervals"`), not as a
    smooth ramp, with a value equal to a class bound in the same class as in QGIS;
  - an *Exact* ramp is published as one colour per value (`type="values"`);
  - the open last class QGIS adds (up to infinity) no longer writes `quantity="inf"`, which
    GeoServer can't read;
  - values keep all their digits (`1234567` was written as `1.23457e+06`).

## [1.5.1] - 2026-11-03

### Fixed

- **Use cases** match the web app:
  - no use case is preselected; rasters used to get *GeoTIFF* and point layers *point*. In
    the web app, *GeoTIFF* means the layer shows its GetFeatureInfo through an FTL template, so
    rasters published from QGIS were marked as FTL layers;
  - the descriptions are the web app's;
  - vector layers' use cases are read from the server (it reports them now), instead of the ones
    the plugin remembered, so use cases set in the web app show and aren't overwritten;
  - keywords that aren't use cases are kept when use cases are edited; they used to be dropped.
- A style made from the QGIS style gets a name no workspace uses. The server's style names are
  unique across workspaces, so a name taken elsewhere made the publish fail at *Upload style*.
- When a publish fails after its style was created, publishing the same QGIS style again
  reuses that style instead of adding `name-2`, `name-3`… (the server can't delete styles).
- The **Target Table** shown in the form and in *Commit Publish?* is the name the server uses
  (`myworkspace_natura_2000`, not `myworkspace_natura-2000`).
- **Save Style** no longer refuses a style the server accepts: element names are matched in any
  case, and a missing marker or an image on this computer is a warning after saving, not an
  error. **Create Style** and publishing from QGIS still refuse them.
- Waiting for an import: a status request that fails is retried, as in the web app,
  instead of failing the publish. After 30 minutes (or 5 minutes without an answer) the
  plugin stops waiting and says the server is still importing, instead of reporting a failure.
- The **Styles** and **Publish** tabs read the style list again when opened, and the
  **Access** tab the layer list, so changes made in the web app show.

## [1.5.0] - 2026-11-03

### Added

- More checks for rasters in the Publish tab:
  - a raster without a NoData value whose lowest value is a usual NoData marker (-9999, -32768…);
  - a raster that may have no data at all; preparing one now stops before the upload;
  - whole-number and Float64 values stored as Float32, and Float64 values that would become infinite;
  - an embedded colour table, which is lost in Float32;
  - why the raster is reprojected to EPSG:3857, and parts beyond 85° latitude that are cut off;
  - the size after reprojection and conversion to Float32, not the file's own size.
- The checks that only apply to an upload are hidden when the server publishes the file from its
  Azure storage, where it keeps the file's data type and CRS.

### Fixed

- Choosing a raster in the Publish tab no longer fails with a GDAL error when GDAL exceptions
  are turned on (QGIS or another plugin can turn them on for the whole of QGIS). A file GDAL
  can't open is read through QGIS instead.
- A GeoTIFF is uploaded as is only when the server will accept it: its EPSG code must be 3857 (a
  CRS that only looks like EPSG:3857 is converted), and it must have pixels with data.

## [1.4.0] - 2026-11-02

### Added

- **SLD checks** in the Styles tab: before **Create Style** and **Save Style** the plugin checks
  the XML, the parts the server requires, and that GeoServer has every point marker, and sends
  nothing while a problem is listed. **Replace markers** swaps the ones GeoServer doesn't have
  for the closest one it has.
- The SLD checks also run on the QGIS style before **Publish** and before changing a layer's
  style from a QGIS layer.
- Styles with **SVG or image symbols** pointing at files on your computer are refused with an
  explanation, instead of being published as a style GeoServer can't draw.
- **Only selected features**: publish just the features selected on the map. The option shows
  in the vector form when the layer has a selection (unticked by default, as in QGIS), with
  the count; Checks and the *Commit Publish?* summary follow the selection. A layer in the server's
  Azure storage is uploaded as a copy when only part of it is published.
- Install docs: where to download the plugin (GitHub Releases), how to upgrade and uninstall,
  and what to do when the button doesn't appear.

### Changed

- The plugin is now called **GeoPublisher**, like the panel and the web app's GeoPublisher: in the
  plugin manager, the **Plugins** menu, messages, About and issue reports. Installs and
  settings carry over (the package folder keeps its earlier name until 1.6).
- The **Publish tab follows the QGIS Layers panel**: clicking a layer selects it in the tab and
  switches to the raster or vector form. Layers that can't be published are ignored; while a
  publish is showing, the clicked layer is taken when you go back to the form.

### Fixed

- Styles made from a QGIS layer (Publish with the layer's QGIS style, **From QGIS layer**,
  **From a QGIS layer…**) no longer use markers GeoServer can't draw, such as `star_diamond`,
  which broke the layer and its legend in GeoServer. They're replaced with the closest marker
  GeoServer has, and the plugin says which.
- Vector styles exported from QGIS declare the `xlink` namespace. Without it, GeoServer rejected
  any style with an SVG or image symbol ("The prefix "xlink" … is not bound").

## [1.3.0] - 2026-10-29

### Changed

- **One GeoPublisher panel**, docked at the bottom of QGIS, replaces the Publish and My layers
  windows. As in the web app's GeoPublisher it has a header with the account menu and a sidebar with
  **Layers** (count), **Publish**, **Access** and **Styles** (count). **Publish with GeoPublisher…**
  opens it on the Publish tab with the layer.
- **Sign-in** happens inside the panel instead of a separate window.
- **Publish tab** follows the web app's two forms. Raster: Name, Title (optional), **SRS**, Style,
  Use cases. Vector: Name, Title, Style, **Source/Target EPSG**, **Target Table** and
  **GeoPackage Layer** (for GeoPackages in the server's cloud storage), Use cases. Core fields on
  the left, options on the right. The Raster/Vector switch narrows the layer list.
- Vectors are uploaded in the **Target EPSG** (EPSG:3857 by default) instead of always
  EPSG:3857. Uploaded rasters stay EPSG:3857, the only CRS the server's validator accepts; rasters
  in the server's cloud storage can be converted to another SRS.
- **Publish** checks the fields and shows the web app's **Commit Publish?** summary before sending
  anything. **View Status** opens the new layer in the Layers tab.
- **Layers tab**: the Layer Status pane has Details and Unpublish, as in the web app. The 10-second
  refresh runs only while the tab is on screen.
- **Access** is its own tab: the layers with a search on the left, the role editor on the
  right, *Without Access* and *With Access* side by side. As in the web app, it's only shown with
  `WRITE_PUBLISHING` or `MANAGE_ROLES_SUBSET_LAYER_ACCESS`, read from the sign-in token.

### Added

- **Styles tab**: the workspace's Style Library with a count and search; open a style to edit
  and save its SLD; **+ New** creates a style from a pasted SLD or from a QGIS layer's style.
- The vector **Checks** say which CRS the data is reprojected to.

### Removed

- The separate Publish, My layers and Sign in windows.

## [1.2.0] - 2026-10-28

### Added

- **My layers** follows the Layers tab of the web app: Ready / Pending / Failed / Unknown
  status with the server's reason for failures, search by name or title, Status and Availability
  filter chips, sorting by status, and titles read from the map service.
- **Layer Status pane** in My layers with Details, Access and Unpublish tabs.
- Change a published layer's **default style**, picking a workspace style or uploading a
  QGIS layer's style.
- Change a published layer's **use cases**.
- **Access** tab: choose which of the roles you manage can see a layer (needs
  `MANAGE_ROLES_SUBSET_LAYER_ACCESS`).
- My layers **refreshes every 10 seconds** while open, in the background.
- Publishing waits until GeoServer reports the layer **Ready**, then until the map service
  lists it; **Add to map** is offered once the layer is Ready.
- **Vector files in the server's cloud storage** (`.gpkg`, `.zip`, `.geojson`) can be published
  without uploading them.
- Documentation in `docs/`.

### Changed

- The Publish window's **Keywords** dropdown is now **Use cases**, with chips and a picker, as
  in the web app's form.
- **Title** rules follow the web app's form: required for vectors (with a message), optional for
  rasters (the name is used).

### Removed

- The *Published* date column in My layers.

## [1.1.0] - 2026-10-23

### Added

- Rasters from S3, Azure, Google Cloud Storage, https and PostGIS; rasters in the server's cloud
  storage can be published in place.
- Add to map reads the layer's name from the server's WMS capabilities.
- About box, *Report an issue*, and *Report this problem* when publishing fails.

### Changed

- New look: account area separated from the form, collapsed Options, one-line Checks,
  progress bar, Add to map from the message bar.

## [1.0.0] - 2026-10-23

### Changed

- Rewritten to publish through the web app's GeoPublisher (sign in with your account) instead
  of writing to PostGIS and GeoServer directly.
- One Publish window, a My layers list, and Add to map.
- Supports QGIS 3.40+ and QGIS 4 (Qt6).

## [0.2.0]

- Direct PostGIS and GeoServer publishing (dock with six tabs).

## [0.1.0]

- First release: vector publishing to PostGIS and GeoServer.

