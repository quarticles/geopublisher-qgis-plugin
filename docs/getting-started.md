# Getting started

This tutorial takes you from installing the plugin to seeing your first layer on the server. It
takes about ten minutes.

## Before you start

You need:

- **QGIS 3.44 or later**, including QGIS 4.
- **An API token that can publish** (the usual way): it needs the `WRITE_PUBLISHING`
  right, `READ_GEOSERVER` to add layers to the map, and a workspace on one of its roles. One
  token is all you need: it signs you in and reads the web map. Or an **account** with a
  username and password and a publishing workspace (accounts that only sign in with Microsoft
  aren't supported yet). If you're not sure, try signing in: the plugin tells you when the
  workspace or a right is missing.
- **A vector layer in QGIS** to publish, for example a GeoPackage of polygons.

## 1. Install the plugin

From the QGIS plugin repository:

1. In QGIS, open **Plugins → Manage and Install Plugins…**.
2. While the plugin is experimental: under **Settings**, tick **Show also experimental plugins**.
3. Under **All**, search for **GeoPublisher**, select it and click **Install Plugin**.

Or from a zip:

1. Download the plugin zip, `geopublisher-<version>.zip`, from the
   [repository's Releases page](https://github.com/quarticles/geopublisher-qgis-plugin/releases)
   (the latest release is at the top). Don't unzip it.
2. In QGIS, open **Plugins → Manage and Install Plugins… → Install from ZIP**.
3. Choose the zip and click **Install Plugin**.

A **Publish with GeoPublisher…** button with the GeoPublisher mark appears on the toolbar, and a
**GeoPublisher** entry appears in the **Plugins** menu.

QGIS 3 and QGIS 4 keep separate plugins and settings: if you use both, install the zip in each.

### Upgrade

Installed from the plugin repository: QGIS tells you when a new version is out; click
**Upgrade Plugin** in **Plugins → Manage and Install Plugins…**, then restart QGIS.

Installed from a zip:

1. Download the new zip from the [Releases page](https://github.com/quarticles/geopublisher-qgis-plugin/releases).
2. **Plugins → Manage and Install Plugins… → Install from ZIP**, choose it and click
   **Install Plugin**. It replaces the installed version; your servers and remembered
   token or password are kept.
3. **Restart QGIS.** A new version can add or remove files, which QGIS only picks up on a
   restart.

#### Upgrading from 1.5

From version 1.6 the plugin installs in a new folder, `geopublisher`, so QGIS treats it as a new
plugin and keeps the old one next to it. Do this once:

1. Install the 1.6 zip as above and restart QGIS. At start, a message at the top of the map
   says an older copy of GeoPublisher is still installed.
2. **Plugins → Manage and Install Plugins… → Installed**: there are two **GeoPublisher**
   entries. Select the one with version 1.5 (or earlier) and click **Uninstall Plugin**.
3. Restart QGIS.

Your servers, usernames, sign-in method and remembered password or API token carry over: the
first start of 1.6 copies the old plugin's settings, and the saved logins stay in the QGIS
password manager. Nothing is removed from the old settings. Later upgrades replace the installed
version as usual.

The installed version is under **Plugins → Manage and Install Plugins… → Installed →
GeoPublisher**, and in the account menu → **About GeoPublisher…**.

### Uninstall

**Plugins → Manage and Install Plugins… → Installed → GeoPublisher → Uninstall Plugin.**
Saved servers and passwords stay in QGIS's settings and password manager; remove them there
if you need to.

### The button doesn't appear

- Check **Plugins → Manage and Install Plugins… → Installed**: **GeoPublisher** must be
  ticked.
- QGIS says the zip isn't a valid plugin, or shows a Python error when loading it: you probably
  installed a zip of the whole repository (GitHub's *Source code* download). Install the
  `geopublisher-<version>.zip` attached to the release.
- The plugin needs QGIS 3.44 or later.

## 2. Open GeoPublisher and sign in

1. Select your layer in the **Layers** panel and click **Publish with GeoPublisher…** on the toolbar
   (or right-click the layer → **Publish with GeoPublisher…**).
2. The **GeoPublisher** panel opens at the bottom of the QGIS window. While you're signed out
   it shows **Sign in**:
   - **Server**: the address you open the web app with, for example `https://geopublisher.example.com`.
   - **Sign in with**: *API token* (the default), or *Username and password*.
   - **API token**: paste your API token. Or **Username** and **Password**: your
     account.
   - **Remember me** keeps the password or token in the QGIS password manager so you're
     signed in automatically next time.
3. Click **Sign in**.

The panel now shows your username at the top right (its menu shows your publishing workspace)
and four tabs on the left, as in the web app's GeoPublisher: **Layers**, **Publish**, **Access** and
**Styles**. It opens on **Publish**, with your layer.

## 3. Check the form

The heading says **Publish a Vector**, and the form is already filled in from your layer:

- **Name**: the layer's name on the server, made from the QGIS layer name (lowercase letters,
  digits and `-`). The line under it says **Available**, or explains what's wrong.
- **Title**: the human-readable name, from the layer's title or name.
- **EPSG Source / Target**: your layer's CRS, and the one the server keeps it in (`3857`).
- **Style**: *This layer's QGIS style* is converted to SLD and uploaded with the layer.
- **Use cases** (right): where the layer shows up on the server beyond the map, such as the point
  hazard lookup or the PDF report; optional ([details](reference/use-cases.md)).
- **Checks**: what the plugin found about your data. A green line such as
  *Ready · 1,234 features* means you can publish; red lines must be fixed first. **Details**
  shows what will be adjusted for you, for example reprojection to EPSG:3857.

## 4. Publish

Click **Publish**. **Commit Publish?** sums up what will be published; click
**Commit Publish**. The tab shows the steps as they run:

1. **Prepare data**: the layer is exported as a GeoPackage in the target CRS.
2. **Upload style**: your QGIS style is converted to SLD and saved on the server.
3. **Upload data**: the file is sent to the server.
4. **Publishing**: the server imports it.
5. **Layer ready**: the server serves the layer.
6. **On the web map**: the map service lists it (only checked when a WMS token is saved;
   see [Add a layer to the map](how-to/add-a-layer-to-the-map.md)).

Each step shows how long it took. You can switch tabs or close the panel while this runs; QGIS
tells you when it's done. **Stop** ends it, and **Log** shows what the plugin and the server did.

When you see **Published *your-layer*** with a green *Published in …*, open the web app in your
browser: the layer is in GeoPublisher, under your workspace.

## 5. See it in the Layers tab

Click **View Status**. The **Layers** tab lists your layer with the status **Ready**, selected,
with its details, styles and use cases in the **Layer Status** pane on the right.

## Next steps

- [Publish a raster](how-to/publish-a-raster.md)
- [Change a layer's style or use cases](how-to/manage-published-layers.md)
- [Edit or create styles](how-to/manage-styles.md)
- [Add the layer back to the QGIS map](how-to/add-a-layer-to-the-map.md)
