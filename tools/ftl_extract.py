"""Take only the definitions the plugin uses from process-data's FTL modules.

process-data's ftl_templates.py and ftl_validator.py also hold code the plugin never runs and that
can't be in a QGIS plugin: reading rasters with `gdalinfo`, rendering with GeoServer's engine (Java
or Docker, jars downloaded into ~/.cache), reading CRs with PyYAML. The plugin gets the names in
TAKE and whatever they use from the same module (functions, classes, constants, imports), each
copied line for line from process-data, in process-data's order. A class named as "Class.method"
keeps its own lines (docstring, class attributes) and only those methods, plus the methods they
call on self.

Imports in SWAP are replaced by the plugin's own module with the same interface: the plugin reads XML
with core/xml_safe.py, never xml.etree (plugins.qgis.org blocks a version that imports it), so the
copied code's `ET.fromstring(...)` stays as process-data wrote it.

    python3 tools/ftl_extract.py <ftl_templates.py> <commit> > geopublisher/core/ftl/ftl_templates.py

tools/sync_process_data_ftl.sh runs it for both files; tests/test_ftl_trim.py checks the copies.
"""

import ast
import sys
import textwrap

# What the plugin and its tests import or call (core/popup.py, ui/popup_template.py, tests/test_ftl.py;
# check_layer: the refusals tests/test_ftl.py checks).
TAKE = {
    "ftl_templates.py": (
        "ASSETS", "GENERATED_MARKERS", "FtlRefused", "classes_from_sld", "codes_from_sld", "ftl_num",
        "sld_colormap", "GenerateFtlTemplates.resolve_nodata", "GenerateFtlTemplates.build_classified",
        "GenerateFtlTemplates.build_categorical", "GenerateFtlTemplates.build_value",
        "GenerateFtlTemplates.check_layer",
    ),
    "ftl_validator.py": ("static_checks", "strict_json"),
}
SWAP = {"import xml.etree.ElementTree as ET": "from .. import xml_safe as ET"}


def _bound(node):
    """The module-level names a statement defines."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {(a.asname or a.name).split(".")[0] for a in node.names}
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
    return set()


def _used(node):
    """(names read, methods called on self) inside a statement."""
    names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    names |= {n.value.id for n in ast.walk(node)
              if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    on_self = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)
               and isinstance(n.value, ast.Name) and n.value.id == "self"}
    return names, on_self


def _start(source_lines, node):
    """Index of the statement's first line: its decorators and the comment lines right above it."""
    start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])]) - 1
    while start > 0 and source_lines[start - 1].lstrip().startswith("#"):
        start -= 1
    return start


def _lines(source_lines, node):
    """The statement's lines as written, with its decorators and the comment lines right above it."""
    return source_lines[_start(source_lines, node):node.end_lineno]


def extract(source, wanted, origin):
    """The trimmed module: a header naming `origin` and the names taken, the imports the kept code
    uses, then the kept definitions as process-data writes them."""
    tree = ast.parse(source)
    lines = source.splitlines()
    body = [n for n in tree.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    defined = {name: node for node in body if not isinstance(node, (ast.Import, ast.ImportFrom))
               for name in _bound(node)}
    imports = {name: node for node in body if isinstance(node, (ast.Import, ast.ImportFrom))
               for name in _bound(node)}

    partial = {}                       # class name -> methods kept
    todo = []
    for item in wanted:
        cls, _, method = item.partition(".")
        if cls not in defined:
            raise KeyError(f"{origin}: no {cls}")
        if method:
            partial.setdefault(cls, set()).add(method)
        todo.append(cls)
    kept, used_imports = set(), set()
    done_methods = {}
    while todo:
        name = todo.pop()
        node = defined.get(name)
        if node is None:
            if name in imports:
                used_imports.add(name)
            continue
        kept.add(name)
        parts = [node]
        if isinstance(node, ast.ClassDef) and name in partial:
            methods = {m.name: m for m in node.body if isinstance(m, ast.FunctionDef)}
            parts = [s for s in node.body if not isinstance(s, ast.FunctionDef)] + node.bases + node.decorator_list
            want = set(partial[name])
            seen = done_methods.setdefault(name, set())
            while want - seen:
                m = (want - seen).pop()
                if m not in methods:
                    raise KeyError(f"{origin}: no {name}.{m}")
                seen.add(m)
                names, on_self = _used(methods[m])
                want |= on_self & set(methods)
                todo.extend(n for n in names if n not in kept and n != name)
            partial[name] = seen
        for part in parts:
            names, _ = _used(part)
            todo.extend(n for n in names if n not in kept and n != name)

    header = (f"From process-data {origin}, trimmed by tools/ftl_extract.py to what the plugin uses: "
              f"{', '.join(wanted)}, and what those use. Don't edit: change process-data and sync again "
              "(tools/sync_process_data_ftl.sh).")
    out = ['"""' + "\n".join(textwrap.wrap(header, 100)), '"""', ""]
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            aliases = [a for a in node.names if (a.asname or a.name).split(".")[0] in used_imports]
            if aliases:
                clone = type(node)(**{**{f: getattr(node, f) for f in node._fields}, "names": aliases})
                text = ast.unparse(clone)
                out.append(SWAP.get(text, text))
    previous = None                    # index after the last line copied
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) or not (_bound(node) & kept):
            continue
        start = _start(lines, node)
        gap = lines[previous:start] if previous is not None else []
        # As far apart as in process-data when only blank lines separate them there, else two.
        out += gap if previous is not None and all(not line.strip() for line in gap) else ["", ""]
        if isinstance(node, ast.ClassDef) and node.name in partial:
            first = next(s for s in node.body if isinstance(s, ast.FunctionDef))
            head = lines[start:_start(lines, first)]   # class line, docstring, class attributes
            while head and not head[-1].strip():
                head.pop()
            out += head
            for m in node.body:
                if isinstance(m, ast.FunctionDef) and m.name in partial[node.name]:
                    out += [""] + _lines(lines, m)
        else:
            out += _lines(lines, node)
        previous = node.end_lineno
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    path, origin = sys.argv[1], sys.argv[2]
    with open(path, encoding="utf-8") as fh:
        sys.stdout.write(extract(fh.read(), TAKE[path.replace("\\", "/").rsplit("/", 1)[-1]], origin))
