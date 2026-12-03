"""Check an SLD before it goes to Graph: the structure Graph's own validator requires, and the
point markers GeoServer can draw.

Graph only checks the structure, so a style it accepts can still fail in GeoServer, which then
can't draw the layer or its legend. Two causes come from QGIS styles:
- a marker GeoServer doesn't have (star_diamond, heart, rounded_square...): "The specified mark
  star_diamond was not found!";
- an SVG or image symbol: QGIS points it at a file on the user's computer, and GeoServer answers
  "no protocol". Such files must be uploaded next to the style first (a StyleAsset).
"""

import re

from . import xml_safe

NOT_SLD = "Only SLD (XML) styles are supported — paste an SLD document."

# Bare WellKnownName values GeoServer draws: its own marks plus the QGIS ones it knows
# (checked with GetLegendGraphic against GeoServer 2.27 / GeoServer Cloud).
GEOSERVER_MARKS = {
    "circle", "square", "triangle", "star", "cross", "x", "arrow",
    "arrowhead", "cross2", "diamond", "equilateral_triangle", "filled_arrowhead",
    "hexagon", "line", "pentagon", "rectangle",
}

# QGIS markers GeoServer doesn't draw, and the closest one it does.
MARK_REPLACEMENTS = {
    "star_diamond": "star",
    "asterisk_fill": "cross2",
    "cross_fill": "cross",
    "decagon": "circle",
    "octagon": "hexagon",
    "heart": "circle",
    "shield": "pentagon",
    "rounded_square": "square",
    "square_with_corners": "square",
    "trapezoid": "square",
    "parallelogram_left": "square",
    "parallelogram_right": "square",
    "half_square": "square",
    "quarter_square": "square",
    "diagonal_half_square": "triangle",
    "left_half_triangle": "triangle",
    "right_half_triangle": "triangle",
    "semi_circle": "circle",
    "third_circle": "circle",
    "quarter_circle": "circle",
    "half_arc": "circle",
    "third_arc": "circle",
    "quarter_arc": "circle",
}

XLINK = "http://www.w3.org/1999/xlink"
_HREF = re.compile(r"""<(?:[\w.-]+:)?OnlineResource\b[^>]*?\bxlink:href\s*=\s*(["'])(.*?)\1""", re.S)
_MARK = re.compile(r"(<(?:[\w.-]+:)?WellKnownName\b[^>]*>)(\s*)([^<]*?)(\s*)(</(?:[\w.-]+:)?WellKnownName>)")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def local_name(tag):
    """An element's or attribute's name without its namespace, in lower case (SLD readers match
    names without case or prefix, as Graph does)."""
    return _local(tag).lower()


def element_text(element):
    """All the text inside an element, trimmed ("" for None)."""
    return "".join(element.itertext()).strip() if element is not None else ""


def _supported(name):
    name = name.strip()
    if name.startswith("qgis://"):
        return name[len("qgis://"):] in GEOSERVER_MARKS - {"square", "x"}
    # shape://, extshape://, ttf://, wkt://... depend on GeoServer's setup; leave them to it
    return "://" in name or name.lower() in GEOSERVER_MARKS


def unsupported_marks(body):
    """The marker names in the SLD that GeoServer can't draw, in order of appearance."""
    found = []
    for match in _MARK.finditer(body):
        name = match.group(3).strip()
        if name and not _supported(name) and name not in found:
            found.append(name)
    return found


def replace_marks(body):
    """Swap the QGIS markers GeoServer doesn't have for the closest one it does.
    Returns (body, [(old, new), ...]); markers with no known replacement are left alone."""
    replaced = []

    def swap(match):
        name = match.group(3).strip()
        bare = name[len("qgis://"):] if name.startswith("qgis://") else name
        new = MARK_REPLACEMENTS.get(bare)
        if new is None or _supported(name):
            return match.group(0)
        if (name, new) not in replaced:
            replaced.append((name, new))
        return match.group(1) + match.group(2) + new + match.group(4) + match.group(5)

    return _MARK.sub(swap, body), replaced


def declare_xlink(body):
    """Declare the xlink namespace on the root when the SLD uses xlink: without it (QGIS's SE export
    doesn't), which GeoServer otherwise rejects: 'The prefix "xlink" ... is not bound'."""
    if "xlink:" not in body or "xmlns:xlink" in body:
        return body
    return re.sub(r"(<(?:[\w.-]+:)?StyledLayerDescriptor\b)", rf'\1 xmlns:xlink="{XLINK}"', body, count=1)


def local_images(body):
    """The images (ExternalGraphic hrefs) GeoServer can't reach: files on this computer, project
    embedded images, paths. Bare file names are allowed, for files uploaded next to the style;
    http(s) URLs are left to GeoServer. Returns their file names, in order."""
    found = []
    for match in _HREF.finditer(body):
        href = match.group(2).strip()
        scheme = href.split(":", 1)[0].lower() if ":" in href else ""
        if scheme in ("http", "https") and "://" in href:
            continue
        local = (scheme in ("file", "base64") or (len(scheme) == 1 and href[1:3] in (":/", ":\\"))
                 or "/" in href or "\\" in href)
        if not local:
            continue
        name = "embedded image" if scheme == "base64" else re.split(r"[\\/]", href.split("?", 1)[0])[-1]
        if name not in found:
            found.append(name)
    return found


def describe(replaced):
    """"star_diamond → star, heart → circle"."""
    return ", ".join(f"{old} → {new}" for old, new in replaced)


def check(body):
    """(errors, warnings) for an SLD.

    errors: what Graph's validator (style.validateSLD) or GeoServer's XML parser would reject. As
    in Graph, element names are matched without case or namespace, and StyledLayerDescriptor
    needs a version attribute.
    warnings: what GeoServer accepts but can't draw: images on this computer, markers it doesn't
    have. They block creating a style from QGIS, but not saving a style that is already in Graph.
    """
    text = body.strip()
    if not text:
        return ["The style body is empty."], []
    if not text.startswith("<"):
        return [NOT_SLD], []
    try:
        root = xml_safe.fromstring(text)
    except xml_safe.ParseError as e:
        line, column = e.position
        reason = str(e).split(":")[0]
        if reason == "unbound prefix" and "xlink:" in text and "xmlns:xlink" not in text:
            return [f'The SLD uses xlink: without declaring it; add xmlns:xlink="{XLINK}" to '
                    "the StyledLayerDescriptor."], []
        return [f"The SLD isn't valid XML (line {line}, column {column + 1}): {reason}."], []

    errors = []
    elements = list(root.iter())
    names = {_local(element.tag).lower() for element in elements}
    sld = [element for element in elements if _local(element.tag).lower() == "styledlayerdescriptor"]
    if not sld:
        errors.append("The SLD needs a StyledLayerDescriptor element.")
    elif not any(_local(key) == "version" and value for element in sld for key, value in element.attrib.items()):
        errors.append("The StyledLayerDescriptor needs a version attribute, for example version=\"1.0.0\".")
    for needed, message in (
            (("namedlayer", "userlayer"), "The SLD needs a NamedLayer or UserLayer."),
            (("userstyle",), "The SLD needs a UserStyle."),
            (("featuretypestyle",), "The SLD needs a FeatureTypeStyle."),
            (("rule",), "The SLD needs at least one Rule.")):
        if not names.intersection(needed):
            errors.append(message)

    warnings = []
    images = local_images(text)
    if images:
        warnings.append(f"The style uses images on this computer ({', '.join(images)}) that the web map can't "
                        "read. Image symbols (and SVG symbols on a server that doesn't store icons) can't be "
                        "published from QGIS; use markers instead, or ask your administrator to upload the images "
                        "next to the style.")
    for name in unsupported_marks(text):
        hint = MARK_REPLACEMENTS.get(name.removeprefix("qgis://"))
        warnings.append(f"The web map has no “{name}” marker" + (f"; the closest it has is “{hint}”." if hint else
                        f". Use one of: {', '.join(sorted(GEOSERVER_MARKS))}."))
    return errors, warnings


def problems(body):
    """Everything that stops a style made from QGIS: errors and warnings together; [] when fine."""
    errors, warnings = check(body)
    return errors + warnings
