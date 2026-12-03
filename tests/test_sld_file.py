"""Opening an SLD file in the Styles tab: its encoding, icons beside it, and what's refused."""

import os
import tempfile
import unittest
from unittest import mock

from qgis_env import app

app()

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import icons, settings, sld_file, sld_import  # noqa: E402
from qgis.core import QgsProject, QgsRenderContext, QgsVectorLayer  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402
from geopublisher.ui.styles_tab import StylesTab  # noqa: E402

SLD = ('<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" '
       'xmlns:xlink="http://www.w3.org/1999/xlink"><NamedLayer><Name>x</Name><UserStyle><FeatureTypeStyle><Rule>'
       '{symbolizer}</Rule></FeatureTypeStyle></UserStyle></NamedLayer></StyledLayerDescriptor>')
POINT = ('<PointSymbolizer><Graphic><Mark><WellKnownName>circle</WellKnownName></Mark><Size>6</Size>'
         '</Graphic></PointSymbolizer>')
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="red"/></svg>'


def icon_point(href):
    return ('<PointSymbolizer><Graphic><ExternalGraphic><OnlineResource xlink:type="simple" '
            f'xlink:href="{href}"/><Format>image/svg+xml</Format></ExternalGraphic><Size>12</Size>'
            '</Graphic></PointSymbolizer>')


def write(name, data, folder=None):
    folder = folder or tempfile.mkdtemp()
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


class ReadTest(unittest.TestCase):
    def test_encodings(self):
        """UTF-8 (with or without a BOM), UTF-16 and UTF-32 (with or without one), and the
        encoding the declaration names; said UTF-8 from then on."""
        body = SLD.format(symbolizer=POINT).replace("<Name>x</Name>", "<Name>Zürich</Name>")
        latin = f'<?xml version="1.0" encoding="ISO-8859-1"?>{body}'
        utf16 = f'<?xml version="1.0" encoding="UTF-16"?>{body}'
        cases = [body.encode(), b"\xef\xbb\xbf" + body.encode(), body.encode("utf-16"), latin.encode("latin-1"),
                 utf16.encode("utf-16-le"), utf16.encode("utf-16-be"), body.encode("utf-32"),
                 body.encode("utf-32-le"), body.encode("utf-32-be"),
                 utf16.encode()]                # says UTF-16, written one byte per character
        for data in cases:
            with self.subTest(data=data[:8]):
                self.assertIn("Zürich", sld_file.read(write("style.sld", data)))
        self.assertTrue(sld_file.read(write("style.sld", latin.encode("latin-1")))
                        .startswith('<?xml version="1.0" encoding="UTF-8"?>'))
        self.assertTrue(sld_file.read(write("style.sld", utf16.encode("utf-16-le")))
                        .startswith('<?xml version="1.0" encoding="UTF-8"?>'))

    def test_refused(self):
        with self.assertRaisesRegex(sld_file.SldFileError, "isn't UTF-8 text"):
            sld_file.read(write("style.sld", "<Name>Zürich</Name>".encode("latin-1")))
        with self.assertRaisesRegex(sld_file.SldFileError, "isn't known"):
            sld_file.read(write("style.sld", b'<?xml version="1.0" encoding="klingon"?><a/>'))
        with self.assertRaisesRegex(sld_file.SldFileError, "isn't a text file"):
            sld_file.read(write("style.sld", b"<a>\x00\x01</a>"))
        with self.assertRaisesRegex(sld_file.SldFileError, "Couldn't read"):
            sld_file.read(os.path.join(tempfile.mkdtemp(), "missing.sld"))

    def test_too_large(self):
        """Just over the limit doesn't read as the limit itself."""
        with mock.patch.object(sld_file, "MAX_BYTES", 10 * 1024 * 1024):
            path = write("big.sld", b"<a>" + b" " * (10 * 1024 * 1024 + 1) + b"</a>")
            with self.assertRaisesRegex(sld_file.SldFileError, r"big.sld is 10\.1 MB; an SLD can be at most 10 MB"):
                sld_file.read(path)

    def test_kept_as_written(self):
        """The file's icon paths aren't changed: they're found beside it when checked."""
        folder = tempfile.mkdtemp()
        write("icons/plane.svg", SVG, folder)
        body = SLD.format(symbolizer=icon_point("icons/plane.svg"))
        self.assertEqual(sld_file.read(write("style.sld", body.encode(), folder)), body)


class IconsBesideTheFileTest(unittest.TestCase):
    def test_found_beside_the_file(self):
        """With the file's folder, relative paths and bare names beside it are uploaded, with
        colour parameters too; URLs are left; a bare name not beside it is a Graph icon."""
        folder = tempfile.mkdtemp()
        write("icons/plane.svg", SVG, folder)
        write("dot.svg", SVG.replace(b"red", b"blue"), folder)
        sld = SLD.format(symbolizer=icon_point("icons/plane.svg?fill=%23ff0000&amp;outline=%23000000")
                         + icon_point("./icons/plane.svg") + icon_point("dot.svg")
                         + icon_point("dot.svg?fill=%2300ff00") + icon_point("stored-3f2a9c1b.svg")
                         + icon_point("https://example.com/a.svg"))
        found = icons.collect(sld, folder)
        self.assertEqual(found.problems(), [])
        hrefs = sorted(h for icon in found.icons for h in icon.hrefs)
        self.assertEqual(hrefs, sorted(["icons/plane.svg?fill=%23ff0000&amp;outline=%23000000",
                                        "./icons/plane.svg", "dot.svg", "dot.svg?fill=%2300ff00"]))
        self.assertEqual(icons.collect(sld).icons, [])  # no folder: bare names are Graph's, and
        self.assertTrue(icons.collect(sld).missing)     # relative paths QGIS's (not there)

    def test_missing_is_reported_not_taken_from_qgis(self):
        """A relative icon missing beside the file is reported, even when QGIS's SVG folders have
        one at that path (gpsicons/plane.svg ships with QGIS)."""
        from qgis.core import QgsPathResolver, QgsSymbolLayerUtils
        self.assertTrue(QgsSymbolLayerUtils.svgSymbolNameToPath("gpsicons/plane.svg", QgsPathResolver()))
        folder = tempfile.mkdtemp()
        found = icons.collect(SLD.format(symbolizer=icon_point("gpsicons/plane.svg")), folder)
        self.assertEqual(found.icons, [])
        self.assertEqual(len(found.missing), 1)            # not on this computer...
        self.assertIn(os.path.join(folder, "gpsicons", "plane.svg"), found.missing[0][1])
        self.assertEqual(len(found.problems()), 1)         # ...so Create Style refuses it

    def test_quotes_in_the_folder(self):
        """The SLD isn't rewritten with the folder, so quotes in its name can't break it."""
        for name in ("O'Brien maps", 'say "hi"'):
            with self.subTest(name=name):
                folder = os.path.join(tempfile.mkdtemp(), name)
                write("icons/plane.svg", SVG, folder)
                for quote in ('"', "'"):
                    sld = SLD.format(symbolizer=icon_point("icons/plane.svg")).replace(
                        'xlink:href="icons/plane.svg"', f"xlink:href={quote}icons/plane.svg{quote}")
                    found, checked = icons.for_graph(sld, lambda: True, folder)
                    self.assertEqual(found.problems(), [])
                    self.assertNotIn(name, checked)
                    import xml.etree.ElementTree as ET
                    ET.fromstring(checked)                      # still well-formed


def svg_paths(layer):
    """The SVG files the layer's renderer draws, as QGIS holds them."""
    renderer = layer.renderer()
    symbols = renderer.symbols(QgsRenderContext()) if renderer else []
    return [sl.path() for symbol in symbols for sl in symbol.symbolLayers() if sl.layerType() == "SvgMarker"]


class ApplyWithIconsBesideTheFileTest(unittest.TestCase):
    """Apply to QGIS Layer of an SLD opened from a file: QGIS's SLD reader keeps a relative href as
    written and doesn't look beside the SLD, so the icons must reach it by their full path."""

    def layer(self):
        layer = QgsVectorLayer("Point?crs=EPSG:3857&field=name:string", "pois", "memory")
        self.addCleanup(lambda: QgsProject.instance().removeMapLayer(layer.id())
                        if QgsProject.instance().mapLayer(layer.id()) else None)
        QgsProject.instance().addMapLayer(layer)
        return layer

    def test_icons_beside_the_file_are_drawn(self):
        folder = tempfile.mkdtemp()
        plane = write("icons/plane.svg", SVG, folder)
        dot = write("dot.svg", SVG.replace(b"red", b"blue"), folder)
        sld = SLD.format(symbolizer=icon_point("icons/plane.svg?fill=%23ff0000") + "</Rule><Rule>"
                         + icon_point("dot.svg"))
        layer = self.layer()
        sld_import.apply(layer, sld, "Pasted SLD", base_dir=folder)
        self.assertEqual(sorted(svg_paths(layer)), sorted([plane, dot]))
        self.assertTrue(all(os.path.isfile(p) for p in svg_paths(layer)))   # still there: not a temp copy

    def test_quotes_in_the_folder(self):
        for name in ("O'Brien maps", 'say "hi"'):
            with self.subTest(name=name):
                folder = os.path.join(tempfile.mkdtemp(), name)
                plane = write("icons/plane.svg", SVG, folder)
                layer = self.layer()
                sld_import.apply(layer, SLD.format(symbolizer=icon_point("icons/plane.svg")), "Pasted SLD",
                                 base_dir=folder)
                self.assertEqual(svg_paths(layer), [plane])

    def test_without_the_folder_the_href_stays_as_written(self):
        """A pasted SLD or a Graph style: nothing to look beside, the hrefs go to QGIS unchanged."""
        sld = SLD.format(symbolizer=icon_point("icons/plane.svg"))
        self.assertEqual(icons.localize(sld, tempfile.mkdtemp()), sld)           # not beside: unchanged
        layer = self.layer()
        sld_import.apply(layer, sld, "Pasted SLD")
        self.assertEqual(svg_paths(layer), ["icons/plane.svg"])

    def test_what_apply_style_says(self):
        """Icons beside the file aren't called Graph icons; a relative one missing there is named;
        a bare name not there is still a Graph icon."""
        folder = tempfile.mkdtemp()
        write("dot.svg", SVG, folder)
        sld = SLD.format(symbolizer=icon_point("dot.svg") + icon_point("icons/missing.svg")
                         + icon_point("stored-3f2a9c1b.svg"))
        info = sld_import.analyse(sld, folder)
        self.assertEqual(info.local_icons, ["dot.svg"])
        self.assertEqual(info.icons, ["stored-3f2a9c1b.svg"])
        self.assertEqual(info.missing_icons, ["icons/missing.svg"])
        self.assertIn("1 icon beside the file", info.summary())
        said = " ".join(sld_import.warnings(info, self.layer()))
        self.assertIn("Server icons (stored-3f2a9c1b.svg)", said)
        self.assertNotIn("dot.svg", said)
        self.assertIn("Icons not found beside the SLD file (icons/missing.svg)", said)
        self.assertEqual(sld_import.analyse(sld).icons, ["dot.svg", "stored-3f2a9c1b.svg"])   # pasted


class StylesTabTest(unittest.TestCase):
    def setUp(self):
        from qgis.PyQt.QtWidgets import QMessageBox
        ask = mock.patch.object(QMessageBox, "question", side_effect=AssertionError("asked"))
        ask.start()                             # a dialog nobody answers would hang the tests
        self.addCleanup(ask.stop)
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.tab = StylesTab()
        self.addCleanup(self.tab.detach)
        folder = mock.patch.object(settings, "remember_sld_folder")
        self.remembered = folder.start()
        self.addCleanup(folder.stop)

    def test_open_file(self):
        """The file fills the body and names the style; a body already typed is only replaced
        once confirmed; a file that can't be read leaves the form as it was."""
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        path = write("Flood Hazard 100y.sld", SLD.format(symbolizer=POINT).encode())
        self.tab.start_create()
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            self.assertFalse(self.tab.open_sld_file())                    # Cancel
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(path, "")):
            self.assertTrue(self.tab.open_sld_file())
        self.assertIn("<PointSymbolizer>", self.tab.new_body.toPlainText())
        self.assertEqual(self.tab.new_name.text(), "flood-hazard-100y")
        self.assertIn("Opened Flood Hazard 100y.sld.", self.tab.create_message.text())
        self.remembered.assert_called_with(os.path.dirname(path))
        self.assertTrue(self.tab.create_button.isEnabled())

        other = write("other.sld", SLD.format(symbolizer=POINT.replace("circle", "square")).encode())
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(self.tab.open_sld_file(other))
        self.assertIn("circle", self.tab.new_body.toPlainText())
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.tab.open_sld_file(other))
        self.assertIn("square", self.tab.new_body.toPlainText())
        self.assertEqual(self.tab.new_name.text(), "other")      # named after the file it now holds

        self.assertFalse(self.tab.open_sld_file(write("bad.sld", b"<a>\xff</a>")))      # not UTF-8
        self.assertIn("square", self.tab.new_body.toPlainText())
        self.assertIn("isn't UTF-8 text", self.tab.create_message.text())

    def test_name_follows_the_body(self):
        """Opening a file or a QGIS layer's style over another body names the style after it, even
        over a name typed by hand, so the new body isn't created under the old style's name."""
        from qgis.core import QgsVectorLayer
        from qgis.PyQt.QtWidgets import QMessageBox
        self.tab.start_create("rivers", SLD.format(symbolizer=POINT))
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.tab.fill_from_layer(QgsVectorLayer("Point?crs=EPSG:3857", "Flood Zones", "memory")))
        self.assertEqual(self.tab.new_name.text(), "flood-zones")
        self.tab.new_name.setText("rivers")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.tab.open_sld_file(write("Lakes.sld", SLD.format(symbolizer=POINT).encode())))
        self.assertEqual(self.tab.new_name.text(), "lakes")

    def test_a_name_with_no_latin_letters_keeps_the_typed_name(self):
        """A file or layer whose name has no a-z or 0-9 suggests no name, so the name typed stays
        instead of being blanked."""
        from qgis.core import QgsVectorLayer
        from qgis.PyQt.QtWidgets import QMessageBox
        self.tab.start_create("rivers", SLD.format(symbolizer=POINT))
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.tab.open_sld_file(write("Карта Зон.sld", SLD.format(symbolizer=POINT).encode())))
        self.assertEqual(self.tab.new_name.text(), "rivers")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.tab.fill_from_layer(QgsVectorLayer("Point?crs=EPSG:3857", "地図", "memory")))
        self.assertEqual(self.tab.new_name.text(), "rivers")

    def test_from_qgis_layer_asks_before_replacing_the_body(self):
        """From QGIS layer asks before replacing a body, as Open File does; Cancel keeps the body
        and the name. An empty body, or the same SLD, isn't asked about."""
        from qgis.core import QgsVectorLayer
        from qgis.PyQt.QtWidgets import QMessageBox
        layer = QgsVectorLayer("Point?crs=EPSG:3857", "Flood Zones", "memory")
        body = SLD.format(symbolizer=POINT.replace("circle", "triangle"))
        self.tab.start_create("rivers", body)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as asked:
            self.assertFalse(self.tab.fill_from_layer(layer))
        self.assertEqual(asked.call_args[0][1], "Replace the Style Body?")
        self.assertIn("Flood Zones", asked.call_args[0][2])
        self.assertEqual((self.tab.new_name.text(), self.tab.new_body.toPlainText()), ("rivers", body))
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.tab.fill_from_layer(layer))
        self.assertEqual(self.tab.new_name.text(), "flood-zones")
        with mock.patch.object(QMessageBox, "question", side_effect=AssertionError("asked")):
            self.assertTrue(self.tab.fill_from_layer(layer))             # the same SLD: nothing to lose
            self.tab.new_body.clear()
            self.assertTrue(self.tab.fill_from_layer(layer))             # an empty body: nothing to lose

    def test_failed_read_hides_the_fix_button(self):
        """A Fix button left from checking the body doesn't stay next to an error about a file."""
        self.tab.start_create("x", SLD.format(symbolizer=POINT.replace("circle", "star_diamond")))
        self.assertFalse(self.tab.create())
        self.assertFalse(self.tab.fix_new.isHidden())
        self.assertFalse(self.tab.open_sld_file(write("bad.sld", b"<a>\xff</a>")))
        self.assertTrue(self.tab.fix_new.isHidden())
        self.assertIn("isn't UTF-8 text", self.tab.create_message.text())

    def test_opened_is_said_with_icons_on_a_graph_without_them(self):
        """On a Graph that doesn't store icons, the refusal says which file was opened."""
        folder = tempfile.mkdtemp()
        write("icons/plane.svg", SVG, folder)
        path = write("pois.sld", SLD.format(symbolizer=icon_point("icons/plane.svg")).encode(), folder)
        self.tab.start_create()
        with mock.patch.object(session_module.session(), "stores_icons", return_value=False):
            self.assertTrue(self.tab.open_sld_file(path))
        self.assertIn("Opened pois.sld.", self.tab.create_message.text())

    def test_folder_is_forgotten_when_the_body_is_replaced(self):
        """Icons are looked for beside the opened file until + New, From QGIS layer or an
        emptied body."""
        folder = tempfile.mkdtemp()
        write("icons/plane.svg", SVG, folder)
        path = write("pois.sld", SLD.format(symbolizer=icon_point("icons/plane.svg")).encode(), folder)
        self.tab.start_create()
        self.assertTrue(self.tab.open_sld_file(path))
        self.tab.new_body.insertPlainText(" ")                       # edited: still that folder
        self.assertEqual(self.tab._new_base_dir, folder)
        self.tab.new_body.setPlainText("")
        self.assertIsNone(self.tab._new_base_dir)
        self.assertTrue(self.tab.open_sld_file(path))
        self.tab.start_create()
        self.assertIsNone(self.tab._new_base_dir)

    def test_open_file_with_icons_and_create(self):
        """Icons beside the file are uploaded with the style, as a QGIS layer's SVGs are."""
        folder = tempfile.mkdtemp()
        write("icons/plane.svg", SVG, folder)
        path = write("pois.sld", SLD.format(symbolizer=icon_point("icons/plane.svg")).encode(), folder)
        self.tab.start_create()
        self.assertTrue(self.tab.open_sld_file(path))
        self.assertIn("will be uploaded when you click Create Style", self.tab.create_message.text())
        self.assertIn("Opened pois.sld.", self.tab.create_message.text())
        self.assertIn('"icons/plane.svg"', self.tab.new_body.toPlainText())    # as written in the file
        self.assertTrue(self.tab.create())
        self.assertIn("pois", self.graph.styles)
        self.assertNotIn("icons/plane.svg", self.graph.style_bodies["pois"])  # points at the uploaded icon
        self.assertNotIn(folder, self.graph.style_bodies["pois"])

    def test_open_file_and_apply_to_a_layer(self):
        """Opened from a file, applied to a QGIS layer: its icons beside the file are drawn."""
        from qgis.core import QgsProject, QgsVectorLayer
        from geopublisher.ui import apply_style
        folder = tempfile.mkdtemp()
        plane = write("icons/plane.svg", SVG, folder)
        path = write("pois.sld", SLD.format(symbolizer=icon_point("icons/plane.svg")).encode(), folder)
        layer = QgsVectorLayer("Point?crs=EPSG:3857", "pois", "memory")
        QgsProject.instance().addMapLayer(layer)
        self.addCleanup(QgsProject.instance().removeMapLayer, layer.id())
        self.tab.start_create()
        self.assertTrue(self.tab.open_sld_file(path))
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(layer, self.tab.new_body)
        self.assertEqual(svg_paths(layer), [plane])
        self.assertIn('"icons/plane.svg"', self.tab.new_body.toPlainText())    # the body is as written

    def test_missing_icon_blocks_create(self):
        folder = tempfile.mkdtemp()
        path = write("pois.sld", SLD.format(symbolizer=icon_point("icons/missing.svg")).encode(), folder)
        self.tab.start_create()
        self.assertTrue(self.tab.open_sld_file(path))
        self.assertIn("missing.svg", self.tab.create_message.text())
        self.assertFalse(self.tab.create())
        self.assertNotIn("pois", self.graph.styles)


if __name__ == "__main__":
    unittest.main()
