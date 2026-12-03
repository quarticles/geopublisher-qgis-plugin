"""The plugin is GeoPublisher and publishes to Quarticle's platform: what users read (the package's
messages, metadata.txt, the docs, README, CONTRIBUTING and the changelog) doesn't name the web app
the server belongs to, nor any client. Technical names stay: URL paths (/graph/api/v1), the
package (geopublisher), class names (GraphClient, GraphError, FakeGraph)."""

import ast
import codecs
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "geopublisher")

# The product name, as a word: not GraphClient, FakeGraph, /graph/, geopublisher, ExternalGraphic.
PRODUCT = re.compile(r"(?<![\w/.-])graph(?![\w/-])", re.IGNORECASE)
PRODUCT_IN_CODE = re.compile(r"\bGraph\b")             # internal keys like "graph" are lowercase
# Names that must appear nowhere (spelled in rot13 so this file doesn't contain them either).
FORBIDDEN = re.compile("|".join(f"(?<![a-z]){codecs.encode(word, 'rot13')}"
                                for word in ("fcurer", "nyyvnam")), re.IGNORECASE)
DOCS = ["README.md", "CONTRIBUTING.md", "CHANGELOG.md", os.path.join("geopublisher", "metadata.txt")]
SCANNED_DIRS = ["geopublisher", "tests", "tools", "docs", ".github"]
OLD_NAME = "graph" + "_publisher"                     # split, so this file doesn't contain it
BINARY = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".zip", ".tif", ".gpkg", ".qm", ".pyc")


def _files(top, suffixes=None):
    for folder, dirs, files in os.walk(os.path.join(ROOT, top)):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in sorted(files):
            if suffixes is None or name.endswith(suffixes):
                yield os.path.join(folder, name)


def _scanned_files():
    """The repo's own files at the top (what git tracks, not local logs or screenshots), and the
    text files under SCANNED_DIRS."""
    try:
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                                 check=True).stdout.split()
        top = [os.path.join(ROOT, p) for p in tracked if "/" not in p]
    except (OSError, subprocess.CalledProcessError):                  # not a git checkout
        top = [os.path.join(ROOT, p) for p in os.listdir(ROOT) if os.path.isfile(os.path.join(ROOT, p))]
    paths = [p for p in top if not p.endswith(BINARY)]
    for folder in SCANNED_DIRS:
        paths += [p for p in _files(folder) if not p.endswith(BINARY)]
    return paths


def _docstrings(tree):
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def user_visible_strings(path):
    """(line, text) of the string literals in a module, docstrings left out."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    docstrings = _docstrings(tree)
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings]


def _where(path, line):
    return f"{os.path.relpath(path, ROOT)}:{line}"


class NeutralWordingTest(unittest.TestCase):
    def test_messages_dont_name_the_web_app(self):
        found = [f"{_where(path, line)}: {text[:80]!r}"
                 for path in _files("geopublisher", (".py",))
                 for line, text in user_visible_strings(path) if PRODUCT_IN_CODE.search(text)]
        self.assertEqual(found, [])

    def test_docs_and_metadata_dont_name_the_web_app(self):
        paths = [os.path.join(ROOT, p) for p in DOCS] + list(_files("docs", (".md",)))
        found = []
        for path in paths:
            with open(path, encoding="utf-8") as f:
                for number, text in enumerate(f, 1):
                    if PRODUCT.search(text):
                        found.append(f"{_where(path, number)}: {text.strip()[:80]}")
        self.assertEqual(found, [])

    def test_no_client_names_anywhere(self):
        paths = _scanned_files()
        found = []
        for path in paths:
            with open(path, encoding="utf-8", errors="ignore") as f:
                for number, text in enumerate(f, 1):
                    if FORBIDDEN.search(text):
                        found.append(_where(path, number))
        self.assertEqual(found, [])

    def test_old_package_name_only_in_its_constant(self):
        """The folder's name up to 1.5 is written once, as settings.OLD_NAME (settings migration
        and the old-plugin message); everything else says geopublisher."""
        paths = _scanned_files()
        allowed = (os.path.join(PACKAGE, "core", "settings.py"), f'OLD_NAME = "{OLD_NAME}"')
        found = []
        for path in paths:
            with open(path, encoding="utf-8", errors="ignore") as f:
                for number, text in enumerate(f, 1):
                    if OLD_NAME in text and (path, text.strip()) != allowed:
                        found.append(f"{_where(path, number)}: {text.strip()[:80]}")
        self.assertEqual(found, [])

    def test_the_guard_finds_the_product_name(self):
        """What the checks above would catch, and what they leave alone."""
        for text in ("Publish to Graph…", "Graph's map", "the graph server"):
            self.assertTrue(PRODUCT.search(text), text)
        for text in ("/graph/api/v1", "geopublisher", "GraphClient", "FakeGraph", "ExternalGraphic",
                     "graph-publisher-qgis-plugin", "dev.example/graph/ui"):
            self.assertFalse(PRODUCT.search(text), text)
        self.assertTrue(FORBIDDEN.search(codecs.encode("Fcurer", "rot13")))
        self.assertFalse(FORBIDDEN.search("atmo" + codecs.encode("fcurer", "rot13")))


if __name__ == "__main__":
    unittest.main()
