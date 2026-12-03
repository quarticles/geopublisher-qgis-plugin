"""From process-data 7e010ea (2026-11-10) src/methods/ftl_templates.py, trimmed by tools/ftl_extract.py
to what the plugin uses: ASSETS, GENERATED_MARKERS, FtlRefused, classes_from_sld, codes_from_sld,
ftl_num, sld_colormap, GenerateFtlTemplates.resolve_nodata, GenerateFtlTemplates.build_classified,
GenerateFtlTemplates.build_categorical, GenerateFtlTemplates.build_value,
GenerateFtlTemplates.check_layer, and what those use. Don't edit: change process-data and sync again
(tools/sync_process_data_ftl.sh).
"""

import json
import math
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional


ASSETS = Path(__file__).resolve().parent / "ftl_assets"
GENERATED_MARKERS = ("run_generate_ftl.py", "geoserver-ftl/scripts/gen_ftl.py")
CONTRACT_KEYS = ("layerName", "name", "class", "pixelValue", "intensity")
# FreeMarker syntax that must never reach the template through user text (interpolations, directives, macros,
# in both the angle and square bracket syntaxes).
FTL_SYNTAX = ("${", "#{", "<#", "</#", "<@", "</@", "[#", "[/#", "[@", "[/@")


class FtlRefused(Exception):
    """A contract problem a person has to decide (title mismatch, selection layer, nodata disagreement...)."""


# --------------------------------------------------------------------------- FTL literals
def ftl_str(value: Any) -> str:
    """Return a FreeMarker string literal, escaping quotes, backslashes and interpolation starts."""
    s = str(value)
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("${", "$\\{").replace("#{", "#\\{")
    return f'"{s}"'


def ftl_num(value: Any) -> str:
    """Return a FreeMarker number literal (no exponent notation, which FreeMarker rejects)."""
    v = float(value)
    if math.isnan(v) or math.isinf(v):
        raise ValueError("NaN/Inf are handled with ?is_nan/?is_infinite, not listed as numbers")
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    # The shortest repr, written out without an exponent. FreeMarker compares a pixel (a Java Double, whose
    # toString() is that same shortest repr) with this literal as BigDecimals, so it must not carry the binary
    # expansion (e.g. -3.4028234663852886e38 must stay -340282346638528860000..., not -3402823466385288598...).
    s = format(Decimal(repr(v)), "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def ftl_assign(name: str, value: Any) -> str:
    """Return an <#assign> line for a string, number, list or hash."""
    if isinstance(value, list):
        if value and isinstance(value[0], dict):
            rows = ",\n  ".join(
                "{" + ", ".join(f"{ftl_str(k)}:{ftl_str(v)}" for k, v in d.items()) + "}" for d in value
            )
            return f"<#assign {name} = [\n  {rows}\n]>"
        items = ", ".join(ftl_str(x) if isinstance(x, str) else ftl_num(x) for x in value)
        return f"<#assign {name} = [{items}]>"
    if isinstance(value, dict):
        rows = ",\n  ".join(f"{ftl_str(k)}: {ftl_str(v)}" for k, v in value.items())
        return f"<#assign {name} = {{\n  {rows}\n}}>"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"<#assign {name} = {ftl_num(value)}>"
    return f"<#assign {name} = {ftl_str(value)}>"


def render(asset: str, params: dict, extras: Optional[list] = None) -> str:
    """Fill an asset template's @@PARAMS@@ and @@EXTRAS@@ blocks."""
    text = (ASSETS / asset).read_text(encoding="utf-8")
    text = text.replace("@@PARAMS@@", "\n".join(ftl_assign(k, v) for k, v in params.items()))
    rows = ""
    for key, value in extras or []:
        key, value = str(key), str(value)
        if key in CONTRACT_KEYS:
            raise FtlRefused(f"extra row {key!r} would duplicate a contract key")
        if any(s in key or s in value for s in FTL_SYNTAX):
            raise FtlRefused(f"extra row {key!r} must be static text (no FreeMarker syntax such as ${{...}} or <#...>)")
        row = f'{{"key":{json.dumps(key, ensure_ascii=False)},"value":{json.dumps(value, ensure_ascii=False)}}}'
        rows += f",{row}\n"
    return text.replace("@@EXTRAS@@", rows)


def sld_colormap(sld_text: str) -> tuple[str, list]:
    """Return (type, [(quantity, label, opacity)]) of the first ColorMap in an SLD."""
    root = ET.fromstring(sld_text)
    cmap = next((el for el in root.iter() if el.tag.split("}")[-1] == "ColorMap"), None)
    if cmap is None:
        raise ValueError("no ColorMap in the SLD (CSS/MBStyle styles: pass tiers or codes instead)")
    entries = []
    for el in cmap:
        if el.tag.split("}")[-1] == "ColorMapEntry":
            q = float(el.get("quantity"))
            entries.append((q, el.get("label") or ftl_num(q), float(el.get("opacity", "1"))))
    entries.sort(key=lambda e: e[0])
    return (cmap.get("type") or "ramp").lower(), entries


def classes_from_sld(sld_text: str, warnings: list) -> tuple[list, list, list]:
    """Breaks/labels/ranges from an SLD ColorMap of type intervals (or ramp)."""
    ctype, entries = sld_colormap(sld_text)
    if ctype == "values":
        raise FtlRefused("the SLD ColorMap is type=values (categorical codes): use the categorical template")
    shown = [e for e in entries if e[2] > 0]
    hidden = [e[0] for e in entries if e[2] == 0]
    if hidden:
        warnings.append(f"the SLD hides quantities {hidden} (opacity 0): if these are nodata, pass them as nodata")
    labels = [e[1] for e in shown]
    if ctype == "intervals":  # class i = [q[i-1], q[i]); the last quantity only closes the table
        breaks = [e[0] for e in shown[:-1]]
    else:
        breaks = [e[0] for e in shown[1:]]
        warnings.append("the SLD ColorMap is a ramp: classes are [stop_i, stop_i+1), labels from the stops")
    return breaks, labels, labels[:]


def codes_from_sld(sld_text: str, warnings: list) -> dict:
    """Codes and labels from an SLD ColorMap (type=values expected)."""
    ctype, entries = sld_colormap(sld_text)
    if ctype != "values":
        warnings.append(f"the SLD ColorMap type is {ctype}; treating each entry quantity as a code")
    hidden = [q for q, _, op in entries if op == 0]
    if hidden:
        warnings.append(f"the SLD hides codes {hidden} (opacity 0): if these are nodata, pass them as nodata")
    return {ftl_num(q): label for q, label, op in entries if op > 0}


def _check_label(what: str, label: Any) -> str:
    """User text that becomes a row key: a string, not a contract key, no FreeMarker syntax."""
    label = str(label)
    if label in CONTRACT_KEYS:
        raise FtlRefused(f"{what} {label!r} would duplicate a contract key ({', '.join(CONTRACT_KEYS)})")
    return label


def _finite(values: list, source: str, warnings: list) -> list:
    """Drop NaN/Inf nodata values: the templates always treat them as nodata already."""
    out = []
    for v in values:
        v = float(v)
        if math.isnan(v) or math.isinf(v):
            warnings.append(f"{source} nodata {v} is always treated as nodata (?is_nan/?is_infinite); not listed")
        else:
            out.append(v)
    return out


class GenerateFtlTemplates:
    """Build GetFeatureInfo templates for classified, categorical and continuous rasters, and for vectors."""

    # ----------------------------------------------------------------------- checks shared by all kinds
    def check_layer(self, title: Optional[str], cr: dict, kind: str) -> str:
        """Return the title to use, or refuse on a contract problem."""
        keywords = [k.lower() for k in cr.get("keywords", [])]
        final = title or cr.get("title")
        final = str(final) if final is not None else None  # a numeric YAML title is still text
        if not final:
            raise FtlRefused("no title: layerName must equal the CR spec.title exactly")
        if title and cr.get("title") is not None and str(title) != str(cr["title"]):
            raise FtlRefused(
                f"title {title!r} != CR title {cr['title']!r}; batchfeatureinfo/PDF would answer 'No Data'"
            )
        if "selection:feature" in keywords:
            raise FtlRefused(
                "the layer has the selection:feature keyword: selection needs GeoServer's default GeoJSON, so it "
                "must not get a key/value template. Remove the keyword (if selection isn't needed) "
                "or skip the template."
            )
        if kind != "vector" and cr.get("kind") == "FeatureType":
            raise FtlRefused("the CR is a FeatureType: use the vector template")
        return final

    def resolve_nodata(
        self, kind: str, nodata: list, cr: dict, raster: Optional[dict], accept_mismatch: bool, warnings: list
    ) -> list:
        """Union of explicit, raster and CR nodata values (NaN is always implicit)."""
        values = _finite(nodata, "given", warnings)
        cr_nd = _finite(cr.get("nullValues", []), "CR", [])
        if raster:
            if raster["bands"] > 1:
                warnings.append(f"the raster has {raster['bands']} bands; the template reads one band only")
            gnd = raster["nodata"]
            if gnd is None:
                warnings.append("the raster declares no nodata: confirm with the data owner what marks 'no data'")
            elif not (math.isnan(gnd) or math.isinf(gnd)):
                if cr_nd and gnd not in cr_nd and not accept_mismatch:
                    raise FtlRefused(f"raster nodata {gnd} != CR nullValues {cr_nd}: fix the CR first")
                values.append(float(gnd))
                if not cr_nd and cr:
                    warnings.append(f"the CR declares no nullValues; add [{ftl_num(gnd)}] so GeoServer agrees")
                if gnd == 0 and kind == "classified":
                    warnings.append("nodata is 0 on a classified raster: confirm 0 is never a real value")
            if (raster.get("type") or "").lower().startswith(("byte", "int", "uint")) and kind == "classified":
                warnings.append(
                    f"band type {raster['type']} is integer: if values are codes, use the categorical template"
                )
        values += [v for v in cr_nd if v not in values]
        if not values and not raster:
            warnings.append("no nodata given: only NaN/Inf count as nodata (prefer reading it from the raster)")
        return sorted(set(values))

    # ----------------------------------------------------------------------- builders
    def build_classified(
        self,
        title: str,
        type_name: str,
        breaks: list,
        labels: list,
        nodata: list,
        band: str = "GRAY_INDEX",
        decimals: int = 3,
        range_key: str = "",
        ranges: Optional[list] = None,
        extras: Optional[list] = None,
    ) -> str:
        """Classified raster: v < breaks[i] -> labels[i], else the last label."""
        if len(labels) != len(breaks) + 1:
            raise ValueError(f"{len(labels)} labels need {len(labels) - 1} breaks, got {len(breaks)}")
        if any(b2 <= b1 for b1, b2 in zip(breaks, breaks[1:])):
            raise ValueError(f"breaks must be strictly ascending: {breaks}")
        ranges = [str(r) for r in ranges or []]
        if range_key and (len(ranges) != len(labels) or not all(ranges)):
            raise ValueError("range_key needs one range per class")
        if range_key:
            range_key = _check_label("range key", range_key)
        params = {
            "TITLE": str(title),
            "TYPE_NAME": str(type_name),
            "BAND": band,
            "NODATA": nodata,
            "DECIMALS": 10**decimals,
            "BREAKS": breaks,
            "LABELS": [str(label) for label in labels],
            "RANGE_KEY": range_key,
            "RANGES": ranges if range_key else [""] * len(labels),
        }
        return render("raster_classified.ftl", params, extras)

    def build_categorical(
        self,
        title: str,
        type_name: str,
        codes: dict,
        nodata: list,
        band: str = "GRAY_INDEX",
        extras: Optional[list] = None,
    ) -> str:
        """Categorical raster: code -> label; unknown codes are reported, never thrown."""
        codes = {str(k): str(v) for k, v in codes.items() if k not in {ftl_num(n) for n in nodata}}
        params = {
            "TITLE": str(title),
            "TYPE_NAME": str(type_name),
            "BAND": band,
            "NODATA": nodata,
            "DECIMALS": 1,
            "CODES": codes,
        }
        return render("raster_categorical.ftl", params, extras)

    def build_value(
        self,
        title: str,
        type_name: str,
        nodata: list,
        unit: str = "",
        band: str = "GRAY_INDEX",
        decimals: int = 3,
        extras: Optional[list] = None,
    ) -> str:
        """Continuous raster: the value with a unit in `class`, a plain number in `pixelValue`."""
        params = {
            "TITLE": str(title),
            "TYPE_NAME": str(type_name),
            "BAND": band,
            "NODATA": nodata,
            "DECIMALS": 10**decimals,
            "UNIT": str(unit),
        }
        return render("raster_value.ftl", params, extras)
