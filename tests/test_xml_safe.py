"""geopublisher.core.xml_safe reads XML the way xml.etree did (same tree, same canonical text, byte
for byte: hashes of it are stored in projects), without xml.etree, which plugins.qgis.org's scan
blocks, and refuses the XML attacks that defusedxml refuses."""

import ast
import glob
import os
import re
import unittest
import xml.etree.ElementTree as ET  # the reference; tests aren't in the plugin zip
from xml.sax.saxutils import escape as sax_escape

from qgis_env import app  # noqa: F401

from geopublisher.core import xml_safe  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def corpus():
    """Every XML document the tests use (string literals in tests/*.py that ElementTree reads),
    the package's own XML files, and a few edge cases."""
    found = {}
    for path in glob.glob(os.path.join(ROOT, "tests", "*.py")):
        if path.endswith("test_xml_safe.py"):       # its attacks are refused on purpose
            continue
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.lstrip().startswith("<"):
                found[node.value] = os.path.basename(path)
    for pattern in ("**/*.svg", "**/*.sld", "**/*.qml", "**/*.xml"):
        for path in glob.glob(os.path.join(ROOT, "geopublisher", pattern), recursive=True):
            with open(path, encoding="utf-8", errors="replace") as fh:
                found[fh.read()] = os.path.relpath(path, ROOT)
    found.update({
        '<?xml version="1.0" encoding="UTF-8"?>\n<!-- c --><?pi data?><a b="2" a="1">\r\n x <b/> y &amp; &lt;'
        '<![CDATA[<raw>]]></a><?after?>': "edge: declaration, comment, PIs, CRLF, CDATA",
        '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
        '<use xlink:href="#a" x="1"/><text xml:space="preserve">  kept  </text></svg>': "edge: SVG doctype",
        '<!DOCTYPE svg [<!ENTITY ns_svg "http://www.w3.org/2000/svg">]><svg xmlns="&ns_svg;"><g/></svg>':
            "edge: Illustrator-style internal entity",
        '<sld:StyledLayerDescriptor xmlns:sld="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc" '
        'xmlns:gml="http://www.opengis.net/gml" xmlns="http://www.opengis.net/sld" version="1.0.0"><NamedLayer>'
        '<sld:Name>x</sld:Name><ogc:Filter><ogc:PropertyName> a </ogc:PropertyName></ogc:Filter></NamedLayer>'
        '</sld:StyledLayerDescriptor>': "edge: prefixes and default namespace",
        '<a xmlns:p="urn:p"><p:b p:c="1" d="\t\n2"><c xmlns="urn:d"><e/></c></p:b>tail</a>': "edge: nested namespaces",
        '<qgis version="3.44" styleCategories="Symbology"><renderer-v2 type="singleSymbol"><symbols>'
        '<symbol name="0" alpha="1"><layer class="SimpleFill"><Option type="Map"><Option name="color" '
        'value="255,0,0,255" type="QString"/></Option></layer></symbol></symbols></renderer-v2></qgis>': "edge: qgis",
    })
    out = {}
    for text, where in found.items():
        try:
            ET.fromstring(text)
        except ET.ParseError:
            continue
        out[text] = where
    return out


def same_tree(a, b):
    """(a, b) the same: tag, attributes in order, text, tail and children."""
    if (a.tag, list(a.attrib.items()), a.text, a.tail) != (b.tag, list(b.attrib.items()), b.text, b.tail):
        return False
    if list(a.itertext()) != list(b.itertext()) or [e.tag for e in a.iter()] != [e.tag for e in b.iter()]:
        return False
    return len(a) == len(b) and all(same_tree(x, y) for x, y in zip(a, b))


class SameAsElementTreeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = corpus()

    def test_corpus_is_real(self):
        self.assertGreater(len(self.corpus), 25)

    def test_same_tree(self):
        for text, where in self.corpus.items():
            with self.subTest(where=where):
                self.assertTrue(same_tree(xml_safe.fromstring(text), ET.fromstring(text)))
                self.assertTrue(same_tree(xml_safe.fromstring(text.encode("utf-8")), ET.fromstring(text.encode("utf-8"))))

    def test_same_canonical_text(self):
        for text, where in self.corpus.items():
            for strip in (False, True):
                with self.subTest(where=where, strip_text=strip):
                    self.assertEqual(xml_safe.canonicalize(text, strip_text=strip), ET.canonicalize(text, strip_text=strip))

    def test_same_canonical_text_of_an_edited_tree(self):
        """sld_import.canonical edits a tree, then makes it canonical (it was ET.tostring, then
        ET.canonicalize)."""
        for text, where in self.corpus.items():
            ours, theirs = xml_safe.fromstring(text), ET.fromstring(text)
            for tree in (ours, theirs):
                tree.attrib.pop("version", None)
                for element in tree.iter():
                    for key, value in list(element.attrib.items()):
                        element.set(key, value.replace("1", "one") + "<&>\"\n")
            with self.subTest(where=where):
                self.assertEqual(xml_safe.canonical(ours, strip_text=True),
                                 ET.canonicalize(ET.tostring(theirs, encoding="unicode"), strip_text=True))

    def test_same_errors(self):
        for bad in ("<a>", "<a></b>", "not xml", "<a>&nope;</a>", "", "<a/><b/>", b"\xff\xfe<a/>"):
            with self.subTest(bad=bad):
                with self.assertRaises(ET.ParseError) as theirs:
                    ET.fromstring(bad)
                with self.assertRaises(xml_safe.ParseError) as ours:
                    xml_safe.fromstring(bad)
                self.assertEqual(str(ours.exception), str(theirs.exception))
                with self.assertRaises(xml_safe.ParseError):
                    xml_safe.canonicalize(bad)

    def test_parse_error_is_a_value_error(self):
        """Callers that caught ValueError around ET.canonicalize still catch it."""
        self.assertTrue(issubclass(xml_safe.ParseError, ValueError))

    def test_escape_is_saxutils_escape(self):
        for text in ("a & b < c > d", 'say "hi"', "it's", "plain", ""):
            with self.subTest(text=text):
                self.assertEqual(xml_safe.escape(text), sax_escape(text))
                self.assertEqual(xml_safe.escape(text, quote=True), sax_escape(text, {'"': "&quot;"}))
                self.assertEqual(xml_safe.escape(text, quote=True, apostrophe=True),
                                 sax_escape(text, {'"': "&quot;", "'": "&apos;"}))


def old_canonical(xml):
    """sld_import.canonical as it was with xml.etree (1.6.1): what existing projects stored."""
    root = ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", xml, count=1))
    if root.tag == "qgis":
        root.attrib.pop("version", None)
    for element in root.iter():
        for key, value in list(element.attrib.items()):
            value = re.sub(r"\{[0-9a-fA-F-]{36}\}", "", value)
            if value.lstrip().startswith("<"):
                try:
                    value = old_canonical(value)
                except ET.ParseError:
                    pass
            element.set(key, value)
    return ET.canonicalize(ET.tostring(root, encoding="unicode"), strip_text=True)


def old_body_hash(body):
    import hashlib
    text = (body or "").replace("\r\n", "\n").strip()
    try:
        text = ET.canonicalize(xml_data=re.sub(r"^<\?xml[^>]*\?>", "", text), strip_text=True)
    except ET.ParseError:
        pass
    return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def qgis_styles():
    """The XML QGIS writes for styles with symbols, categories, rules, labels with a callout and
    a raster renderer: what sld_import.fingerprint makes canonical."""
    from qgis.core import (QgsCategorizedSymbolRenderer, QgsPalLayerSettings, QgsReadWriteContext,
                           QgsRendererCategory, QgsRuleBasedRenderer, QgsSymbol, QgsVectorLayer,
                           QgsVectorLayerSimpleLabeling)
    from qgis.PyQt.QtXml import QDomDocument
    from geopublisher.core import sld_import
    out = []
    for geometry in ("Point", "LineString", "Polygon"):
        layer = QgsVectorLayer(f"{geometry}?crs=EPSG:4326&field=kind:string", geometry, "memory")
        symbol = QgsSymbol.defaultSymbol(layer.geometryType())
        layer.setRenderer(QgsCategorizedSymbolRenderer("kind", [
            QgsRendererCategory("a & b", symbol.clone(), "A <first>"), QgsRendererCategory("c", symbol.clone(), "C")]))
        settings = QgsPalLayerSettings()
        settings.fieldName = "kind"
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        layer.setScaleBasedVisibility(True)
        layer.setMinimumScale(50000)
        rules = QgsRuleBasedRenderer.Rule(None)
        rules.appendChild(QgsRuleBasedRenderer.Rule(symbol.clone(), 0, 0, "\"kind\" = 'a'", "a rule"))
        for renderer in (None, QgsRuleBasedRenderer(rules)):
            if renderer is not None:
                layer.setRenderer(renderer)
            doc = QDomDocument()
            layer.exportNamedStyle(doc, QgsReadWriteContext(), sld_import._drawing())
            out.append(doc.toString())
    return out


class StoredHashesTest(unittest.TestCase):
    """Hashes made with xml.etree are stored in projects (applied-style fingerprints, SLD bodies):
    the same input gives the same hash now, so no applied style suddenly reads as changed."""

    def test_style_fingerprint_text_unchanged(self):
        from geopublisher.core import sld_import
        styles = qgis_styles()
        self.assertGreaterEqual(len(styles), 6)
        for xml in styles + [text for text in corpus() if text.lstrip().startswith("<qgis")]:
            with self.subTest(xml=xml[:60]):
                self.assertEqual(sld_import.canonical(xml), old_canonical(xml))

    def test_sld_body_hash_unchanged(self):
        from geopublisher.core import sld_import
        for text, where in corpus().items():
            for body in (text, text.replace("\n", "\r\n"), '<?xml version="1.0"?>\n' + text, "not xml"):
                with self.subTest(where=where):
                    self.assertEqual(sld_import.body_hash(body), old_body_hash(body))


class AttackTest(unittest.TestCase):
    """What defusedxml refuses, refused here too (expat never fetches external entities, but the
    declarations are refused so nothing can read them)."""

    def test_external_entity(self):
        for text in ('<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>',
                     '<!DOCTYPE a [<!ENTITY x SYSTEM "http://example.com/x">]><a>&x;</a>',
                     '<!DOCTYPE a [<!ENTITY % p SYSTEM "http://example.com/p.dtd"> %p;]><a/>',
                     '<!DOCTYPE a [<!ENTITY x SYSTEM "x.gif" NDATA gif>]><a/>'):
            with self.subTest(text=text):
                with self.assertRaisesRegex(xml_safe.ParseError, "external entities"):
                    xml_safe.fromstring(text)
                with self.assertRaisesRegex(xml_safe.ParseError, "external entities"):
                    xml_safe.canonicalize(text)

    def test_entity_expansion_bomb(self):
        bomb = ('<!DOCTYPE a [<!ENTITY e0 "' + "x" * 10 + '">'
                + "".join(f'<!ENTITY e{i} "{f"&e{i - 1};" * 10}">' for i in range(1, 9))
                + ']><a>&e8;</a>')
        with self.assertRaises(xml_safe.ParseError):
            xml_safe.fromstring(bomb)
        with self.assertRaises(xml_safe.ParseError):
            xml_safe.canonicalize(bomb)


class PackageTest(unittest.TestCase):
    def test_no_xml_module_the_scan_blocks(self):
        """plugins.qgis.org blocks a version on any Bandit finding: xml.etree, xml.sax, xml.dom,
        lxml and xmlrpc are never imported by the plugin."""
        banned = re.compile(r"^\s*(from|import)\s+(xml\.(etree|sax|dom)|lxml|xmlrpc)\b", re.M)
        for path in glob.glob(os.path.join(ROOT, "geopublisher", "**", "*.py"), recursive=True):
            with open(path, encoding="utf-8") as fh:
                with self.subTest(path=os.path.relpath(path, ROOT)):
                    self.assertIsNone(banned.search(fh.read()))


if __name__ == "__main__":
    unittest.main()
