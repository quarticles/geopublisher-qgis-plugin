"""From process-data 7e010ea (2026-11-10) src/methods/ftl_validator.py, trimmed by tools/ftl_extract.py
to what the plugin uses: static_checks, strict_json, and what those use. Don't edit: change process-
data and sync again (tools/sync_process_data_ftl.sh).
"""

import json
import re


def strict_json(s):
    def bad(c):
        raise ValueError(f"non-JSON constant {c}")

    return json.loads(s, parse_constant=bad)


def static_checks(text):
    s = {
        "js_string": "?js_string" in text,
        "json_header": bool(re.match(r'\s*<#ftl[^>]*output_format\s*=\s*"JSON"', text)),
        "no_esc": "?no_esc" in text,
        "multi_feature_sep": bool(re.search(r"<#sep>|_has_next|\?has_next|<#items", text)),
        "get_result_fallback": bool(re.search(r"</#list>\s*<#return", text)),
        "hash_comment_in_literal": bool(re.search(r"\[\s*\{[^\]]*?\n\s*#[^\n]*\n", text)),
    }
    lows = [float(x) for x in re.findall(r'"Lower_Limit"\s*:\s*(-?[\d.]+)', text)]
    ups = [float(x) for x in re.findall(r'"Upper_Limit"\s*:\s*(-?[\d.]+)', text)]
    issues = []
    pairs = list(zip(lows, ups))
    for i, (lo, up) in enumerate(pairs):
        if lo != -9999 and up != -9999 and up <= lo:
            issues.append(f"class {i + 1}: upper {up:g} <= lower {lo:g}")
        if i + 1 < len(pairs):
            nlo = pairs[i + 1][0]
            if up != -9999 and nlo != -9999:
                if nlo > up:
                    issues.append(f"gap between class {i + 1} and {i + 2}: [{up:g}, {nlo:g})")
                elif nlo < up:
                    issues.append(f"overlap class {i + 1}/{i + 2}: next lower {nlo:g} < upper {up:g}")
    s["class_table"] = issues
    return s
