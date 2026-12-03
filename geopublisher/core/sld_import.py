"""Apply an SLD to a QGIS layer: the other way round from style_export.

QGIS reads vector SLDs itself (SLD 1.0 and SE 1.1: rules, filters, ElseFilter, scale ranges,
labels), so this module checks what it would do first and keeps the layer's style:
- a style only draws on some geometries: points on points (and at polygon centroids), lines on
  lines and polygon outlines, areas on polygons. QGIS refuses lines on a point layer and leaves
  other mismatches unchanged while saying it worked;
- what QGIS can't read is listed: marks it doesn't have (shape://, ttf://…, drawn as circles),
  colours or sizes from a function (default grey), labels from a function (no labels);
- the SLD becomes a named style in the layer's style manager, so the style it had stays one
  click away (undo).
Raster SLDs aren't read by QGIS at all ("Layer type 1 not supported"): sld_raster makes the
renderer from them instead.
"""

import hashlib
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from qgis.core import Qgis, QgsMapLayer, QgsMapLayerStyle, QgsReadWriteContext, QgsSimpleMarkerSymbolLayerBase
from qgis.PyQt.QtXml import QDomDocument

from . import icons, sld_check, sld_raster
from .sld_check import element_text as _text
from .sld_check import local_name as _local

POINT, LINE, POLYGON = "point", "line", "polygon"
SYMBOLIZERS = {"pointsymbolizer": POINT, "linesymbolizer": LINE, "polygonsymbolizer": POLYGON}
# What each layer geometry can draw (as QGIS and Graph's map do): points at polygon centroids,
# lines as polygon outlines.
DRAWS_ON = {POINT: {POINT}, LINE: {LINE}, POLYGON: {POINT, LINE, POLYGON}}
GEOMETRY_WORDS = {POINT: "points", LINE: "lines", POLYGON: "areas"}
LAYER_WORDS = {POINT: "point", LINE: "line", POLYGON: "polygon"}
MAP_SERVICES = {"wms", "wcs", "xyz", "arcgismapserver", "arcgisfeatureserver", "vectortile"}
PASTED = "Pasted SLD"
# The Graph style applied to a layer (JSON: style, workspace, a hash of its body and the
# fingerprint of the style it made), so Publish can use that style instead of making a new one
# from the QGIS style. A custom property, so it's saved with the project and goes with the style
# in the layer's style list.
APPLIED = "geopublisher/applied_style"
_UUID = re.compile(r"\{[0-9a-fA-F-]{36}\}")


def style_name(graph_style=""):
    """The name the SLD gets in the layer's style list."""
    return f"GeoPublisher: {graph_style}" if graph_style else PASTED


@dataclass
class SldInfo:
    errors: list = field(default_factory=list)      # what Graph's validator would reject too
    raster: bool = False                            # a RasterSymbolizer and nothing for vectors
    geometries: set = field(default_factory=set)    # POINT, LINE, POLYGON
    rules: int = 0
    drawing_rules: int = 0                          # rules with a point, line or polygon symbolizer
    rule_names: list = field(default_factory=list)
    scaled_rules: int = 0                           # rules with a scale range
    labels: bool = False
    fields: list = field(default_factory=list)      # property names, in order
    styles: list = field(default_factory=list)      # UserStyle names (QGIS reads the first)
    unknown_marks: list = field(default_factory=list)
    functions: list = field(default_factory=list)   # function names in symbol properties
    label_functions: list = field(default_factory=list)
    label_text: bool = False                        # literal text around a label's field
    icons: list = field(default_factory=list)       # bare file names (Graph's style icons)
    local_icons: list = field(default_factory=list) # icons beside the SLD file it was opened from
    missing_icons: list = field(default_factory=list)  # relative paths not beside that file
    raster_style: object = None                     # sld_raster.RasterStyle, for a raster SLD

    @property
    def valid(self):
        return not self.errors

    def summary(self):
        """“points style · 4 rules · labels · fields: cat, name” / “raster style · colour ramp · …”."""
        if self.raster:
            return "raster style · " + self.raster_style.summary()
        kind = " and ".join(GEOMETRY_WORDS[g] for g in (POINT, LINE, POLYGON) if g in self.geometries) + " style"
        if not self.geometries:
            kind = "labels only"
        parts = [kind, f"{self.rules} rule{'' if self.rules == 1 else 's'}"]
        if self.labels and self.geometries:
            parts.append("labels")
        if self.icons:
            parts.append(f"{len(self.icons)} server icon{'' if len(self.icons) == 1 else 's'}")
        if self.local_icons:
            parts.append(f"{len(self.local_icons)} icon{'' if len(self.local_icons) == 1 else 's'} "
                         "beside the file")
        if self.fields:
            parts.append("fields: " + ", ".join(self.fields))
        return " · ".join(parts)


def _known_mark(name):
    name = name.strip()
    if not name or "://" in name:
        return False
    try:
        _shape, ok = QgsSimpleMarkerSymbolLayerBase.decodeShape(name)
    except TypeError:
        return True
    return bool(ok)


def analyse(body, base_dir=None):
    """What the SLD holds, for checking it against a layer. `base_dir`: the folder of the SLD file
    it was opened from, where its icons (icons/plane.svg) are."""
    info = SldInfo()
    info.errors = sld_check.check(body)[0]
    if info.errors:
        return info
    root = ET.fromstring(body.strip())
    styles = [element for element in root.iter() if _local(element.tag) == "userstyle"]
    info.styles = [next((_text(c) for c in style if _local(c.tag) == "name"), "") for style in styles]
    first = styles[0] if styles else root                       # QGIS reads the first style only
    geometry_names = {id(child) for element in first.iter() if _local(element.tag) == "geometry"
                      for child in element.iter()}            # the geometry column, not a field
    for element in first.iter():
        name = _local(element.tag)
        if name == "rule":
            info.rules += 1
            children = {_local(child.tag): child for child in element}
            if set(children) & set(SYMBOLIZERS):
                info.drawing_rules += 1
                if "name" in children and _text(children["name"]):
                    info.rule_names.append(_text(children["name"]))
            if {"minscaledenominator", "maxscaledenominator"} & set(children):
                info.scaled_rules += 1
        elif name == "rastersymbolizer":
            info.raster = True
        elif name in SYMBOLIZERS:
            info.geometries.add(SYMBOLIZERS[name])
            for child in element.iter():
                if _local(child.tag) == "function":
                    fn = child.get("name", "function")
                    if fn not in info.functions:
                        info.functions.append(fn)
        elif name == "textsymbolizer":
            info.labels = True
            label = next((c for c in element if _local(c.tag) == "label"), None)
            if label is not None:
                for child in label.iter():
                    if _local(child.tag) == "function":
                        fn = child.get("name", "function")
                        if fn not in info.label_functions:
                            info.label_functions.append(fn)
                if (label.text or "").strip() or any((c.tail or "").strip() for c in label):
                    info.label_text = True
        elif name == "propertyname" and id(element) not in geometry_names:
            prop = _text(element).rsplit(":", 1)[-1]           # ns:field is the field
            if prop and prop not in info.fields:
                info.fields.append(prop)
        elif name == "wellknownname":
            mark = _text(element)
            if mark and not _known_mark(mark) and mark not in info.unknown_marks:
                info.unknown_marks.append(mark)
    if info.geometries or info.labels:
        info.raster = False                         # e.g. GeoServer's “generic”: a rule for each kind
    elif info.raster:
        info.raster_style = sld_raster.from_style(first)
    for element in first.iter():
        if _local(element.tag) != "onlineresource":
            continue
        link = next((v.strip() for k, v in element.attrib.items() if _local(k) == "href"), "")
        if link and "/" not in link and "\\" not in link and ":" not in link and link not in info.icons:
            info.icons.append(link)
    if base_dir:
        found, missing = icons.beside(body, base_dir)
        info.local_icons = found
        info.icons = [link for link in info.icons if link not in found]
        info.missing_icons = [link for link in missing if link not in info.icons]   # bare: on Graph
    return info


def layer_geometry(layer):
    """POINT, LINE or POLYGON for a vector layer with geometry, else ""."""
    if not hasattr(layer, "geometryType"):
        return ""
    return {Qgis.GeometryType.Point: POINT, Qgis.GeometryType.Line: LINE,
            Qgis.GeometryType.Polygon: POLYGON}.get(layer.geometryType(), "")


def why_not(info, layer):
    """Why the layer can't take the SLD (shown next to it, greyed), or "" when it can."""
    if not info.valid:
        return info.errors[0]
    if layer.providerType() in MAP_SERVICES:
        return "map service · can't be styled"
    if layer.type() == QgsMapLayer.LayerType.RasterLayer:
        if not info.raster:
            return "raster layer · this is a vector style"
        bands = layer.bandCount()
        missing = [b for b in info.raster_style.bands if b < 1 or b > bands]
        if missing:
            return f"the style uses band {missing[0]}; the raster has {bands}"
        return ""
    if layer.type() != QgsMapLayer.LayerType.VectorLayer:
        return "can't be styled"
    if info.raster:
        return "vector layer · this is a raster style"
    geometry = layer_geometry(layer)
    if not geometry:
        return "no geometry"
    if info.geometries and not info.geometries & DRAWS_ON[geometry]:
        drawn = " and ".join(GEOMETRY_WORDS[g] for g in (POINT, LINE, POLYGON) if g in info.geometries)
        return f"{LAYER_WORDS[geometry]} layer · this style draws {drawn}"
    return ""


def note(info, layer):
    """A short note next to a layer that can take the SLD but draws part of it differently."""
    if layer.type() == QgsMapLayer.LayerType.RasterLayer:
        bands = layer.bandCount()
        return f"raster · {bands} band{'' if bands == 1 else 's'}"
    geometry = layer_geometry(layer)
    if geometry == POLYGON and POINT in info.geometries and POLYGON not in info.geometries:
        return f"{LAYER_WORDS[geometry]} · points drawn at each centroid"
    return LAYER_WORDS.get(geometry, "")


def warnings(info, layer):
    """What carries over differently or not at all; the SLD still applies."""
    if info.raster:
        out = [f"The SLD has {len(info.styles)} styles; QGIS uses the first, {info.styles[0] or 'the first'}."] \
            if len(info.styles) > 1 else []
        unread = info.raster_style.unread
        return out + (["QGIS doesn't get: " + "; ".join(unread) + "."] if unread else [])
    out = []
    names = {f.name().lower() for f in layer.fields()}
    missing = [f for f in info.fields if f.lower() not in names]
    if missing:
        out.append(f"The layer has no field{'' if len(missing) == 1 else 's'} {', '.join(missing)}: "
                   "rules and labels using it won't match any feature.")
    if len(info.styles) > 1:
        first = info.styles[0] or "the first"
        out.append(f"The SLD has {len(info.styles)} styles; QGIS uses the first, {first}.")
    geometry = layer_geometry(layer)
    skipped = sorted(info.geometries - DRAWS_ON.get(geometry, set()))
    if skipped:
        out.append(f"A {LAYER_WORDS[geometry]} layer can't show the style's "
                   + " and ".join(GEOMETRY_WORDS[g] for g in skipped) + ": those rules draw nothing.")
    if info.unknown_marks:
        out.append("Markers QGIS doesn't have, drawn as circles: " + ", ".join(info.unknown_marks) + ".")
    if info.functions:
        out.append("Symbol properties from a function, which QGIS can't read (" + ", ".join(info.functions)
                   + "): QGIS's defaults are used, such as grey for a colour.")
    if info.label_functions:
        out.append("The label is a function (" + ", ".join(info.label_functions) + "), which QGIS can't read: "
                   "no labels.")
    elif info.label_text:
        out.append("The label mixes text and fields; QGIS keeps only the field.")
    if info.icons:
        out.append("Server icons (" + ", ".join(info.icons) + ") aren't on this computer: drawn as “?”.")
    if info.missing_icons:
        out.append("Icons not found beside the SLD file (" + ", ".join(info.missing_icons) + "): drawn as “?”.")
    return out


@dataclass
class Applied:
    layer_id: str
    name: str                    # the style it was saved as
    previous: str                # the style that was current before
    before: object = None        # QgsMapLayerStyle, when the SLD replaced the current style itself
    mark: str = ""               # the layer's APPLIED property before
    replaced: object = None      # QgsMapLayerStyle of a style called `name` that the apply replaced
    warnings: list = field(default_factory=list)   # what didn't come through, seen after applying


class ApplyError(Exception):
    pass


def apply(layer, body, name, info=None, graph_style="", workspace="", base_dir=None):
    """Make the SLD the layer's current style, saved as `name` in its style list; the style it had
    stays there. `graph_style` is the Graph style the SLD is (in `workspace`), remembered on the
    layer for Publish. `base_dir`: the folder of the SLD file it was opened from; its icons there
    are given to QGIS by their full path, so the layer draws them (and keeps drawing them).
    Raises ApplyError (with QGIS's reason) and leaves the layer as it was."""
    info = info or analyse(body, base_dir)
    reason = why_not(info, layer)
    if reason:
        raise ApplyError(reason)
    manager = layer.styleManager()
    previous = manager.currentStyle()
    before = QgsMapLayerStyle()
    before.readFromLayer(layer)
    replaced = None
    if name != previous:
        if name in manager.styles():             # the same SLD applied again: replace, don't pile up,
            replaced = manager.style(name)       # but keep the earlier one for a failure or Undo
            manager.removeStyle(name)
        manager.addStyleFromLayer(name)
        manager.setCurrentStyle(name)
    if info.raster:
        try:
            layer.setRenderer(sld_raster.renderer(info.raster_style, layer))
        except Exception as e:                   # a renderer QGIS can't make for this raster
            _restore(layer, name, previous, before, replaced)
            raise ApplyError(f"The style couldn't be made for this raster: {e}. "
                             "The layer's style wasn't changed.") from e
        layer.triggerRepaint()
        return Applied(layer.id(), name, previous, before if name == previous else None,
                       _remember(layer, graph_style, workspace, body), replaced)
    path = os.path.join(tempfile.mkdtemp(prefix="graph-sld-"), "style.sld")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(_as_utf8((icons.localize(body, base_dir) if base_dir else body).strip()))
        message, ok = layer.loadSldStyle(path)
    finally:
        try:
            os.remove(path)
            os.rmdir(os.path.dirname(path))
        except OSError:
            pass
    if not ok:
        _restore(layer, name, previous, before, replaced)
        reason = re.sub(r"^.*?failed because:\s*", "", (message or "").strip(), flags=re.S)
        raise ApplyError(f"QGIS couldn't read the style{': ' + reason if reason else ''}. "
                         "The layer's style wasn't changed.")
    layer.triggerRepaint()
    applied = Applied(layer.id(), name, previous, before if name == previous else None,
                      _remember(layer, graph_style, workspace, body), replaced)
    applied.warnings = _after(info, layer)
    return applied


# What draws the layer: a change elsewhere (fields, aliases, forms, the attribute table, actions,
# map tips) isn't a change of its style.
def _drawing():
    category = QgsMapLayer.StyleCategory
    return category.Symbology | category.Labeling | category.Rendering


def fingerprint(layer):
    """A hash of what draws the layer (symbols, labels, scale range, opacity), the same for the same
    style in another QGIS session: see canonical."""
    doc = QDomDocument()
    layer.exportNamedStyle(doc, QgsReadWriteContext(), _drawing())
    return hashlib.sha1(canonical(doc.toString()).encode("utf-8"), usedforsecurity=False).hexdigest()


def canonical(xml):
    """A QGIS style's XML in one form whatever wrote it: attributes sorted (Qt5 writes them in an
    order that changes with each QGIS session), the ids QGIS makes anew for symbols, rules and
    categories left out, and without the QGIS version. Symbols kept as XML inside an attribute
    (a label's callout) are made canonical too."""
    root = ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", xml, count=1))
    if root.tag == "qgis":
        root.attrib.pop("version", None)
    for element in root.iter():
        for key, value in list(element.attrib.items()):
            value = _UUID.sub("", value)
            if value.lstrip().startswith("<"):
                try:
                    value = canonical(value)
                except ET.ParseError:
                    pass
            element.set(key, value)
    return ET.canonicalize(ET.tostring(root, encoding="unicode"), strip_text=True)


def body_hash(body):
    """A hash of an SLD body as XML: the same whatever its line endings (the editor shows a CRLF
    body with LF), indentation, attribute order or XML declaration, so a body Graph gives back
    reformatted is still the one that was applied."""
    text = (body or "").replace("\r\n", "\n").strip()
    try:
        text = ET.canonicalize(xml_data=re.sub(r"^<\?xml[^>]*\?>", "", text), strip_text=True)
    except ET.ParseError:
        pass
    return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def applied_mark(layer):
    """What the last apply of a Graph style noted on the layer's current style: {"style",
    "workspace", "body", "fingerprint"}, or {} when there's none (or it's unreadable)."""
    try:
        mark = json.loads(str(layer.customProperty(APPLIED, "") or "") or "{}")
    except ValueError:
        return {}
    return mark if isinstance(mark, dict) and mark.get("style") else {}


def applied_style(layer, workspace=None, body=None):
    """(Graph style, unchanged): the Graph style last applied to the layer, and whether the layer
    still draws it as applied (not changed in QGIS, nor switched to another style). With
    `workspace`, a style applied from another workspace isn't it; with `body`, the Graph style's
    body now, it's unchanged only while Graph's style is still what was applied. ("", False) when
    the layer's last apply wasn't a Graph style."""
    mark = applied_mark(layer)
    if not mark or (workspace is not None and mark.get("workspace", "") != workspace):
        return "", False
    unchanged = mark.get("fingerprint") == fingerprint(layer) and (body is None or mark.get("body") == body_hash(body))
    return mark["style"], unchanged


def _remember(layer, graph_style, workspace, body):
    """Note the applied Graph style on the layer (or that a pasted SLD replaced it); returns what
    was noted before, for Undo."""
    before = str(layer.customProperty(APPLIED, "") or "")
    mark = {"style": graph_style, "workspace": workspace, "body": body_hash(body),
            "fingerprint": fingerprint(layer)} if graph_style else {}
    _set_mark(layer, json.dumps(mark, sort_keys=True) if mark else "")
    return before


def _set_mark(layer, mark):
    if mark:
        layer.setCustomProperty(APPLIED, mark)
    else:
        layer.removeCustomProperty(APPLIED)


def _as_utf8(body):
    """The body with its XML declaration saying UTF-8, the encoding it's written in (a pasted
    ISO-8859-1 SLD is already text here)."""
    return re.sub(r"""^(<\?xml[^>]*?\bencoding\s*=\s*)(["'])[^"']*\2""", r"\1\2UTF-8\2", body, count=1)


def _after(info, layer):
    """What QGIS didn't make from the SLD, by comparing what it holds with the layer now."""
    out = []
    if info.labels and info.geometries and not layer.labelsEnabled():
        out.append("The SLD has labels, but QGIS didn't make any from them.")
    renderer = layer.renderer()
    if renderer is not None and renderer.type() == "RuleRenderer":
        made = len(renderer.rootRule().children())
        if 0 < made < info.drawing_rules:
            out.append(f"The SLD has {info.drawing_rules} rules; QGIS made {made}.")
    return out


def undo(layer, applied):
    """Put back the style the layer had before `applied`. False when it can't: the earlier style
    was removed or renamed in the layer's style list meanwhile."""
    ok = _restore(layer, applied.name, applied.previous, applied.before, applied.replaced)
    if ok:
        _set_mark(layer, applied.mark)
    layer.triggerRepaint()
    return ok


def _restore(layer, name, previous, before, replaced=None):
    """Make `previous` current again and remove the style `name` an apply added, putting back the
    style of that name it replaced (applied earlier, maybe changed since in QGIS)."""
    manager = layer.styleManager()
    if name != previous:
        if previous not in manager.styles() or not manager.setCurrentStyle(previous):
            return False
        manager.removeStyle(name)
        if replaced is not None:
            manager.addStyle(name, replaced)
        return True
    if before is not None:
        before.writeToLayer(layer)
    return True
