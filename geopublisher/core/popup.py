"""A raster's popup template: the GetFeatureInfo FTL the Graph map shows when the layer is clicked.

The template is generated with process-data's generator (core/ftl, the parts the plugin uses) from what the
plugin already knows: the classes or categories of the layer's style, its title and its nodata.
Three kinds, as in process-data:

  classified   the value falls into ordered classes (a style with classes)
  categorical  the value is a code with a label (a style with one colour per value)
  value        the value is shown as a number with a unit (a colour ramp or a grey band)

The checks are the text-only ones process-data runs (static_checks) plus the generator's own
refusals and warnings; rendering with GeoServer's engine needs Java and isn't done here.
"""

import difflib
import json
import math
import re
from dataclasses import dataclass, field

from osgeo import gdal
from qgis.core import Qgis, QgsRectangle

from . import rules
from .checks import Check
from .ftl.ftl_templates import (
    FTL_SYNTAX,
    FtlRefused,
    GenerateFtlTemplates,
    ftl_num,
    sld_colormap,
)
from .ftl.ftl_validator import static_checks
from .style_export import discrete_bound

NONE, GENERATE, CUSTOM = "none", "generate", "custom"
CLASSIFIED, CATEGORICAL, VALUE = "classified", "categorical", "value"
FTL_KEYWORD = rules.GEOTIFF
KIND_LABELS = {CLASSIFIED: "Classes", CATEGORICAL: "Categories", VALUE: "Value with a unit"}
MAX_BYTES = 65536          # Graph refuses a larger template
MAX_DECIMALS = 15          # a pixel value (a double) has no more

_generator = GenerateFtlTemplates()


@dataclass
class Classes:
    """What the style says about the values: classes, categories, or neither."""
    kind: str
    breaks: list = field(default_factory=list)     # classified: upper bounds, one fewer than labels
    labels: list = field(default_factory=list)
    codes: dict = field(default_factory=dict)      # categorical: code -> label
    warnings: list = field(default_factory=list)
    unlabelled: list = field(default_factory=list)  # values whose label is empty or just the value

    def __post_init__(self):
        if self.kind == CLASSIFIED:
            self.warnings += [f"the style has a class labelled “{label}”: it's a real class, so the web map shows "
                              "the pixel value there, not No Data. If those pixels are missing data, make that "
                              "value the raster's nodata, or hide the class (opacity 0)."
                              for label in self.labels if _says_no_data(label)]

    def describe(self):
        if self.kind == CLASSIFIED:
            return f"{len(self.labels)} classes"
        if self.kind == CATEGORICAL:
            return f"{len(self.codes)} categories"
        return "no classes, so the value is shown"

    def label_warning(self):
        """Why some rows show a bare number, or ""."""
        if not self.unlabelled:
            return ""
        what = "category has" if self.kind == CATEGORICAL else "class has"
        if len(self.unlabelled) > 1:
            what = "categories have" if self.kind == CATEGORICAL else "classes have"
        return (f"{len(self.unlabelled)} {what} no label in the style ({', '.join(self.unlabelled)}), so the "
                "popup shows the bare value. Add labels in the style (Layer Properties → Symbology).")


@dataclass
class PopupSettings:
    """What the user chose in the Popup template window."""
    mode: str = NONE
    kind: str = ""              # "" = the kind the style suggests
    type_name: str = ""         # shown in the popup as "Type"
    unit: str = ""
    decimals: int = 3
    text: str = ""              # the template, when mode is CUSTOM
    range_key: str = ""         # classes: a row with each class's range, kept from Graph's generated template
    ranges: list = field(default_factory=list)
    band: str = "GRAY_INDEX"    # the band the template reads, kept from Graph's generated template
    extras: list = field(default_factory=list)      # (key, value) rows after pixelValue, kept from it too
    unkept: list = field(default_factory=list)      # what Generate can't write back of Graph's template


def _says_no_data(label):
    """Whether a style label reads as "No Data" (No data, NODATA, no-data…)."""
    return re.sub(r"[\s_-]", "", str(label).casefold()) == "nodata"


def _labelled(value, label):
    """(label, unlabelled?) for a style entry: QGIS fills an unedited label with the value itself."""
    code = ftl_num(value)
    label = (label or "").strip()
    return (label or code), label in ("", code, str(value))


def classes_from_layer(layer):
    """The classes of a raster layer's QGIS style, read from its renderer. The bounds are the ones
    the exported SLD gives GeoServer (style_export.discrete_bound), so the popup's class is the
    colour the map shows, also for a value equal to a bound."""
    from qgis.core import Qgis, QgsPalettedRasterRenderer, QgsSingleBandPseudoColorRenderer
    renderer = layer.renderer()
    try:
        if isinstance(renderer, QgsPalettedRasterRenderer):
            return _categories([(c.value, c.label) for c in renderer.classes()])
        if isinstance(renderer, QgsSingleBandPseudoColorRenderer) and renderer.shader():
            fn = renderer.shader().rasterShaderFunction()
            items = list(fn.colorRampItemList()) if hasattr(fn, "colorRampItemList") else []
            method = fn.colorRampType()
            if method == Qgis.ShaderInterpolationMethod.Exact and items:
                return _categories([(i.value, i.label) for i in items])
            if method == Qgis.ShaderInterpolationMethod.Discrete and len(items) > 1:
                labels, unlabelled = [], []
                for i in items:
                    label = (i.label or "").strip()
                    if math.isinf(i.value):
                        labels.append(label or f"> {ftl_num(items[-2].value)}")
                        continue
                    labels.append(label or f"≤ {ftl_num(i.value)}")
                    if not label or label in (ftl_num(i.value), str(i.value)):
                        unlabelled.append(ftl_num(i.value))
                return Classes(CLASSIFIED, breaks=[discrete_bound(i.value) for i in items[:-1]],
                               labels=labels, unlabelled=unlabelled)
    except ValueError as e:                        # a NaN class value: nothing to build a table from
        return Classes(VALUE, warnings=[f"the style's classes can't be read ({e})"])
    return Classes(VALUE)


def _categories(entries):
    codes, unlabelled = {}, []
    for value, label in entries:
        text, bare = _labelled(value, label)
        codes[ftl_num(value)] = text
        if bare:
            unlabelled.append(ftl_num(value))
    return Classes(CATEGORICAL, codes=codes, unlabelled=unlabelled) if codes else Classes(VALUE)


def classes_from_style(sld):
    """The classes of a Graph style (SLD): intervals give classes, values give categories, a ramp
    or a style without a ColorMap shows the value."""
    try:
        ctype, entries = sld_colormap(sld)
    except (ValueError, SyntaxError, TypeError) as e:   # no ColorMap, not XML (CSS, MBStyle), no quantity
        return Classes(VALUE, warnings=[f"the style has no colour map to read classes from ({e})"])
    if ctype not in ("values", "intervals"):
        return Classes(VALUE)
    # A transparent entry (opacity 0) is still a class or category of the data: GetFeatureInfo answers
    # for its pixels too, and its bound places the classes around it. Leaving it out shifted every
    # later class onto the wrong values. Only an unlabelled transparent entry that names nothing is
    # left out: a code that would show as itself, or the first interval (values below the table,
    # usually nodata), whose values the template gives the first class anyway.
    def names_nothing(entry):
        return entry[2] == 0 and entry[1] == ftl_num(entry[0])

    if ctype == "values":
        entries = [e for e in entries if not names_nothing(e)]
    else:
        while entries and names_nothing(entries[0]):
            entries = entries[1:]
    warnings = []
    hidden = [label for q, label, opacity in entries if opacity == 0]
    if hidden:
        warnings.append(f"Transparent in the style, still named in the popup: {', '.join(hidden)}")
    unlabelled = [ftl_num(q) for q, label, _opacity in entries if label == ftl_num(q)]
    if ctype == "values":
        return Classes(CATEGORICAL, codes={ftl_num(q): label for q, label, _opacity in entries},
                       warnings=warnings, unlabelled=unlabelled)
    # class i takes values below entry i's quantity; the last quantity only closes the table
    return Classes(CLASSIFIED, breaks=[q for q, _label, _opacity in entries[:-1]],
                   labels=[label for _q, label, _opacity in entries], warnings=warnings, unlabelled=unlabelled)


def raster_info(layer):
    """Nodata, data type, band count and a sampled range of band 1, in the form process-data's
    generator reads (the range is for the preview)."""
    provider = layer.dataProvider()
    nodata = provider.sourceNoDataValue(1) if provider.sourceHasNoDataValue(1) else None
    dtype = provider.dataType(1)
    stats = provider.bandStatistics(1, Qgis.RasterBandStatistic.Min | Qgis.RasterBandStatistic.Max,
                                    QgsRectangle(), 2500)
    has_range = stats.minimumValue <= stats.maximumValue
    return {"nodata": nodata, "type": gdal.GetDataTypeName(int(getattr(dtype, "value", dtype))) or "",
            "bands": layer.bandCount(),
            "min": stats.minimumValue if has_range else None, "max": stats.maximumValue if has_range else None}


def format_value(value, decimals):
    """A pixel value as the template prints it: FreeMarker's ?round (half up, so 2.5 is 3 and -2.5 is
    -2) to the decimals, then ?c (no trailing zeros, no exponent)."""
    scale = 10 ** decimals
    return ftl_num(math.floor(value * scale + 0.5) / scale)


def _nodata(info):
    """The nodata values in `info`: "nodata" is one value (a raster's), a list (a template's) or None."""
    value = info.get("nodata")
    if value is None:
        return []
    return [float(v) for v in value] if isinstance(value, (list, tuple)) else [float(value)]


def examples(settings, classes, info):
    """(choice, value, hidden) triples the preview offers, one per class or category, a sample value,
    and No Data. `value` is what Graph's map shows as Value: the template's pixelValue, a number (Graph
    shows only the name and pixelValue keys of a raster's popup, since May 2026). `hidden` is the
    template's class (the label, or the value with its unit) when it says more: Graph's map doesn't
    show it, batch feature info and PDF reports read it. Mirrors the generated templates; nothing is
    hidden when the style can't give the kind chosen (generate refuses it)."""
    kind = settings.kind or classes.kind
    nodata = _nodata(info)
    if kind == CLASSIFIED and classes.kind == CLASSIFIED:
        shown = [(f"{label} (class)" if _says_no_data(label) else label, sample, label)   # not the nodata one
                 for label, sample in zip(classes.labels, class_samples(classes.breaks, info, settings.decimals))]
    elif kind == CATEGORICAL and classes.kind == CATEGORICAL:
        shown = [(f"{code} · {label}" if label != code else code, code, label if label != code else "")
                 for code, label in classes.codes.items() if float(code) not in nodata]     # nodata codes: No Data
    else:
        lo, hi = info.get("min"), info.get("max")
        sample = (lo + hi) / 2 if lo is not None and hi is not None else 12.345
        unit = settings.unit.strip() if kind == VALUE else ""
        number = format_value(sample, settings.decimals)
        with_unit = f"{number} {unit}" if unit else ""
        shown = [(with_unit or number, number, with_unit)]
    return shown + [("No Data", "No Data", "")]


def class_samples(breaks, info, decimals):
    """For each class (v < breaks[i] is class i, else the last), the number the popup prints for a
    pixel inside it: its range's middle, else a value near a bound, chosen so that the number as
    printed (rounded to the decimals) is still in that class and isn't nodata; "" when there is
    none. The raster's minimum and maximum close the open ends when they are known."""
    lo, hi = info.get("min"), info.get("max")
    nodata = _nodata(info)
    step = 10 ** -decimals
    samples = []
    for i in range(len(breaks) + 1):
        low = breaks[i - 1] if i else (lo if lo is not None and (not breaks or lo < breaks[0]) else None)
        high = breaks[i] if i < len(breaks) else (hi if hi is not None and (not breaks or hi > breaks[-1]) else None)
        candidates = []
        if low is not None and high is not None:
            candidates.append((low + high) / 2)
        if low is not None:
            candidates += [low, low + step, low + 1]
        if high is not None:
            candidates += [high - step, high - 1, high - 10]
        if low is None and high is None:
            candidates += [lo if lo is not None else 0.0, 0.0, 1.0]
        samples.append(next((text for text in (format_value(c, decimals) for c in candidates)
                             if _class_of(float(text), breaks) == i and float(text) not in nodata), ""))
    return samples


def _class_of(value, breaks):
    """The class the template gives a value: the first break above it, else the last class."""
    return next((i for i, bound in enumerate(breaks) if value < bound), len(breaks))


def generate(settings, classes, title, info):
    """(template, warnings) for the generated mode. Raises FtlRefused or ValueError with the
    reason when the generator refuses (it has no template to give)."""
    kind = settings.kind or classes.kind
    if not settings.type_name.strip():
        raise FtlRefused("enter the Type label the popup shows")
    warnings = list(classes.warnings) if kind == classes.kind else []
    if kind == classes.kind and classes.label_warning():
        warnings.append(classes.label_warning())
    first, *more = _nodata(info) or [None]               # the generator reads one from the raster, more as given
    nodata = _generator.resolve_nodata(kind, more, {}, info and dict(info, nodata=first), False, warnings)
    warnings += settings.unkept
    common = dict(title=title, type_name=settings.type_name.strip(), nodata=nodata, band=settings.band,
                  extras=settings.extras)
    if kind == CLASSIFIED:
        if classes.kind != CLASSIFIED or not classes.breaks:
            raise FtlRefused("the style has no classes: choose a style with classes, or show the value")
        ranges = dict(range_key=settings.range_key, ranges=settings.ranges)
        if settings.range_key and len(settings.ranges) != len(classes.labels):
            warnings.append(f"the “{settings.range_key}” row is left out: the current template has a range for "
                            f"{len(settings.ranges)} classes, the style has {len(classes.labels)} classes")
            ranges = {}
        text = _generator.build_classified(breaks=classes.breaks, labels=classes.labels,
                                           decimals=settings.decimals, **ranges, **common)
    elif kind == CATEGORICAL:
        if classes.kind != CATEGORICAL or not classes.codes:
            raise FtlRefused("the style has no categories: choose a style with one colour per value")
        text = _generator.build_categorical(codes=classes.codes, **common)
    else:
        text = _generator.build_value(unit=settings.unit.strip(), decimals=settings.decimals, **common)
    return text, warnings


def template_title(text, fallback=""):
    """The title a template shows: its TITLE parameter (process-data's generator), else its
    "layerName" value when that is plain text, else `fallback`."""
    title = template_params(text).get("TITLE")
    if isinstance(title, str):
        return title
    found = re.search(r'"key"\s*:\s*"layerName"\s*,\s*"value"\s*:\s*"((?:[^"\\]|\\.)*)"', text or "")
    if not found or any(s in found.group(1) for s in FTL_SYNTAX):        # e.g. ${TITLE?json_string}
        return fallback
    return found.group(1)


def settings_from_template(text):
    """(settings, nodata) a template made by process-data's generator was made with: its kind, Type,
    unit, decimals, band, extra rows and nodata values, so Generate gives that template back; None
    for another one. What Generate can't write back is in settings.unkept."""
    params = template_params(text)
    type_name = params.get("TYPE_NAME")
    if not isinstance(type_name, str) or not isinstance(params.get("NODATA"), list):
        return None
    if isinstance(params.get("BREAKS"), list):
        kind = CLASSIFIED
    elif isinstance(params.get("CODES"), dict):
        kind = CATEGORICAL
    elif isinstance(params.get("UNIT"), str):
        kind = VALUE
    else:
        return None
    settings = PopupSettings(GENERATE, kind=kind, type_name=type_name, unit=params.get("UNIT", ""))
    if isinstance(params.get("BAND"), str):
        settings.band = params["BAND"]
    settings.extras, unread = _extra_rows(text)
    if unread:
        settings.unkept.append("The current template has rows after pixelValue that Generate can't read; they "
                               "are left out")
    for what, value in (("Type", type_name), ("unit", settings.unit)):
        if value != value.strip():
            settings.unkept.append(f"the current template's {what} is “{value}”: Generate leaves out the spaces "
                                   "around it")
    ranges = params.get("RANGES")
    if kind == CLASSIFIED and params.get("RANGE_KEY") and isinstance(ranges, list):
        settings.range_key, settings.ranges = params["RANGE_KEY"], [str(r) for r in ranges]
    scale = params.get("DECIMALS")
    if kind != CATEGORICAL and isinstance(scale, float):                    # DECIMALS = 10 ** decimals
        decimals = min(max(round(math.log10(scale)), 0), MAX_DECIMALS) if 0 < scale < math.inf else 3
        settings.decimals = decimals
        if float(10 ** decimals) != scale:
            settings.unkept.append(f"the current template rounds with DECIMALS = {ftl_num(scale)}, which Generate "
                                   f"can't write: it rounds to {decimals} decimals")
    return settings, [n for n in params["NODATA"] if isinstance(n, float)]


_EXTRAS = re.compile(r"</#if>\n((?:,[^\n]*\n)*)\]<#sep>,</#sep>\n</#list>\s*\Z")


def _extra_rows(text):
    """([(key, value)], unread?) of the rows the generator writes after pixelValue (its @@EXTRAS@@:
    one ,{"key":…,"value":…} line each). unread: there are rows, but not as the generator writes them."""
    found = _EXTRAS.search(text)
    if not found or not found.group(1):
        return [], False
    rows = []
    for line in found.group(1).splitlines():
        try:
            row = json.loads(line[1:])
        except ValueError:
            row = None
        if not isinstance(row, dict) or list(row) != ["key", "value"] or \
                not all(isinstance(v, str) for v in row.values()) or \
                line != ",{" + f'"key":{json.dumps(row["key"], ensure_ascii=False)},' \
                f'"value":{json.dumps(row["value"], ensure_ascii=False)}' + "}":
            return [], True
        rows.append((row["key"], row["value"]))
    return rows, False


_ASSIGN = re.compile(r"<#assign\s+([A-Z_]+)\s*=")
_TOKEN = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|(-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)|([\[\]{}:,>]))')
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "f": "\f", "b": "\b", "l": "<", "g": ">", "a": "&"}


def template_params(text):
    """The parameters of a template made by process-data's generator (its <#assign NAME = …> lines
    with a literal: a string, number, list or hash), by name. Other assigns are left out."""
    params = {}
    for found in _ASSIGN.finditer(text or ""):
        try:
            value, end = _literal(text, found.end())
        except ValueError:
            continue
        close = _TOKEN.match(text, end)
        if close and close.group(3) == ">":
            params.setdefault(found.group(1), value)
    return params


def _literal(text, pos):
    """(value, position after it) of the FreeMarker literal at `pos`; ValueError if there is none."""
    token = _TOKEN.match(text, pos)
    if not token:
        raise ValueError(pos)
    string, number, mark = token.groups()
    if string is not None:
        return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), string, flags=re.S), token.end()
    if number is not None:
        return float(number), token.end()
    if mark not in "[{":
        raise ValueError(pos)
    closing, items, pos = "]" if mark == "[" else "}", [], token.end()
    while True:
        token = _TOKEN.match(text, pos)
        if token and token.group(3) == closing:
            return (items if mark == "[" else dict(items)), token.end()
        if items:
            if not token or token.group(3) != ",":
                raise ValueError(pos)
            pos = token.end()
        value, pos = _literal(text, pos)
        if mark == "{":
            colon = _TOKEN.match(text, pos)
            if not colon or colon.group(3) != ":":
                raise ValueError(pos)
            item, pos = _literal(text, colon.end())
            value = (value, item)
        items.append(value)


@dataclass
class TemplateDiff:
    """What replacing one template with another changes: line counts and the changed places, each
    a list of rows (mark, old line number, new line number, text); mark is " ", "-" or "+"."""
    added: int = 0
    removed: int = 0
    hunks: list = field(default_factory=list)

    @property
    def changed(self):
        return bool(self.added or self.removed)


def template_diff(old, new, context=2):
    """The changes from `old` to `new`, line by line, with `context` unchanged lines around each
    place (context=None: the whole template as one place)."""
    a, b = (old or "").splitlines(), (new or "").splitlines()
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    groups = [matcher.get_opcodes()] if context is None else list(matcher.get_grouped_opcodes(context))
    diff = TemplateDiff()
    for group in groups:
        rows = []
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                rows += [(" ", i + 1, j1 + k + 1, a[i]) for k, i in enumerate(range(i1, i2))]
                continue
            rows += [("-", i + 1, None, a[i]) for i in range(i1, i2)]
            rows += [("+", None, j + 1, b[j]) for j in range(j1, j2)]
            diff.removed += i2 - i1
            diff.added += j2 - j1
        if context is None or any(mark != " " for mark, *_ in rows):
            diff.hunks.append(rows)
    return diff


def check(text):
    """The template's problems and notes, as Checks (code "popup"). What the layer's use cases
    allow is rules.use_case_problems'."""
    if not text.strip():
        return []
    found = []

    def add(level, message):
        found.append(Check(level, f"Popup template: {message}", "popup"))

    size = len(text.encode("utf-8"))
    if size > MAX_BYTES:
        add("error", f"{size:,} bytes; the server accepts up to {MAX_BYTES:,}")
    s = static_checks(text)
    if s["no_esc"]:
        add("error", "?no_esc breaks the JSON popup; use <#ftl output_format=\"JSON\"> and ?json_string")
    if s["hash_comment_in_literal"]:
        add("error", "a # comment inside a row list; FreeMarker comments are <#-- -->")
    for issue in s["class_table"]:
        add("error", f"class table: {issue}")
    if not s["json_header"]:
        add("warning", "line 1 isn't <#ftl output_format=\"JSON\">, so text with quotes can break the popup")
    if not s["multi_feature_sep"]:
        add("warning", "no separator between features (<#sep>), so two hits at once give invalid JSON")
    return found
