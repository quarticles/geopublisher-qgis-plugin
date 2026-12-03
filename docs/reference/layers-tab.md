# Layers tab

The first tab of the [GeoPublisher panel](geopublisher-panel.md). Lists every layer you own on
the server, whether you published it from the plugin or from the web app, like the Layers tab
of the web app's GeoPublisher. The sidebar shows how many there are.

## Header

- **Published Layers**, with *Layers published to this workspace.* or, when searching or
  filtering, *Showing X of Y layers · filter*.
- **Search layers by name or title**: matches anywhere in the name or title, ignoring case.
- **Refresh**, and under it *Updated HH:MM:SS*, *Syncing…* while refreshing, or
  *Couldn't refresh at …* (hover for the reason).

The list **refreshes automatically every 10 seconds** while the tab is on screen, in a hidden
background task. Clicking **Refresh** refreshes now and restarts the countdown. Refreshing
stops when you switch tabs or close the panel.

The list on screen is always the newest one read: a background refresh that was still running
when you clicked **Refresh**, published or unpublished a layer, is dropped when it ends (it read
the list before them), even when the list couldn't be read after them. A failed **Refresh**
shows its error under the list until the list is read again, by the next automatic refresh or by
**Refresh**. So does *Unpublished name, but the layer list couldn't be read: …*: the layer is
gone from the server, and the list catches up on the next read.

## Filter chips

One chip can be active at a time; clicking it again clears it. Each chip shows its count.

| Group | Chips |
|---|---|
| **STATUS** | Ready, Pending, Failed, Unknown (only when there are Unknown layers) |
| **AVAILABILITY** | Available, Unavailable |

**✕ Clear Filter** appears while a chip is active.

## List

| Column | Content |
|---|---|
| **Title** | The layer's title, with a dot for availability (green: available, served; red: unavailable, not served) |
| **Name** | `workspace · name` |
| **Type** | Vector or Raster |
| **Status ↑/↓** | Ready (green), Pending (amber), Failed (red), Unknown (grey). Click the header to sort Ready first or Failed first. A Failed status's tooltip gives the server's reason |

Titles: the server's layer list has no titles, so they come from the map service (signed in with
an API token, or with a WMS token saved) or from the layers you published with the plugin;
otherwise the name is shown. They're read in the background the first time the tab is shown after
signing in, and again on **Refresh**: the list shows names until they arrive, and QGIS doesn't
wait for the map service. The login is the one Add to map uses: the API token, then the saved WMS
token when the map refuses it.

Empty states: *No published layers in this workspace yet.*, or *No … layers match "…".* with a
**Clear Search / Clear Filter / Clear Search & Filter** button.

**Add to map** (also: double-click a row) is under the list; it's disabled for Failed layers.

## Status values

| Status | Meaning |
|---|---|
| **Ready** | The layer is on the web map |
| **Pending** | The server is still setting it up |
| **Failed** | The server couldn't set it up; the server's reason is shown |
| **Unknown** | The server returned no status for the layer |

A `Failed=True` condition from the server wins over the ready flag, as in the web app.

## Layer Status pane

On the right, with a **Details** and an **Unpublish** tab, as in the web app (who can see the layer
is in the [Access tab](access-tab.md)). Shown for the selected layer; *Select a layer to see its status and configuration.*
otherwise.

While a new default style, use cases or map popup is being saved, the wait cursor shows and QGIS
holds your clicks and typing until the server answers (as for every other request to the
server): the change is saved for the layer you started it on, and its result shows there.

### Details tab

| Section | Content |
|---|---|
| **NAME** | Full name `workspace:name` (selectable) |
| **STATUS** | Status with its reason (Failed) or *The server is still setting up this layer.* (Pending) |
| **STYLES** | The layer's styles; the default one marked *(default)*. **Edit** opens the style picker. To change a style's SLD itself, use the [Styles tab](styles-tab.md) |
| **USE CASES (n)** | The layer's [use cases](use-cases.md), by name (*Map popup* for the GeoTIFF keyword). **Edit** opens the use-case picker. For vector layers, see the note in [Manage your published layers](../how-to/manage-published-layers.md#change-a-layers-use-cases) |
| **MAP POPUP** | Rasters, on a server that stores map popups: *Template · n lines* or *None: the web map's default popup*. **Edit…** opens the Map Popup window on the server's template; **Review Changes…** shows *Replace Map Popup?* with the changes, then **Replace on the server** ([how to](../how-to/manage-published-layers.md#change-a-rasters-map-popup)) |

The styles, use cases and map popup are read from the server when you select the layer, and
kept until you click **Refresh**; the automatic refresh every 10 seconds doesn't read them again.
When the server couldn't send them, the pane says *Couldn't load the styles: …* or *Couldn't load
the use cases: …*, and that stays until you select the layer again or click **Refresh**, which ask
again. What the pane last said (*Use cases saved at …*, an error) stays through the automatic
refresh.

**Styles picker**: search by name; the current style first, then *Not selected*;
**Apply Style**; **From a QGIS layer…** lists the project's layers of the same type.

**Use-case picker**: a card per goal (*Map*, *Point hazard lookup*, *Points enrichment*,
*PDF report*), with what the goal is for and, under each [use case](use-cases.md), what it does;
the PDF report is one choice. *Other keywords*, after the cards, lists the layer's keywords the
picker doesn't offer, as they are, ticked. Problems show at the bottom; an error disables
**Apply Use Cases**. While the layer has a map popup, *Map popup* is locked under *Other
keywords* (ticked, with the reason).

### Unpublish tab

*Unpublishing removes the layer from the server for good. This cannot be undone.* and
**Unpublish Layer**, which asks for confirmation.
