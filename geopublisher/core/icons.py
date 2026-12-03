"""SVG icons of a QGIS style, uploaded to Graph as workspace style assets (Graph task 3222).

QGIS exports an SVG marker as two ExternalGraphics: the file on this computer with its colours as
parameters (plane.svg?fill=%23ff0000&outline=...), and a "plain fallback" relative to QGIS's SVG
folders (gpsicons/plane.svg). GeoServer can read neither. For each icon the plugin:

1. bakes the colours into the file with QGIS's own SVG cache (the code QGIS draws it with), so
   the result doesn't depend on GeoServer's parametric SVG support, and every colour is its own
   file;
2. writes it in canonical XML (attributes sorted): QGIS writes attributes in a different order on
   each run, and Graph names a file after a hash of its bytes, so the same icon must give the same
   bytes to be reused;
3. checks it with Graph's rules (check_svg), so a refusal shows before anything is sent;
4. after the upload, points the SLD at the stored file and drops the fallback (rewrite).
"""

import base64
import codecs
import hashlib
import os
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from html import unescape
from urllib.parse import parse_qs, unquote, urlsplit
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from qgis.core import QgsApplication, QgsPathResolver, QgsSymbolLayerUtils
from qgis.PyQt.QtGui import QColor

from .client import GraphError

MAX_BYTES = 512 * 1024           # Graph's limit per icon
SVG_FORMAT = "image/svg+xml"
BAKE_SIZE = 64                   # QGIS's cache needs a size; the SVG keeps its own viewBox
READY_INTERVAL_S = 2             # until GeoServer has the uploaded icons
READY_TIMEOUT_S = 2 * 60         # in the publish task (in the background)
BAKED_CACHE_SIZE = 256           # baked icons kept: the Publish tab checks the style on every edit
WINDOW_TIMEOUT_S = 20            # from a window (Styles tab, Layer Status): QGIS waits meanwhile

_EXTERNAL = re.compile(r"<((?:[\w.-]+:)?)ExternalGraphic\b[^>]*>.*?</\1ExternalGraphic>", re.S)
_HREF = re.compile(r"""(\bxlink:href\s*=\s*)(["'])(.*?)\2""", re.S)
_FORMAT = re.compile(r"<(?:[\w.-]+:)?Format\b[^>]*>\s*([^<]*?)\s*</(?:[\w.-]+:)?Format>")
_CSS_URL = re.compile(r"""url\(\s*['"]?\s*([^'")\s]*)""", re.I)
_BASE_CHARS = re.compile(r"[^a-z0-9_-]+")


@dataclass
class Icon:
    upload_name: str             # the name it's uploaded as; Graph stores <base>-<hash8>.svg
    content: bytes
    hrefs: list = field(default_factory=list)     # the SLD href values (as written) it replaces
    label: str = ""              # for messages: "plane.svg (fill #ff0000, outline #000000)"
    problem: str = ""            # why Graph would refuse it, or ""

    @property
    def stored_name(self):
        return stored_name(self.upload_name, self.content)


@dataclass
class StyleIcons:
    icons: list = field(default_factory=list)        # Icon, one per stored file
    unreadable: list = field(default_factory=list)   # files that can't be read: (label, reason)
    missing: list = field(default_factory=list)      # files named that aren't on this computer: (label, reason)

    def problems(self, missing=True):
        """Why the icons can't be uploaded. `missing=False` leaves out files that aren't on this
        computer: in a style already on Graph they may be files on Graph's server."""
        out = [f"{name}: {reason}" for name, reason in self.unreadable]
        if missing:
            out += [f"{name}: {reason}" for name, reason in self.missing]
        out += [f"{icon.label}: {icon.problem}" for icon in self.icons if icon.problem]
        return out

    def without_missing(self):
        """These icons, with the files that aren't on this computer left as they are in the style."""
        return StyleIcons(self.icons, self.unreadable, [])


def count_text(count):
    """"1 SVG icon", "2 SVG icons"."""
    return f"{count} SVG icon{'' if count == 1 else 's'}"


def stored_name(upload_name, content):
    """The name Graph stores an upload under (styleasset.StoredName): <base>-<sha256[:8]>.svg."""
    name = upload_name.strip().lower()
    name = os.path.splitext(name)[0]
    name = _BASE_CHARS.sub("_", name).strip("_-")
    if len(name) > 40:
        name = name[:40].rstrip("_-")
    return (name or "icon") + "-" + hashlib.sha256(content).hexdigest()[:8] + ".svg"


def check_svg(content):
    """Why Graph would refuse this icon (its styleasset.Validate rules), or "" when it's fine."""
    if len(content) > MAX_BYTES:
        return f"larger than {MAX_BYTES // 1024} KB"
    text = content.decode("utf-8", errors="replace")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        return "has a DOCTYPE or entity declaration, which the server doesn't accept"
    if re.search(r"<\?(?!xml[\s?])", text):
        return "has a processing instruction, which the server doesn't accept"
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        return f"isn't well-formed XML ({e})"
    if root.tag.rsplit("}", 1)[-1].lower() != "svg":
        return "isn't an SVG (its root element isn't <svg>)"
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""
        if tag.lower() in ("script", "foreignobject", "style"):
            return f"has <{tag}>, which the server doesn't accept"
        for key, value in element.attrib.items():
            name = key.rsplit("}", 1)[-1].lower()
            if name.startswith("on"):
                return f"has an event attribute ({name}), which the server doesn't accept"
            if name == "href" and not (value.startswith("#") or value.startswith("data:image/")):
                return f"links to {value[:60]}, and the server only accepts links inside the file"
            if "@import" in value.lower():
                return "has a CSS @import, which the server doesn't accept"
            if any(not url.startswith("#") for url in _CSS_URL.findall(value)):
                return "has a CSS url() to another file, which the server doesn't accept"
    return ""


def _kind(path):
    """What an href's path (parameters split off) names: "url" (http/https), "embedded" (QGIS's
    base64: form), "absolute" (a file anywhere, a Windows drive too), "relative" (a path with a
    folder: icons/plane.svg) or "bare" (a file name alone: plane.svg). The one place that tells
    them apart, for collect and _resolve."""
    lowered = path.lower()
    if lowered.startswith(("http://", "https://")):
        return "url"
    if path.startswith("base64:"):
        return "embedded"
    if os.path.isabs(path) or re.match(r"^[A-Za-z]:[\\/]", path) or path.startswith("\\\\"):
        return "absolute"
    if "/" in path or "\\" in path:
        return "relative"
    return "bare"


def _resolve(path, base_dir=None):
    """The file behind an href path. Raises OSError when there's none (QGIS's own cache would
    quietly draw its "missing image" placeholder instead).

    With `base_dir` (an SLD opened from a file), a relative path or a bare name is a file beside
    the SLD and only there: a missing one is reported, never swapped for a file of the same name in
    QGIS's SVG folders. Without it (an SLD exported from QGIS), a relative path is a name in QGIS's
    SVG folders, as QGIS writes its plain fallbacks."""
    kind = _kind(path)
    if kind == "embedded":
        return path
    if kind in ("relative", "bare"):
        if base_dir:
            path = os.path.normpath(os.path.join(base_dir, path.replace("\\", "/")))
        else:
            path = QgsSymbolLayerUtils.svgSymbolNameToPath(path, QgsPathResolver()) or path
    if not os.path.isfile(path):
        raise FileNotFoundError(f"no such file: {path}")
    return path


def _read(path):
    """The SVG's bytes: a file, or QGIS's embedded "base64:" form."""
    if path.startswith("base64:"):
        return base64.b64decode(path[len("base64:"):])
    with open(path, "rb") as fh:
        return fh.read()


def _color(params, name, opacity_name):
    """The colour a parameter gives, with its opacity; None when the href gives neither. An opacity
    without a colour applies to black, the colour QGIS uses for a param() without a default."""
    value = (params.get(name) or [""])[0]
    opacity = (params.get(opacity_name) or [""])[0]
    if not value and not opacity:
        return None
    color = QColor(value or "black")
    if opacity:
        try:
            color.setAlphaF(max(0.0, min(1.0, float(opacity))))
        except ValueError:
            pass
    return color


_baked = OrderedDict()            # _bake_key -> (baked bytes, check_svg's answer), least recent first
_baked_lock = threading.Lock()    # the publish task bakes in the background


def _bake_key(data, params):
    """What a baked icon depends on: the SVG's bytes as they are now and the colours. Keyed by the
    content, not the file's modification time: a file saved twice within the clock's resolution, or
    put back with its old time, is still baked again."""
    colours = tuple(sorted((k, tuple(v)) for k, v in params.items()))
    return (hashlib.sha256(data).hexdigest(), colours)


def _bake_checked(path, params, base_dir=None):
    """(baked bytes, why Graph would refuse them or ""), from the cache while the file is unchanged."""
    path = _resolve(path, base_dir)
    data = _read(path)                    # small: reading it is cheap, baking it isn't
    key = _bake_key(data, params)
    with _baked_lock:
        if key in _baked:
            _baked.move_to_end(key)
            return _baked[key]
    content = _bake(data, params)
    value = (content, check_svg(content))
    with _baked_lock:
        _baked[key] = value
        while len(_baked) > BAKED_CACHE_SIZE:
            _baked.popitem(last=False)
    return value


# QGIS's SVG parameters, as an href names them (plane.svg?fill=...) and as the SVG writes its
# defaults: fill="param(fill) #0000ff".
_PARAMS = ("fill", "fill-opacity", "outline", "outline-opacity", "outline-width")
_PARAM_DEFAULT = re.compile(
    r"param\(\s*(fill-opacity|fill|outline-opacity|outline-width|outline)\s*\)\s*([^\"';)<>\s]+)")
_WIDE = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"), (codecs.BOM_UTF16_LE, "utf-16"),
         (codecs.BOM_UTF16_BE, "utf-16"), (b"\x00\x00\x00<", "utf-32-be"), (b"<\x00\x00\x00", "utf-32-le"),
         (b"\x00<", "utf-16-be"), (b"<\x00", "utf-16-le"))


def _svg_text(data):
    """The SVG's text, enough to read its param() defaults: UTF-16 and UTF-32 (with or without a
    byte order mark) decoded as such; anything else byte for byte, since the names and colours
    are ASCII in every encoding an SVG declares."""
    for start, encoding in _WIDE:
        if data.startswith(start):
            return data.decode(encoding, "replace")
    return data.decode("latin-1")


def _svg_defaults(data):
    """{parameter: the SVG's own default}, the first one written for each (param(fill) #0000ff)."""
    defaults = {}
    for match in _PARAM_DEFAULT.finditer(_svg_text(data)):
        defaults.setdefault(match.group(1), [match.group(2)])
    return defaults


def _bake(data, params):
    """The SVG (its bytes) with QGIS's colour parameters replaced, in canonical XML. A parameter the
    href doesn't give keeps the SVG's own default, as Graph's map draws it: QGIS's SVG cache would
    otherwise make it black, opaque or 1 wide."""
    if not any(params.get(name) for name in _PARAMS):
        # No parameter: the file as saved, bytes in the encoding its XML declaration names
        # (ISO-8859-1 from some editors), which the parser reads.
        content = source = data
    else:
        params = {**_svg_defaults(data), **{k: v for k, v in params.items() if v and v[0]}}
        fill = _color(params, "fill", "fill-opacity")
        stroke = _color(params, "outline", "outline-opacity")
        try:
            width = float((params.get("outline-width") or ["1"])[0])
        except ValueError:
            width = 1.0
        # QGIS's SVG cache is given the bytes, not the path: for a path it keeps serving what it
        # read before for up to 30 s after the file changes, so an icon just edited would be
        # baked (and cached, and uploaded) as it was. QGIS writes its output in UTF-8 but keeps
        # the file's declaration (encoding="ISO-8859-1"), so it's read as UTF-8 text whatever the
        # declaration says.
        source = "base64:" + base64.b64encode(data).decode("ascii")
        content = bytes(QgsApplication.svgCache().svgContent(
            source, BAKE_SIZE, fill or QColor("black"), stroke or QColor("black"), width, 1, 0, True))
        if not content:
            raise OSError("QGIS couldn't read the file")
        try:
            source = content.decode("utf-8")
        except UnicodeDecodeError:
            return content              # check_svg reports it
    try:
        # Canonical XML has no declaration and is UTF-8, which is what Graph reads.
        return ET.canonicalize(source, strip_text=False).encode("utf-8")
    except (ET.ParseError, LookupError, ValueError):
        return content                  # check_svg reports it


_LABELLED = (("fill", "fill"), ("fill-opacity", "fill opacity"), ("outline", "outline"),
             ("outline-opacity", "outline opacity"), ("outline-width", "outline width"))


def _label(path, params):
    """"plane.svg (fill #ff0000, outline #000000, outline width 1)": the file and every parameter
    the href gives (an opacity of 1 goes without saying), so two icons baked differently from the
    same file don't read the same."""
    name = "embedded SVG" if path.startswith("base64:") else os.path.basename(path)
    given = [f"{label} {(params.get(key) or [''])[0]}" for key, label in _LABELLED
             if (params.get(key) or [""])[0] and not (key.endswith("opacity") and _is_one(params[key][0]))]
    return name + (f" ({', '.join(given)})" if given else "")


def _is_one(value):
    try:
        return float(value) == 1.0
    except ValueError:
        return False


def collect(sld, base_dir=None):
    """The SVG icons an SLD needs uploaded: markers and fills, files and SVGs embedded in a QGIS
    project. http(s) URLs and other image formats are left alone; QGIS's plain fallbacks are
    skipped (rewrite drops them). A bare file name names an icon already stored with the style on
    Graph and is left alone too, unless it has QGIS colour parameters (then it's in QGIS's SVG
    folders) or `base_dir` is given and the file is there.

    `base_dir` is the folder of an SLD opened from a file: relative paths and bare names are files
    beside it (see _resolve). The SLD itself isn't changed: rewrite maps each href as written."""
    found = StyleIcons()
    by_name = {}
    previous_end = 0                 # QGIS's fallback comment sits between the blocks
    for block in _EXTERNAL.finditer(sld):
        before, previous_end = sld[previous_end:block.start()], block.end()
        text = block.group(0)
        fmt = _FORMAT.search(text)
        href_match = _HREF.search(text)
        if not href_match or (fmt and fmt.group(1).strip().lower() != SVG_FORMAT):
            continue
        raw = href_match.group(3)
        href = unescape(raw).strip()
        path, params = _split(href)
        kind = _kind(path)
        if kind == "url":
            continue
        if kind == "bare" and not (base_dir and os.path.isfile(os.path.join(base_dir, path))) and (
                base_dir or not params):
            continue                                     # an icon already stored with the style
        if _is_fallback(before, params):
            continue                                     # dropped by rewrite
        try:
            content, problem = _bake_checked(path, params, base_dir)
        except FileNotFoundError as e:
            found.missing.append((_label(path, params), f"can't be read ({e})"))
            continue
        except (OSError, ValueError) as e:
            found.unreadable.append((_label(path, params), f"can't be read ({e})"))
            continue
        base = os.path.splitext(os.path.basename(path))[0] if not path.startswith("base64:") else "embedded"
        colour = (params.get("fill") or [""])[0].lstrip("#")
        upload = f"{base}_{colour}.svg" if colour else f"{base}.svg"
        key = stored_name(upload, content)
        if key in by_name:
            by_name[key].hrefs.append(raw)
            continue
        icon = Icon(upload, content, [raw], _label(path, params), problem)
        by_name[key] = icon
        found.icons.append(icon)
    _tell_apart(found.icons)
    return found


def _tell_apart(icons):
    """Two different icons whose labels still read the same (an opacity of 1 against one the SVG
    sets itself): each gets its stored name, which differs, so a problem names the right one."""
    labels = [icon.label for icon in icons]
    for icon in icons:
        if labels.count(icon.label) > 1:
            icon.label = f"{icon.label} [{icon.stored_name}]"


def _split(href):
    """(path, colour parameters) of an href. Split by hand: urlsplit reads a Windows drive
    (C:/...) as a URL scheme. QGIS writes the path as is and only encodes the parameters."""
    path, _, query = href.partition("?")         # base64 data never holds a "?"
    if path.lower().startswith("file:"):
        path = unquote(urlsplit(path).path)
        if re.match(r"^/[A-Za-z]:/", path):
            path = path[1:]                                 # file:///C:/... on Windows
    return path, parse_qs(query)


def _is_fallback(before, params):
    """QGIS's "Plain SVG fallback": the same file without its colours (a name in QGIS's SVG folders,
    or the path for a file elsewhere), right after the comment QGIS writes. Dropped: the baked icon
    before it already draws it. `before`: the text since the previous ExternalGraphic, not the
    whole SLD up to here, so a style with many icons is checked in linear time."""
    return not params and bool(re.search(r"<!--\s*Plain SVG fallback, no parameters\s*-->\s*$", before))


def rewrite(sld, stored):
    """The SLD with each icon href replaced by the stored file name ({href as written: stored
    name}) and QGIS's plain fallbacks removed."""
    def swap(block):
        text = block.group(0)
        href = _HREF.search(text)
        if href and href.group(3) in stored:
            return _HREF.sub(lambda m: f"{m.group(1)}{m.group(2)}{stored[href.group(3)]}{m.group(2)}", text, count=1)
        return text
    out = _EXTERNAL.sub(swap, sld)
    # Fallbacks: the block after QGIS's comment, with the comment.
    pattern = re.compile(r"\s*<!--\s*Plain SVG fallback, no parameters\s*-->\s*(<((?:[\w.-]+:)?)ExternalGraphic\b[^>]*>.*?</\2ExternalGraphic>)", re.S)

    def drop(match):
        href = _HREF.search(match.group(1))
        return "" if href and href.group(3) not in stored.values() else match.group(0)
    return pattern.sub(drop, out)


def _beside(href, base_dir):
    """The file an href names beside an SLD opened from `base_dir` (a relative path or a bare name
    that's there), else ""."""
    path, _ = _split(unescape(href).strip())
    if _kind(path) not in ("relative", "bare"):
        return ""
    full = os.path.normpath(os.path.join(base_dir, path.replace("\\", "/")))
    return full if os.path.isfile(full) else ""


def beside(sld, base_dir):
    """(found, missing): the SVG hrefs of an SLD opened from `base_dir` that are relative paths or
    bare names, as written, split by whether the file is beside the SLD. A bare name that isn't
    there names an icon on Graph (see collect)."""
    found, missing = [], []
    for block in _EXTERNAL.finditer(sld):
        text = block.group(0)
        fmt = _FORMAT.search(text)
        href = _HREF.search(text)
        if not href or (fmt and fmt.group(1).strip().lower() != SVG_FORMAT):
            continue
        written = unescape(href.group(3)).strip()
        if _kind(_split(written)[0]) not in ("relative", "bare"):
            continue
        target = found if _beside(href.group(3), base_dir) else missing
        if written not in target:
            target.append(written)
    return found, missing


def localize(sld, base_dir):
    """The SLD with each SVG icon found beside it (beside) named by the file's absolute path, for
    QGIS: its SLD reader keeps an href as written, and a relative one isn't looked for beside the
    SLD, so the layer would draw "?". QGIS then refers to the files where they are. Only the copy
    given to QGIS changes; quotes in a folder name are escaped for the attribute."""
    def swap(block):
        text = block.group(0)
        href = _HREF.search(text)
        full = _beside(href.group(3), base_dir) if href else ""
        if not full:
            return text
        _, _, query = unescape(href.group(3)).strip().partition("?")
        value = escape(full + ("?" + query if query else ""), {'"': "&quot;", "'": "&apos;"})
        return text[:href.start(3)] + value + text[href.end(3):]
    return _EXTERNAL.sub(swap, sld)


def for_graph(sld, stores_icons, base_dir=None):
    """(icons found, the SLD as Graph will get it) for checking a style before it's sent. When it
    has SVG files and Graph stores icons (stores_icons(), only asked then), the SLD points at the
    icons' names-to-be, so sld_check no longer sees files on this computer. Otherwise
    (StyleIcons(), sld): sld_check then refuses the files. `base_dir`: see collect."""
    found = collect(sld, base_dir)
    if not (found.icons or found.unreadable or found.missing) or not stores_icons():
        return StyleIcons(), sld
    return found, rewrite(sld, placeholder_names(found))


def describe(found, when):
    """"2 SVG icons will be uploaded <when>: plane.svg (fill #ff0000, outline #000000); …"."""
    count = len(found.icons)
    names = "; ".join(icon.label for icon in found.icons[:4]) + (f"; and {count - 4} more" if count > 4 else "")
    return f"{count_text(count)} will be uploaded {when}: {names}."


def placeholder_names(found):
    """{href: stored name} as Graph will name the icons, to check an SLD before uploading them."""
    return {href: icon.stored_name for icon in found.icons for href in icon.hrefs}


def upload(client, sld, found, is_cancelled=lambda: False, timeout_s=None):
    """Upload the icons `found` in `sld`, wait until GeoServer has them (Graph refuses a style that
    names an icon that isn't ready), and return (the SLD pointing at them, their stored names).
    Raises GraphError when Graph refuses them or they aren't ready in time; uploading again
    reuses the files already there."""
    if found.problems():
        raise GraphError("The style's SVG icons can't be uploaded: " + "; ".join(found.problems()))
    if not found.icons:
        return sld, []
    results = client.upload_style_assets([(icon.upload_name, icon.content) for icon in found.icons])
    names = {r.get("filename") for r in results}
    stored = {}
    for icon in found.icons:
        if icon.stored_name not in names:
            raise GraphError(f"The server didn't store the icon {icon.label}.")
        stored.update({href: icon.stored_name for href in icon.hrefs})
    pending = {r.get("filename") for r in results if not r.get("ready")} & names
    deadline = time.time() + (READY_TIMEOUT_S if timeout_s is None else timeout_s)
    while pending:
        if is_cancelled():
            raise GraphError("Stopped waiting for the style's icons.")
        if time.time() >= deadline:
            raise GraphError("The web map doesn't have the style's icons yet (" + ", ".join(sorted(pending)) +
                             "). Try again in a minute: the uploaded icons are reused.")
        time.sleep(READY_INTERVAL_S)
        pending -= {a.get("filename") for a in client.style_assets() if a.get("ready")}
    return rewrite(sld, stored), sorted(set(stored.values()))
