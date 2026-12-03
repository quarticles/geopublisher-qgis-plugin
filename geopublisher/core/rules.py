"""Publishing rules that mirror what Graph's GeoPublisher enforces.

Sources (graph repo, read-only reference):
- layer name: backend/geopublisher/geopublisher.go (layerNameRe, maxLayerNameLength)
- name/title from file name: frontend LayerName.fromFileBase / LayerTitle.fromFileBase
- keywords: what Graph's web app does with each one (see USE_CASES); Graph's own form lists them
  raw (frontend geopublisher.constants.ts)
- target table: backend/geopublisher/vector.go (deriveVectorTargetTable)
- target table Graph's import accepts: airflow-dags repo, dag_import_vector_to_postgis.py
  (_IDENT_RE in validate_conf; PostgreSQL's 63-byte identifier limit). Graph doesn't check it
  before starting the import, so a refused table only shows as "import job failed".
- layer status: frontend PublishedLayer.statusLabelOf / statusRank
"""

import re
from dataclasses import dataclass

MAX_NAME_LENGTH = 63
MAX_TABLE_LENGTH = 63

_TABLE_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")

GEOTIFF = "GeoTIFF"      # the keyword Graph's map checks before asking for a layer's popup template
RASTER, VECTOR = "raster", "vector"
MAP, LOOKUP, ENRICHMENT, PDF = "Map", "Point hazard lookup", "Points enrichment", "PDF report"


@dataclass(frozen=True)
class UseCase:
    """A keyword Graph reads, said as what it does in Graph's web app. `keyword` is sent exactly as
    written (Graph's frontend compares with exact case); `short` names it on a chip."""
    keyword: str
    label: str
    help: str
    kinds: tuple
    group: str
    short: str
    needs: str = ""                   # what the layer needs for it to work, said to people
    needs_template: bool = False      # read from the layer's map popup template (JSON rows)


# What Graph does with each keyword: graph repo, frontend map.component.ts (point, selection:feature),
# point-risk-data.component.ts (hazardlookup), points enrichment (enrichment) and backend
# reports/renderer_point_risk.go (pdf:…). `GeoTIFF` isn't offered: the map popup decides it.
# `features` and `selection` (nothing in Graph reads them) and `portfolio` (Graph's own portfolio
# layer) aren't offered either; a layer that has them keeps them. The PDF sections are in the order
# Graph picks one when a layer has several.
_TEMPLATE = "A map popup template (JSON rows)"
_PDF_NEEDS = "Show in the point hazard lookup, and a map popup template"
USE_CASES = (
    UseCase("point", "Clickable points when zoomed in",
            "From zoom level 15 the web map draws the features as points you can click, instead of an image.",
            (VECTOR,), MAP, "Clickable points", needs="A vector layer"),
    UseCase("selection:feature", "Select portfolio sites by clicking a shape",
            "Clicking one of the layer's shapes on the map selects the portfolio sites inside it.",
            (VECTOR,), MAP, "Shape selection",
            needs="Polygons, and no map popup (the server refuses the template)"),
    UseCase("hazardlookup", "Show in the point hazard lookup",
            "The layer is listed in the Point hazard lookup, which shows its value at a chosen point and "
            "makes the PDF report.",
            (RASTER, VECTOR), LOOKUP, "Point hazard lookup", needs=_TEMPLATE, needs_template=True),
    UseCase("enrichment", "Add as a column in points enrichment",
            "The layer's value at each portfolio site becomes a column in Points enrichment "
            "(data table, charts, site coverage).",
            (RASTER, VECTOR), ENRICHMENT, "Points enrichment", needs=_TEMPLATE, needs_template=True),
    UseCase("pdf:hazardlookup:global:risk", "Global risk score",
            "A row in the report's Global Risk Score Layers table and the Hazard Overview chart (0–10).",
            (RASTER, VECTOR), PDF, "PDF: Global risk score", needs=_PDF_NEEDS, needs_template=True),
    UseCase("pdf:hazardlookup:global:additional", "Global additional",
            "A row in the report's Global Additional Layers table.",
            (RASTER, VECTOR), PDF, "PDF: Global additional", needs=_PDF_NEEDS, needs_template=True),
    UseCase("pdf:hazardlookup:local", "Local",
            "A row in the report's Local Layers table.",
            (RASTER, VECTOR), PDF, "PDF: Local", needs=_PDF_NEEDS, needs_template=True),
)
USE_CASE = {u.keyword: u for u in USE_CASES}
GROUPS = tuple(dict.fromkeys(u.group for u in USE_CASES))
PDF_SECTIONS = tuple(u.keyword for u in USE_CASES if u.group == PDF)
GROUP_HELP = {
    MAP: "How the layer behaves on the web map.",
    LOOKUP: "Read the layer's value at a point someone picks.",
    ENRICHMENT: "Add the layer's value to every portfolio site.",
    PDF: "Where the layer goes in the point hazard lookup's PDF report.",
}
POPUP_NAME = "Map popup"         # GeoTIFF, as people see it
PDF_NOTE = "Sections appear only for users whose role has the v2 report; rows are sorted by layer name."
KEYWORD_NAMES = tuple(USE_CASE)


def ordered_keywords(keywords):
    """The use cases in the table's order, then the layer's other keywords as they were. Graph keeps
    keywords that aren't use cases, so the plugin must not drop them."""
    keywords = [k for k in dict.fromkeys(keywords or []) if k]
    return [k for k in KEYWORD_NAMES if k in keywords] + [k for k in keywords if k not in USE_CASE]


def other_keywords(keywords):
    """The layer's keywords the picker doesn't offer (GeoTIFF, hidden or unknown ones), as they were."""
    return [k for k in ordered_keywords(keywords) if k not in USE_CASE]


def short_label(keyword):
    """What people see for a keyword: its use case's short name; GeoTIFF is the map popup; any
    other keyword as it is (it has no name)."""
    use_case = USE_CASE.get(keyword)
    return use_case.short if use_case else POPUP_NAME if keyword == GEOTIFF else keyword


def pdf_section(keywords):
    """The PDF report section Graph puts the layer in: the first of PDF_SECTIONS it has, or ""."""
    return next((k for k in PDF_SECTIONS if k in keywords), "")


def with_pdf_section(keywords, section):
    """The keywords with one PDF section (or none); a section needs the point hazard lookup."""
    kept = [k for k in keywords if k not in PDF_SECTIONS]
    return ordered_keywords(kept + (["hazardlookup", section] if section else []))


def with_popup_keyword(keywords, has_template):
    """GeoTIFF exactly when the layer has a map popup template: Graph's map only shows a template on
    GeoTIFF layers, and showing one where there is none breaks the popup."""
    kept = [k for k in ordered_keywords(keywords) if k != GEOTIFF]
    return kept + [GEOTIFF] if has_template else kept


def _names(keywords):
    return ", ".join(USE_CASE[k].label for k in keywords)


def template_conflicts(keywords):
    """Why a layer with these keywords can't have a map popup template."""
    if "selection:feature" in keywords:
        return [f"{_names(['selection:feature'])} can't go with a map popup: the server refuses the template, "
                "because selecting needs the web map's own popup. Choose one."]
    return []


def use_case_problems(keywords, kind, has_template):
    """[(level, text)]: what's wrong with these use cases on a layer of this kind. has_template:
    whether the layer has a map popup template (None: can't tell, so nothing is said about it)."""
    found = [("error", text) for text in template_conflicts(keywords)] if has_template else []
    sections = [k for k in PDF_SECTIONS if k in keywords]
    if len(sections) > 1:
        found.append(("error", f"the layer is in more than one PDF report section ({_names(sections)}); "
                               f"the server only uses {USE_CASE[sections[0]].label}. Choose one."))
    needing = [k for k in KEYWORD_NAMES if k in keywords and USE_CASE[k].needs_template]
    if needing and has_template is False:
        where = ("Add one under Map popup." if kind == RASTER
                 else "GeoPublisher adds map popups to rasters only.")
        names = [USE_CASE[k].short for k in needing]
        names = " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
        found.append(("warning", f"{names} read{'s' if len(needing) == 1 else ''} the layer's map popup "
                                 f"template; without one the web map shows Error instead of the value. {where}"))
    if kind == RASTER:
        found += [("warning", f"{_names([k])} has no effect on a raster.")
                  for k in KEYWORD_NAMES if k in keywords and RASTER not in USE_CASE[k].kinds]
    return found


def name_from_text(text, workspace=""):
    """Suggest a valid layer name: lowercase, every run of other characters becomes '-'. With a
    workspace (a vector), short enough for its default table <workspace>_<name> to fit too, unless
    the workspace leaves no room for any name (then only a Target Table can fit). A long name is
    cut where a word ends, when there's one to cut at."""
    name = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    room = MAX_NAME_LENGTH
    table_room = MAX_TABLE_LENGTH - len(table_name(workspace, "")) - 1 if workspace else room
    if table_room >= 1:
        room = min(room, table_room)
    if len(name) > room:
        head = name[:room + 1]
        name = head[:head.rindex("-")] if "-" in head else name[:room]
    return name.rstrip("-")


def title_from_text(text):
    """Suggest a title: '_' and '-' become spaces, then Title Case."""
    words = re.sub(r"[_\-]+", " ", text or "").split()
    return " ".join(w[:1].upper() + w[1:] for w in words)


def name_error(name):
    """Return a user-facing message when the name is not accepted by Graph, else None."""
    if not name:
        return "Enter a name."
    if len(name) > MAX_NAME_LENGTH:
        return f"Use at most {MAX_NAME_LENGTH} characters."
    if not _NAME_RE.match(name):
        return "Use lowercase letters, digits and '-' only, starting and ending with a letter or digit."
    return None


def table_name(workspace, name, override=""):
    """The PostGIS table Graph imports a vector into (deriveVectorTargetTable): the override or
    <workspace>_<name>, lowercase, every run of characters other than a-z, 0-9 and '_' made '_'."""
    table = (override or "").strip() or f"{workspace}_{name}"
    return re.sub(r"[^a-z0-9_]+", "_", table.lower()).strip("_")


def table_error(table):
    """Return a user-facing message when Graph's import would refuse the table, else None."""
    if not table:
        return "The server can't make a table name from this: use letters, digits or '_'."
    if len(table) > MAX_TABLE_LENGTH:
        return (f"The table name {table} has {len(table)} characters; "
                f"the server's import allows at most {MAX_TABLE_LENGTH}.")
    if not _TABLE_RE.match(table):
        return f"The table name {table} must start with a letter or '_' and use only a-z, 0-9 and '_'."
    return None


def short_name(name):
    """'WS:layer' -> 'layer' (Graph lists layers with or without the workspace prefix)."""
    return name.split(":", 1)[1] if ":" in name else name


STATUSES = ("Ready", "Pending", "Failed", "Unknown")   # also the sort order, Ready first


def waiting_reason(status):
    """Why a layer that isn't Ready yet is waiting, as Graph reports it (the message of a condition
    that isn't met, such as a missing dependency), or ""."""
    for condition in (status or {}).get("conditions") or []:
        if condition.get("status") == "False" and (condition.get("message") or "").strip():
            return condition["message"].strip()
    return ""


def layer_status(status):
    """(label, reason) of a published layer from Graph's status object.

    A Failed=True condition wins over `ready` (a failed layer also reports ready=false);
    no status at all is Unknown. The reason is the failed condition's message, if any.
    """
    if not status:
        return "Unknown", ""
    for condition in status.get("conditions") or []:
        if condition.get("type") == "Failed" and condition.get("status") == "True":
            return "Failed", (condition.get("message") or "").strip()
    return ("Ready" if status.get("ready") else "Pending"), ""
