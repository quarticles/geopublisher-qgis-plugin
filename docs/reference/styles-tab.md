# Styles tab

The fourth tab of the [GeoPublisher panel](geopublisher-panel.md): your workspace's styles, as
in the Styles tab of the web app's GeoPublisher. The sidebar shows how many there are.

## Style Library (left)

- **Style Library N** and **+ New**.
- *Styles available in this workspace.* or, when searching, *Showing X of Y styles*.
- **Search styles by name**.
- The styles, sorted by name. Click one to open it on the right.

With no match: *No styles match "…".* and **Clear Search**. With no styles: *No styles in this
workspace yet.*

## Edit a style (right)

The style's name, *workspace · format* (SLD, or MBStyle/CSS for styles made elsewhere; the
format is read from the body), and its body in an editor.

**Save Style** first [checks the SLD](#sld-checks), then replaces the body on the server
(`PUT /styles/{name}`): *Saved name at time*, or *Save failed: …* with the server's reason. Every
layer using the style shows the change.

**Apply to QGIS Layer** applies the style to a layer of the QGIS project, as *GeoPublisher: <style
name>*: see [below](#apply-to-qgis-layer).

*Select a style to edit its SLD body.* when no style is open.

## New Style (right, after **+ New**)

*Create an SLD style. Paste an SLD (XML) document, or open an SLD file.*

| Field | |
|---|---|
| **Style name** | For example `my_raster_style`. Must not be taken in your workspace |
| **Style body** | Paste the SLD |
| **Open File…** | Fills **Style body** with an `.sld` or `.xml` file from your computer, as written, and **Style name** with the file's name, replacing a name already there (*Flood Hazard 100y.sld* → `flood-hazard-100y`), so the new body isn't created under the name of the one before. A file name with no letters a–z or digits (*Карта Зон.sld*) leaves the name as it was. Opens in the folder you used last. A body you already typed is replaced only after *Replace the Style Body?*. The file is read in the encoding its byte order mark or XML declaration names (UTF-8, UTF-16 or UTF-32 also without a byte order mark; UTF-8 when it names none), and sent as UTF-8. SVG icons named by a path relative to the file (`icons/plane.svg`, also with colour parameters such as `?fill=%23ff0000`) are looked for beside it and [uploaded with the style](#svg-and-image-symbols); one that isn't there stops **Create Style**, with its path. A bare name (`plane.svg`) is uploaded when that file is beside the SLD, and otherwise left as it is: an icon already on the server. Icons are looked for beside the file until you click **+ New**, use **From QGIS layer**, open another file or empty the body; editing the body keeps them. Refused, with the reason under the body: a file that isn't text in its encoding, an unknown encoding, or a file over 10 MB |
| **From QGIS layer** | Fills **Style body** with a project layer's QGIS style, as SLD, and **Style name** with the layer's name, replacing a name already there. A layer name with no letters a–z or digits leaves the name as it was. A body you already typed is replaced only after *Replace the Style Body?*, as with **Open File…**. The layer's scale range (*Scale dependent visibility*) is part of the style, so any layer that uses it is only drawn between those scales. QGIS markers the web map can't draw are swapped for the closest one it can, and listed: *…so they were replaced: star_diamond → star.* |

Under the body, a line checks the SLD as you type: *✓ Valid SLD · points style · 4 rules ·
labels · 1 server icon · fields: cat, name*, or the first thing wrong with it.

**Create Style** (enabled with a name and a body) [checks the SLD](#sld-checks), creates it and
opens it in the editor; it's then in the Publish tab's Style list too. **Apply to QGIS Layer**
applies the pasted SLD to a layer of the project, as *Pasted SLD* ([below](#apply-to-qgis-layer)).
**Cancel** goes back.

## Apply to QGIS Layer

Next to **Save Style** and **Create Style**. Its menu lists the project's layers: first the ones
that can take the SLD (*pois · point*, *districts · polygon · points drawn at each centroid*,
*dem · raster · 1 band*), then
the others greyed, with the reason:

| Greyed reason | Why |
|---|---|
| *point layer · this style draws lines* (and the other mismatches) | The layer's geometry can't show what the style draws: see [which layers can take a style](../how-to/apply-an-sld-to-a-layer.md#good-to-know) |
| *raster layer · this is a vector style* / *vector layer · this is a raster style* | The wrong kind of layer |
| *the style uses band 3; the raster has 1* | The raster doesn't have a band the style reads |
| *map service · can't be styled* | WMS, XYZ, ArcGIS and other services: pictures, not data |
| *can't be styled* / *no geometry* | Map services, tables without geometry |

Choosing a layer opens **Apply Style?**: the style → the layer and its geometry, then
**Carries over** (for vectors: rules and their names, scale ranges, labels, fields, with any the
layer doesn't have; for rasters: the colours, the classes, transparent entries, opacity) and, when
there is any, **QGIS can't read all of it (N)**:

| Warning | Means |
|---|---|
| *The layer has no field landuse…* | Rules and labels using it match no feature |
| *The SLD has 2 styles; QGIS uses the first, …* | Only the first UserStyle is read |
| *A point layer can't show the style's areas…* | Those rules draw nothing on this layer |
| *Markers QGIS doesn't have, drawn as circles: shape://slash.* | Also hatch names such as `horline` |
| *Symbol properties from a function, which QGIS can't read (Recode)…* | QGIS's defaults are used |
| *The label is a function (Concatenate)…* / *The label mixes text and fields…* | No labels / only the field |
| *Server icons (…) aren't on this computer: drawn as "?".* | The icons stay on the server |
| *Icons not found beside the SLD file (…): drawn as "?".* | An SLD from **Open File…** names icons that aren't in its folder. The ones that are there are drawn, from where they are |
| *QGIS doesn't get: ContrastEnhancement (Normalize / Histogram)…* | Raster parts with no QGIS equivalent here: also ShadedRelief, ImageOutline, functions, SE 1.1 Categorize/Interpolate, scale ranges, more than one raster symbolizer, channel names without a band number, an incomplete red/green/blue set |

**Apply Style** adds the SLD to the layer's style list (Layer Properties → Style) as
*Pasted SLD* or *GeoPublisher: <style name>*, and makes it current; the layer's style stays in the list.
The line under the editor says *Applied to pois at 14:02 as "Pasted SLD".*, adds
*The SLD has labels, but QGIS didn't make any from them.* or *The SLD has 5 rules; QGIS made 4.*
when that happened, and has **Undo**. If QGIS can't read the SLD at all: *QGIS couldn't read the
style: …. The layer's style wasn't changed.*

A server style applied as it is in the Style Library (no unsaved edits) is remembered on the layer,
with the project, with its workspace and what its body was: the
[Publish tab](publish-tab.md#common-to-both) then chooses it as the **Style** while the layer and
the server's style are both unchanged, so publishing the layer uses it and doesn't make a new style
from the QGIS one.

## SLD checks

The server only checks an SLD's structure, so a style it accepts can still fail on the web map: the
layer and its legend aren't drawn. Before **Create Style** and **Save Style** the plugin checks
what both need, and lists any problem under the editor.

- **Create Style** sends nothing while a problem is listed.
- **Save Style** (a style already on the server) is only stopped by what the server would refuse: the XML
  and the parts it requires. Images on this computer and missing markers are shown as a warning
  after saving, so a style made in the web app can always be saved again.

As on the server, element names are matched in any case and with any prefix, and `version` can be in
any namespace.

| Message | Fix |
|---|---|
| *Only SLD (XML) styles are supported — paste an SLD document.* | As on the server, only SLD |
| *The SLD isn't valid XML (line L, column C): …* | Fix the XML at that place |
| *The SLD uses xlink: without declaring it…* | Add `xmlns:xlink="http://www.w3.org/1999/xlink"` to the `StyledLayerDescriptor` |
| *The style uses images on this computer (plane.svg) that the web map can't read…* | See [SVG and image symbols](#svg-and-image-symbols) |
| *The SLD needs a StyledLayerDescriptor element.* / *…needs a version attribute…* | The root element |
| *The SLD needs a NamedLayer or UserLayer.* / *…a UserStyle.* / *…a FeatureTypeStyle.* / *…at least one Rule.* | The parts the server requires |
| *The web map has no "star_diamond" marker; the closest it has is "star".* | Click **Replace markers**, check the style, then create or save it again |

The web map draws these point markers (`WellKnownName`): `circle`, `square`, `triangle`, `star`,
`cross`, `x`, `arrow`, `arrowhead`, `filled_arrowhead`, `cross2`, `diamond`,
`equilateral_triangle`, `hexagon`, `pentagon`, `line`, `rectangle`, and the `shape://`,
`extshape://` and `ttf://` ones. The other QGIS shapes (`star_diamond`, `heart`, `octagon`,
`rounded_square`, half and quarter shapes, arcs…) are replaced:

| QGIS marker | Replaced with |
|---|---|
| `star_diamond` | `star` |
| `heart`, `decagon`, `semi_circle`, `third_circle`, `quarter_circle`, `half_arc`, `third_arc`, `quarter_arc` | `circle` |
| `rounded_square`, `square_with_corners`, `trapezoid`, `parallelogram_left`/`_right`, `half_square`, `quarter_square` | `square` |
| `diagonal_half_square`, `left_half_triangle`, `right_half_triangle` | `triangle` |
| `octagon` | `hexagon` |
| `shield` | `pentagon` |
| `cross_fill` | `cross` |
| `asterisk_fill` | `cross2` |

## SVG and image symbols

A QGIS style with SVG markers or SVG fills refers to files on your computer (for example
`/Applications/QGIS.app/…/svg/gpsicons/plane.svg`), which the web map can't read. With a server that
stores icons, the plugin uploads them with the style, as your workspace's icons:

- **Colours:** each SVG is uploaded with the symbol's colours already in it (QGIS draws it the same
  way), so a categorized style with three colours uploads three files. The same file in the same
  colours is uploaded once and reused by every style. An SLD that gives only some of the SVG's
  parameters (`plane.svg?fill=%23ff0000`, in a hand-written SLD) keeps the SVG's own defaults for
  the others (outline colour and width, opacity), as the web map draws them; an opacity given
  without a colour applies to black, as QGIS draws a parameter without a default.
- **In the Checks:** each icon is listed with the parameters it's drawn with, *plane.svg (fill
  #ff0000, outline #000000, outline width 1)* (an opacity of 1 isn't listed). Two different icons
  that would still read the same get their stored name after them.
- **Names:** the server stores each icon as `<name>_<colour>-<code>.svg` (for example
  `plane_ff0000-40c3d2b2.svg`), and the style is sent pointing at those names. QGIS's plain SVG
  fallback is left out; its square marker fallback stays.
- **SVGs embedded in the project** (*Embed file* in QGIS) are uploaded too.
- **Encoding:** an SVG saved in another encoding than UTF-8 (`encoding="ISO-8859-1"` in its first
  line, from some editors) is read in that encoding and uploaded as UTF-8.
- **The server's rules:** an SVG with a script, a stylesheet, links to other files or CSS `url()` to
  other files is refused, with the file and the reason, before anything is sent.
- **When:** in the Publish tab (with *This layer's QGIS style*), in **Create Style** from a QGIS
  layer or from an SLD file with icons beside it, in **Save Style** when the body names SVG files on your computer, and when changing a
  layer's style from a QGIS layer. The Checks and *Commit Publish?* list the icons, each with a
  preview (*?* when QGIS can't draw that SVG). The style is saved only once the web map has them.
- **Files that aren't on this computer:** a style already on the server can name SVG files on the server's
  server (`symbols/pin.svg`, `file:/var/geoserver/…`). **Save Style** leaves those as they are and
  says so after saving (*pin.svg (fill #ff0000): not on this computer, left as it is in the
  style*); files that are on this computer are still uploaded. **Create Style** and publishing
  refuse a file that can't be found, since there it can only be a file on this computer.

The plugin asks the server once per sign-in whether it stores icons. If the server doesn't answer (an error
rather than a yes or no), the SVGs are refused as on a server without icons, and the server is asked again
after a minute.

PNG or other image markers, and SVGs on a server without icons, are still refused: use markers
(simple, font or ellipse) instead. An `ExternalGraphic` that names a bare file (`marker.png`) is
accepted: it refers to a file your administrator uploaded next to the style. `http(s)://` URLs are left
to the web map.

See [Manage your workspace's styles](../how-to/manage-styles.md).
