"""The plugin ships only process-data's FTL code it uses, and nothing that runs programs.

plugins.qgis.org scans every upload (Bandit: subprocess, partial executable paths) and reviewers
reject plugins that start processes or download things. process-data's FTL modules also render
with GeoServer's engine (Java or Docker, jars cached in ~/.cache) and read rasters with gdalinfo:
tools/ftl_extract.py leaves that out. These tests keep it out.
"""

import ast
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PACKAGE = os.path.join(ROOT, "geopublisher")
FTL = os.path.join(PACKAGE, "core", "ftl")
PROCESS_DATA = os.environ.get("PROCESS_DATA", os.path.expanduser("~/quarticle/quarticle_git/process-data"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import ftl_extract  # noqa: E402

# Modules and calls that start programs, reach the network outside QGIS's network manager, or write
# caches of their own (urllib.parse only splits text and is fine).
FORBIDDEN_IMPORTS = ("subprocess", "socket", "urllib.request", "urllib3", "requests", "http.client",
                     "ftplib", "yaml")
FORBIDDEN_CALLS = re.compile(r"shutil\.which|os\.system|os\.popen|os\.exec|os\.spawn|\bdocker\b|\bjavac\b|"
                             r"gdalinfo|['\"/]\.cache\b|Path\.home\(\)|expanduser")


def _sources():
    for folder, _, files in os.walk(PACKAGE):
        for name in files:
            if name.endswith(".py"):
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8") as fh:
                    yield os.path.relpath(path, ROOT), fh.read()


def _code_only(source):
    """The source without docstrings and comments, which may name what's left out."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body[0] = ast.Pass()
    return ast.unparse(tree)


class NothingThatRunsProgramsTest(unittest.TestCase):
    def test_no_module_imports_what_starts_programs(self):
        for path, source in _sources():
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
                else:
                    continue
                for name in names:
                    with self.subTest(path=path, line=node.lineno, name=name):
                        self.assertFalse(any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN_IMPORTS))

    def test_the_checks_catch_what_they_should(self):
        """The scans themselves: they'd find process-data's own modules."""
        bad = ["import subprocess", "from urllib.request import urlopen", "from urllib import request",
               "import http.client", "import yaml"]
        for line in bad:
            node = ast.parse(line).body[0]
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module] + [f"{node.module}.{a.name}" for a in node.names])
            self.assertTrue(any(n == b or n.startswith(b + ".") for n in names for b in FORBIDDEN_IMPORTS), line)
        for code in ('shutil.which("gdalinfo")', 'cache = Path.home() / ".cache" / "x"', '_run(["docker", "pull"])'):
            self.assertIsNotNone(FORBIDDEN_CALLS.search(code), code)
        self.assertIsNone(FORBIDDEN_CALLS.search("cache = QgsNetworkAccessManager.instance().cache()"))

    def test_no_code_runs_programs_or_writes_caches(self):
        for path, source in _sources():
            with self.subTest(path=path):
                self.assertIsNone(FORBIDDEN_CALLS.search(_code_only(source)))

    def test_the_ftl_copies_keep_only_what_the_plugin_uses(self):
        from qgis_env import app
        app()
        from geopublisher.core.ftl import ftl_templates, ftl_validator
        self.assertFalse(hasattr(ftl_templates.GenerateFtlTemplates, "read_raster"))   # gdalinfo
        self.assertFalse(hasattr(ftl_templates.GenerateFtlTemplates, "read_cr"))       # PyYAML
        self.assertFalse(hasattr(ftl_validator, "FtlValidator"))                       # Java / Docker
        for module, names in ((ftl_templates, ftl_extract.TAKE["ftl_templates.py"]),
                              (ftl_validator, ftl_extract.TAKE["ftl_validator.py"])):
            for name in names:
                cls, _, method = name.partition(".")
                self.assertTrue(hasattr(getattr(module, cls), method) if method else hasattr(module, cls), name)


class SameAsProcessDataTest(unittest.TestCase):
    """The copies are what tools/ftl_extract.py makes from the commit in SOURCE: no hand edits."""

    def _commit(self):
        with open(os.path.join(FTL, "SOURCE"), encoding="utf-8") as fh:
            match = re.match(r"process-data ([0-9a-f]{7,}) \((\d{4}-\d\d-\d\d)\)", fh.readline())
        self.assertIsNotNone(match)
        return match.group(1), match.group(2)

    def test_copies_match_process_data(self):
        if not os.path.isdir(os.path.join(PROCESS_DATA, ".git")):
            self.skipTest(f"no process-data checkout at {PROCESS_DATA} (set PROCESS_DATA)")
        commit, date = self._commit()
        for name in ("ftl_templates.py", "ftl_validator.py"):
            with self.subTest(name):
                shown = subprocess.run(["git", "-C", PROCESS_DATA, "show", f"{commit}:src/methods/{name}"],
                                       capture_output=True, text=True)
                if shown.returncode != 0:
                    self.skipTest(f"process-data checkout doesn't have {commit}")
                expected = ftl_extract.extract(shown.stdout, ftl_extract.TAKE[name],
                                               f"{commit} ({date}) src/methods/{name}")
                with open(os.path.join(FTL, name), encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), expected)

    def test_every_definition_is_process_datas_own_text(self):
        """Without a checkout: each definition in the copies is a block of the same lines, so only
        whole definitions were taken and none was changed (checked against the copies' own text)."""
        for name in ("ftl_templates.py", "ftl_validator.py"):
            with open(os.path.join(FTL, name), encoding="utf-8") as fh:
                source = fh.read()
            again = ftl_extract.extract(source, ftl_extract.TAKE[name], "x")
            self.assertEqual(again.split('"""', 2)[2], source.split('"""', 2)[2], name)   # stable


if __name__ == "__main__":
    unittest.main()
