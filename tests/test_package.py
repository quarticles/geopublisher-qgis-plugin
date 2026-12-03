"""What plugins.qgis.org checks in the package itself: metadata.txt, the icon, the licence."""

import configparser
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "geopublisher")


def metadata():
    parser = configparser.ConfigParser(interpolation=None)
    with open(os.path.join(PACKAGE, "metadata.txt"), encoding="utf-8") as fh:
        parser.read_file(fh)
    return parser["general"]


class MetadataTest(unittest.TestCase):
    def test_required_fields(self):
        meta = metadata()
        for field in ("name", "qgisMinimumVersion", "description", "about", "version", "author", "email",
                      "repository"):
            self.assertTrue(meta.get(field, "").strip(), field)
        for field in ("repository", "tracker", "homepage"):
            self.assertRegex(meta[field], r"^https://", field)

    def test_listed_for_qgis_4(self):
        """The site lists a plugin for QGIS 4 by qgisMaximumVersion; supportsQt6 has no effect."""
        meta = metadata()
        self.assertGreaterEqual(float(meta["qgisMaximumVersion"]), 4.0)
        self.assertNotIn("supportsqt6", meta)

    def test_minimum_qgis_is_the_oldest_tested(self):
        """The plugin claims only the QGIS versions CI tests, and every page says the same minimum."""
        with open(os.path.join(ROOT, ".github", "workflows", "tests.yml"), encoding="utf-8") as fh:
            matrix = re.search(r"qgis: \[([^\]]*)\]", fh.read()).group(1)
        oldest = min(re.findall(r'"([\d.]+)"', matrix), key=lambda v: tuple(map(int, v.split("."))))
        self.assertEqual(metadata()["qgisMinimumVersion"], oldest)
        pages = {"metadata.txt about": metadata()["about"]}      # not the changelog: that's history
        for page in ("README.md", "docs/getting-started.md", "docs/development/README.md",
                     "geopublisher/ui/about_dialog.py"):
            with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
                pages[page] = fh.read()
        for page, text in pages.items():
            self.assertEqual(set(re.findall(r"QGIS \**(3\.\d+)(?:\+| or later)", text)), {oldest}, page)

    def test_says_platform_not_server(self):
        """Users read about Quarticle's location intelligence platform, not a "GeoPublisher server"
        (the web app's name stays out: tests/test_neutral_wording.py)."""
        meta = metadata()
        self.assertIn("cloud-based location intelligence platform", meta["description"])
        self.assertIn("cloud-based location intelligence platform", meta["about"])
        self.assertIn("version 2 or later", meta["about"])
        pages = ["README.md", "docs/README.md", "geopublisher/metadata.txt", "geopublisher/ui/about_dialog.py",
                 "geopublisher/core/client.py"]
        for page in pages:
            with open(os.path.join(ROOT, page), encoding="utf-8") as fh:
                self.assertNotIn("geopublisher server", fh.read().lower(), page)

    def test_no_html(self):
        """description, about and changelog: no HTML allowed (not even a stray < or >)."""
        meta = metadata()
        for field in ("description", "about", "changelog"):
            self.assertIsNone(re.search(r"[<>]", meta.get(field, "")), field)

    def test_version_is_major_minor_patch(self):
        self.assertRegex(metadata()["version"], r"^\d+\.\d+\.\d+$")

    def test_icon_is_a_png_in_the_package(self):
        icon = os.path.join(PACKAGE, metadata()["icon"])
        self.assertTrue(icon.endswith(".png"))
        with open(icon, "rb") as fh:
            self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")


class LicenseTest(unittest.TestCase):
    def test_gpl_in_the_package(self):
        """The zip is geopublisher/ only, so the licence must be in it, as LICENSE."""
        for path in (os.path.join(PACKAGE, "LICENSE"), os.path.join(ROOT, "LICENSE")):
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("GNU GENERAL PUBLIC LICENSE", text[:200])
            self.assertIn("Version 2, June 1991", text[:200])
            self.assertIn("END OF TERMS AND CONDITIONS", text)



def scan_tool():
    spec = importlib.util.spec_from_file_location("qgis_repo_scan", os.path.join(ROOT, "tools", "qgis_repo_scan.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(folder, files):
    for name, text in files.items():
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)


class ScanToolTest(unittest.TestCase):
    """tools/qgis_repo_scan.py must not pass what plugins.qgis.org would block."""

    def test_the_package_imports_only_what_it_ships(self):
        errors = []
        scan_tool().check_imports(PACKAGE, errors)
        self.assertEqual(errors, [])

    def test_a_module_left_out_of_the_zip_blocks(self):
        """A module that was never committed isn't in the zip (git archive): QGIS would fail to load
        the plugin, so the scan says so."""
        folder = tempfile.mkdtemp()
        write(folder, {"__init__.py": "from .plugin import Plugin\n",
                       "plugin.py": "from .core import icons, settings\nfrom .ui.dock import Dock\nclass Plugin: pass\n",
                       "core/__init__.py": "", "core/settings.py": "from . import missing_helper\n",
                       "ui/__init__.py": "", "ui/dock.py": "from ..core.settings import x\nclass Dock: pass\n"})
        errors = []
        scan_tool().check_imports(folder, errors)
        self.assertEqual(len(errors), 3, errors)
        joined = "\n".join(errors)
        self.assertIn("icons", joined)                                # from .core import icons
        self.assertIn("missing_helper", joined)                       # from . import missing_helper
        self.assertIn("import of x from core.settings", joined)       # a name the module doesn't define

    def test_names_defined_every_way_count(self):
        """Names bound by unpacking, an annotation, or inside a top-level try/if/with are defined:
        importing them must not block the scan."""
        folder = tempfile.mkdtemp()
        write(folder, {"__init__.py": "", "core/__init__.py": "",
                       "core/names.py": ("PASSWORD, API_TOKEN = 'password', 'token'\n"
                                         "[FIRST, *REST] = [1, 2, 3]\n"
                                         "LIMIT: int = 3\n"
                                         "try:\n    from json import loads as parse\nexcept ImportError:\n    parse = None\n"
                                         "if True:\n    def helper(): pass\nelse:\n    OTHER = 1\n"
                                         "with open(__file__) as HANDLE:\n    INSIDE = 1\n"),
                       "plugin.py": "from .core.names import API_TOKEN, REST, LIMIT, parse, helper, OTHER, HANDLE, INSIDE\n"})
        errors = []
        scan_tool().check_imports(folder, errors)
        self.assertEqual(errors, [])

    def test_flake8_ignores_noqa(self):
        """A "# noqa" must not hide a critical code (F821, E999) here either."""
        tool = scan_tool()
        done = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch.object(tool, "run", return_value=done) as run:
            tool.flake8("folder", [], [])
        self.assertTrue(all("--disable-noqa" in call[0][0] for call in run.call_args_list))

    def test_bandit_ignores_nosec(self):
        """The site documents no inline suppression: a "# nosec" must not hide a finding here."""
        tool = scan_tool()
        done = subprocess.CompletedProcess([], 0, stdout='{"results": []}', stderr="")
        with mock.patch.object(tool, "run", return_value=done) as run:
            tool.bandit("folder", [], [])
        self.assertIn("--ignore-nosec", run.call_args[0][0])

    def test_every_bandit_finding_blocks(self):
        """plugins.qgis.org blocked 1.6.1 for Bandit findings its rules table calls warnings
        (B110 try/except/pass, B405 import xml.etree): any Bandit finding blocks."""
        tool = scan_tool()
        found = subprocess.CompletedProcess([], 1, stderr="", stdout=json.dumps({"results": [
            {"filename": "folder/a.py", "line_number": 3, "test_id": test, "issue_text": "x"}
            for test in ("B110", "B405", "B314")]}))
        errors, warnings = [], []
        with mock.patch.object(tool, "run", return_value=found):
            tool.bandit("folder", errors, warnings)
        self.assertEqual((len(errors), warnings), (3, []))

    def test_every_secret_finding_blocks(self):
        """1.6.1 was blocked for a "Secret Keyword" (a constant named API_KEY_HINT)."""
        tool = scan_tool()
        found = subprocess.CompletedProcess([], 0, stderr="", stdout=json.dumps({"results": {
            "ui/form.py": [{"type": "Secret Keyword", "line_number": 22}]}}))
        errors, warnings = [], []
        with mock.patch.object(tool, "run", return_value=found):
            tool.detect_secrets("folder", errors, warnings)
        self.assertEqual((len(errors), warnings), (1, []))

    def test_the_package_has_no_bandit_or_secret_finding(self):
        """The real package, scanned as the site scans it (skipped without the scanners)."""
        tool = scan_tool()
        for module in ("bandit", "detect_secrets"):
            if importlib.util.find_spec(module) is None:
                self.skipTest(f"{module} isn't installed")
        errors, warnings = [], []
        tool.bandit(PACKAGE, errors, warnings)
        tool.detect_secrets(PACKAGE, errors, warnings)
        self.assertEqual(errors, [])

    def test_flake8_that_doesnt_run_fails_the_scan(self):
        """Without flake8 installed, the scan stops instead of reporting nothing found."""
        tool = scan_tool()
        missing = subprocess.CompletedProcess([], 1, stdout="", stderr="No module named flake8")
        with mock.patch.object(tool, "run", return_value=missing):
            with self.assertRaises(SystemExit) as stop:
                tool.flake8("folder", [], [])
        self.assertIn("flake8 didn't run", str(stop.exception))
        found = subprocess.CompletedProcess([], 1, stdout="folder/a.py:1:1: F821 undefined name 'x'\n", stderr="")
        errors = []
        with mock.patch.object(tool, "run", return_value=found):
            tool.flake8("folder", errors, [])
        self.assertTrue(errors)


if __name__ == "__main__":
    unittest.main()
