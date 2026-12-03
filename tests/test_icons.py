"""SVG icons of QGIS styles: collected, baked, checked with Graph's rules, uploaded and pointed at."""

import base64
import os
import re
import tempfile
import time
import unittest
from unittest import mock

from qgis_env import app, close_widget

app()

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsFeature,
    QgsGeometry,
    QgsMarkerSymbol,
    QgsProject,
    QgsRendererCategory,
    QgsSingleSymbolRenderer,
    QgsSvgMarkerSymbolLayer,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor  # noqa: E402

from fake_graph import FakeGraph, asset_name  # noqa: E402
from geopublisher.core import icons, publisher, sld_check  # noqa: E402
from geopublisher.core.client import GraphClient, GraphError  # noqa: E402
from geopublisher.core.publisher import PublishJob, PublishTask  # noqa: E402
from geopublisher.core.style_export import StyleExporter  # noqa: E402

PLANE = QgsApplication.svgPaths()[0].rstrip("/") + "/gpsicons/plane.svg"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="red"/></svg>'


def svg_layer(colours=("#ff0000",), path=PLANE):
    """A point layer with one feature per colour, drawn with an SVG marker in that colour."""
    layer = QgsVectorLayer("Point?crs=EPSG:4326&field=kind:string", "Airports", "memory")
    features = []
    for i, _colour in enumerate(colours):
        f = QgsFeature(layer.fields())
        f.setAttributes([f"k{i}"])
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({10 + i} 45)"))
        features.append(f)
    layer.dataProvider().addFeatures(features)
    layer.updateExtents()

    def symbol(colour):
        sl = QgsSvgMarkerSymbolLayer(path, 6)
        sl.setFillColor(QColor(colour))
        sl.setStrokeColor(QColor("#000000"))
        sym = QgsMarkerSymbol()
        sym.changeSymbolLayer(0, sl)
        return sym
    if len(colours) == 1:
        layer.setRenderer(QgsSingleSymbolRenderer(symbol(colours[0])))
    else:
        layer.setRenderer(QgsCategorizedSymbolRenderer(
            "kind", [QgsRendererCategory(f"k{i}", symbol(c), f"k{i}") for i, c in enumerate(colours)]))
    return layer


def hrefs(sld):
    return sorted(set(re.findall(r'xlink:href="([^"]+)"', sld)))


class SvgRulesTest(unittest.TestCase):
    def test_graph_rules(self):
        self.assertEqual(icons.check_svg(SVG), "")
        gradient = (b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
                    b'<defs><linearGradient id="g"/></defs><rect fill="url(#g)"/><use xlink:href="#g"/>'
                    b'<image href="data:image/png;base64,AAAA"/></svg>')
        self.assertEqual(icons.check_svg(gradient), "")
        refused = {
            b'<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>': "DOCTYPE",
            b'<?xml-stylesheet href="a.css"?><svg xmlns="http://www.w3.org/2000/svg"/>': "processing instruction",
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>x</script></svg>': "<script>",
            b'<svg xmlns="http://www.w3.org/2000/svg"><style>rect{}</style></svg>': "<style>",
            b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>': "<foreignObject>",
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="x()"/>': "event attribute",
            b'<svg xmlns="http://www.w3.org/2000/svg"><image href="http://evil/x.png"/></svg>': "links to",
            b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:url(http://x/y)"/></svg>': "url()",
            b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="@import \'x\'"/></svg>': "@import",
            b'<html/>': "isn't an SVG",
            b'<svg': "well-formed",
            b'<svg xmlns="http://www.w3.org/2000/svg">' + b" " * (512 * 1024) + b"</svg>": "512 KB",
        }
        for content, reason in refused.items():
            self.assertIn(reason, icons.check_svg(content), content[:40])

    def test_stored_name_is_graphs(self):
        for name in ("Hurricane Cat 3.svg", "plane_ff0000.svg", "../../x.svg", "", "a" * 60 + ".svg"):
            self.assertEqual(icons.stored_name(name, SVG), asset_name(name, SVG), name)
        self.assertTrue(icons.stored_name("Hurricane Cat 3.svg", SVG).startswith("hurricane_cat_3-"))


class CollectTest(unittest.TestCase):
    def _many(self, count):
        """A style as QGIS writes it for `count` categories: each coloured icon, then QGIS's comment
        and the plain fallback naming a file that isn't there (so it'd be unreadable if not skipped)."""
        block = ('<ExternalGraphic><OnlineResource xlink:href="{href}"/><Format>image/svg+xml</Format>'
                 '</ExternalGraphic>')
        rules = "".join(
            "<Rule><PointSymbolizer><Graphic>"
            + block.format(href=f"{PLANE}?fill=%23{i:06x}")
            + "<!-- Plain SVG fallback, no parameters -->"
            + block.format(href=f"missing/plane-{i}.svg")
            + "</Graphic></PointSymbolizer></Rule>" for i in range(count))
        return ('<StyledLayerDescriptor xmlns="http://www.opengis.net/sld" '
                'xmlns:xlink="http://www.w3.org/1999/xlink">' + rules + "</StyledLayerDescriptor>")

    def test_plain_fallbacks_are_skipped(self):
        found = icons.collect(self._many(3))
        self.assertEqual(found.problems(), [])                         # the missing fallbacks skipped
        self.assertEqual(len(found.icons), 3)

    def test_a_large_style_is_scanned_in_linear_time(self):
        """Each icon looks only at the text since the previous one for QGIS's fallback comment, not
        at the whole SLD before it (200 categories used to scan 16 MB of text)."""
        sld = self._many(200)
        seen = []
        real = icons._is_fallback
        with mock.patch.object(icons, "_is_fallback", side_effect=lambda before, params: (
                seen.append(len(before)), real(before, params))[1]):
            found = icons.collect(sld)
        self.assertEqual(len(found.icons), 200)
        self.assertLessEqual(sum(seen), len(sld))

    PARAM_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle cx="5" cy="5" r="4" '
                 b'fill="param(fill) #0000ff" fill-opacity="param(fill-opacity) 0.5" '
                 b'stroke="param(outline) #ffffff" stroke-width="param(outline-width) 3"/></svg>')

    BARE_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><circle cx="5" cy="5" r="4" '
                b'fill="param(fill)" fill-opacity="param(fill-opacity)" '
                b'stroke="param(outline)" stroke-opacity="param(outline-opacity)"/></svg>')

    def _baked(self, query, svg=None):
        path = os.path.join(tempfile.mkdtemp(), "pin.svg")
        with open(path, "wb") as fh:
            fh.write(svg or self.PARAM_SVG)
        sld = ('<StyledLayerDescriptor xmlns="http://www.opengis.net/sld" xmlns:xlink="http://www.w3.org/1999/xlink">'
               f'<ExternalGraphic><OnlineResource xlink:href="{path}?{query}"/>'
               '<Format>image/svg+xml</Format></ExternalGraphic></StyledLayerDescriptor>')
        found = icons.collect(sld)
        self.assertEqual(found.problems(), [])
        return found.icons[0].content.decode()

    def test_parameters_not_given_keep_the_svgs_defaults(self):
        """An href with only some parameters (a hand-written SLD): the others keep the SVG's own
        defaults, as Graph's map draws them, not QGIS's black, opaque and 1 wide."""
        baked = self._baked("fill=%23ff0000")
        self.assertIn('fill="#ff0000"', baked)
        self.assertIn('stroke="#ffffff"', baked)                     # not #000000
        self.assertRegex(baked, r'fill-opacity="0\.5')                # not 1
        thin = self._baked("fill=%23ff0000&amp;outline-width=1")
        width = float(re.search(r'stroke-width="([0-9.]+)"', baked).group(1))
        self.assertAlmostEqual(width, 3 * float(re.search(r'stroke-width="([0-9.]+)"', thin).group(1)), places=3)

    def test_defaults_are_read_in_utf16_and_utf32_too(self):
        """An SVG saved as UTF-16 or UTF-32 (with or without a byte order mark): its param()
        defaults are read as in a UTF-8 one, not lost to QGIS's black."""
        text = self.PARAM_SVG.decode("ascii")
        for encoding in ("utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be"):
            with self.subTest(encoding):
                self.assertEqual(icons._svg_defaults(text.encode(encoding))["outline"], ["#ffffff"])
                self.assertEqual(icons._svg_defaults(text.encode(encoding))["fill"], ["#0000ff"])

    def test_a_width_or_opacity_alone_is_baked(self):
        """An href with only outline-width or only fill-opacity: baked with it (the colours keep the
        SVG's defaults), not uploaded as the file, which would lose it once the href is renamed."""
        width_only = self._baked("outline-width=6")
        self.assertIn('stroke="#ffffff"', width_only)                # the SVG's own colours
        self.assertIn('fill="#0000ff"', width_only)
        default = float(re.search(r'stroke-width="([0-9.]+)"', self._baked("fill=%230000ff")).group(1))
        self.assertAlmostEqual(float(re.search(r'stroke-width="([0-9.]+)"', width_only).group(1)), 2 * default, places=3)
        opacity_only = self._baked("fill-opacity=0.25")
        self.assertRegex(opacity_only, r'fill-opacity="0\.25')
        self.assertNotIn("param(", opacity_only)

    def test_an_opacity_without_a_colour_still_applies(self):
        """An SVG with no default colours and an href giving only an opacity: QGIS draws black, so
        the opacity applies to black instead of being dropped (an opaque icon)."""
        baked = self._baked("fill-opacity=0.4&amp;outline-opacity=0.3", self.BARE_SVG)
        self.assertRegex(baked, r'fill-opacity="0\.4')
        self.assertRegex(baked, r'stroke-opacity="0\.3')

    def test_icons_baked_differently_are_told_apart(self):
        """The same file with another width, or an opacity of 1 against the SVG's own 0.5, reads
        differently in the Checks and Commit Publish?, so a problem names the right icon."""
        path = os.path.join(tempfile.mkdtemp(), "pin.svg")
        with open(path, "wb") as fh:
            fh.write(self.PARAM_SVG)
        block = ('<ExternalGraphic><OnlineResource xlink:href="{href}"/><Format>image/svg+xml</Format>'
                 '</ExternalGraphic>')
        sld = ('<StyledLayerDescriptor xmlns="http://www.opengis.net/sld" xmlns:xlink="http://www.w3.org/1999/xlink">'
               + "".join(block.format(href=f"{path}?{q}") for q in (
                   "fill=%23ff0000", "fill=%23ff0000&amp;outline-width=6",
                   "fill=%23ff0000&amp;fill-opacity=1"))
               + "</StyledLayerDescriptor>")
        found = icons.collect(sld)
        labels = [icon.label for icon in found.icons]
        self.assertEqual(len(found.icons), 3)
        self.assertEqual(len(set(labels)), 3, labels)
        self.assertIn("pin.svg (fill #ff0000, outline width 6)", labels)
        self.assertEqual(sum(1 for label in labels if label.startswith("pin.svg (fill #ff0000) [")), 2)

    def test_parameters_given_replace_the_defaults(self):
        baked = self._baked("fill=%23ff0000&amp;fill-opacity=1&amp;outline=%23000000&amp;outline-width=1")
        self.assertIn('stroke="#000000"', baked)
        self.assertRegex(baked, r'fill-opacity="1"')

    def test_an_icon_is_found_once(self):
        """The file is resolved and read once per icon, not again to bake it."""
        icons._baked.clear()
        with mock.patch.object(icons, "_resolve", wraps=icons._resolve) as resolve:
            self._baked("fill=%2300ff00")
        self.assertEqual(resolve.call_count, 1)

    def test_single_symbol(self):
        ok, sld, _ = StyleExporter.export(svg_layer())
        found = icons.collect(sld)
        self.assertEqual(found.problems(), [])
        self.assertEqual([i.upload_name for i in found.icons], ["plane_ff0000.svg"])
        icon = found.icons[0]
        self.assertNotIn(b"param(", icon.content)                      # colours baked in
        self.assertIn(b'fill="#ff0000"', icon.content)
        self.assertEqual(icons.check_svg(icon.content), "")
        new = icons.rewrite(sld, {h: icon.stored_name for h in icon.hrefs})
        self.assertEqual(hrefs(new), [icon.stored_name])                 # no path, no ?fill=, no fallback
        self.assertNotIn("Plain SVG fallback", new)
        self.assertIn("WellKnownName", new)                              # QGIS's square fallback stays
        self.assertEqual(sld_check.check(new), ([], []))

    def test_categories_share_a_colour(self):
        found = icons.collect(StyleExporter.export(svg_layer(("#ff0000", "#00aa00", "#ff0000")))[1])
        self.assertEqual([(i.upload_name, len(i.hrefs)) for i in found.icons],
                         [("plane_ff0000.svg", 2), ("plane_00aa00.svg", 1)])
        sld = StyleExporter.export(svg_layer(("#ff0000", "#00aa00", "#ff0000")))[1]
        self.assertEqual(sld.count("Plain SVG fallback"), 3)
        self.assertNotIn("Plain SVG fallback", icons.rewrite(sld, icons.placeholder_names(found)))

    def test_embedded_and_missing_and_refused_files(self):
        with open(PLANE, "rb") as fh:                                    # embedded in the project, parametric
            embedded = "base64:" + base64.b64encode(fh.read()).decode()
        found = icons.collect(StyleExporter.export(svg_layer(path=embedded))[1])
        self.assertEqual(found.problems(), [])
        self.assertEqual([i.upload_name for i in found.icons], ["embedded_ff0000.svg"])     # one, coloured
        self.assertIn(b'fill="#ff0000"', found.icons[0].content)
        doctype = os.path.join(tempfile.mkdtemp(), "cross.svg")          # like QGIS's wind roses
        with open(doctype, "wb") as fh:
            fh.write(b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "x.dtd">' + SVG)
        found = icons.collect(StyleExporter.export(svg_layer(path=doctype))[1])
        self.assertEqual(found.problems(), [])                           # baking drops the DOCTYPE
        self.assertEqual(len(found.icons), 1)                            # a file outside QGIS's folders: one icon
        script = os.path.join(tempfile.mkdtemp(), "bad.svg")
        with open(script, "wb") as fh:
            fh.write(SVG.replace(b"</svg>", b"<script>alert(1)</script></svg>"))
        problems = icons.collect(StyleExporter.export(svg_layer(path=script))[1]).problems()
        self.assertEqual(len(problems), 1)
        self.assertIn("<script>", problems[0])
        gone = icons.collect(StyleExporter.export(svg_layer(path="/nowhere/gone.svg"))[1]).problems()
        self.assertTrue(gone and "gone.svg" in gone[0], gone)

    def test_svg_fill(self):
        from qgis.core import QgsFillSymbol, QgsSVGFillSymbolLayer
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326", "zones", "memory")
        sl = QgsSVGFillSymbolLayer(PLANE, 10, 0)
        sl.setSvgFillColor(QColor("#0000ff"))
        sym = QgsFillSymbol()
        sym.changeSymbolLayer(0, sl)
        layer.setRenderer(QgsSingleSymbolRenderer(sym))
        sld = StyleExporter.export(layer)[1]
        found = icons.collect(sld)
        self.assertEqual([i.upload_name for i in found.icons], ["plane_0000ff.svg"])
        new = icons.rewrite(sld, icons.placeholder_names(found))
        self.assertEqual(hrefs(new), [found.icons[0].stored_name])
        self.assertEqual(sld_check.check(new), ([], []))

    def test_names_and_urls_are_left_alone(self):
        sld = ('<sld:ExternalGraphic><sld:OnlineResource xlink:href="plane_ff0000-c6529232.svg"/>'
               '<sld:Format>image/svg+xml</sld:Format></sld:ExternalGraphic>'
               '<sld:ExternalGraphic><sld:OnlineResource xlink:href="https://example.com/a.svg"/>'
               '<sld:Format>image/svg+xml</sld:Format></sld:ExternalGraphic>'
               '<sld:ExternalGraphic><sld:OnlineResource xlink:href="/tmp/photo.png"/>'
               '<sld:Format>image/png</sld:Format></sld:ExternalGraphic>')
        self.assertEqual(icons.collect(sld).icons, [])

    def test_windows_paths(self):
        self.assertEqual(icons._split(r"C:\Users\me\plane.svg?fill=%23ff0000")[0], r"C:\Users\me\plane.svg")
        self.assertEqual(icons._split("file:///C:/Users/me/plane.svg")[0], "C:/Users/me/plane.svg")
        self.assertEqual(icons._split("/a/plane.svg?fill=%23ff0000")[1]["fill"], ["#ff0000"])


class EncodingAndPreviewTest(unittest.TestCase):
    """SVGs that aren't UTF-8, and SVGs Qt can't size or draw."""

    def _file(self, encoding, colour="red"):
        path = os.path.join(tempfile.mkdtemp(), f"cafe-{encoding}.svg")
        with open(path, "wb") as fh:
            fh.write((f'<?xml version="1.0" encoding="{encoding}"?>\n'
                      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><title>Café</title>'
                      f'<circle cx="5" cy="5" r="4" fill="{colour}"/></svg>').encode(encoding))
        return path

    def test_an_svg_in_another_encoding_is_read_in_it(self):
        for encoding in ("ISO-8859-1", "windows-1252", "UTF-16", "UTF-8"):
            with self.subTest(encoding):
                path = self._file(encoding)
                as_is = icons._bake(icons._read(path), {})                     # the file as saved
                coloured = icons._bake(icons._read(self._file(encoding, "param(fill) #0000ff")),
                                       {"outline": ["#00ff00"]})              # fill: the SVG's default
                self.assertIn(b'fill="#0000ff"', coloured)
                for content in (as_is, coloured):                              # QGIS's output is UTF-8
                    self.assertIn("Café".encode("utf-8"), content)
                    self.assertFalse(content.startswith(b"<?xml"))            # no declaration: UTF-8
                    self.assertEqual(icons.check_svg(content), "")
                found = icons.collect(StyleExporter.export(svg_layer(path=path))[1])
                self.assertEqual(found.problems(), [])
                self.assertEqual(len(found.icons), 1)

    def test_odd_svgs_are_previewed_without_failing(self):
        from qgis.PyQt.QtCore import QSize
        from geopublisher.ui import brand
        odd = {
            "no viewBox or size": b'<svg xmlns="http://www.w3.org/2000/svg"><circle cx="5" cy="5" r="4"/></svg>',
            "empty viewBox": b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 0 10"><circle r="4"/></svg>',
            "zero size": b'<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0"><circle r="4"/></svg>',
            "not an SVG Qt reads": b"<svg",
        }
        for what, content in odd.items():
            with self.subTest(what):
                pixmap = brand._render(content, QSize(18, 18))
                self.assertFalse(pixmap.isNull())
        self.assertFalse(brand.can_render(b"<svg"))
        self.assertTrue(brand.can_render(SVG))

    def test_commit_publish_shows_an_icon_qt_cant_draw(self):
        from types import SimpleNamespace
        from qgis.PyQt.QtWidgets import QLabel, QWidget
        from geopublisher.ui.publish_tab import _value_widget
        holder = QWidget()
        widget = _value_widget([SimpleNamespace(label="odd.svg (fill #ff0000)", content=b"<svg"),
                                SimpleNamespace(label="ok.svg", content=SVG)])
        widget.setParent(holder)
        labels = widget.findChildren(QLabel)
        self.assertIn("?", [label.text() for label in labels])
        self.assertEqual(len([label for label in labels if label.pixmap() is not None
                              and not label.pixmap().isNull()]), 1)


class PublishWithIconsTest(unittest.TestCase):
    def setUp(self):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = icons.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        self.client = GraphClient(self.graph.url, "analyst1", "secret")
        self.client.sign_in()

    def _run(self, layer, name="airports"):
        task = PublishTask(self.client, PublishJob.from_layer(layer, name, "Airports", []))
        steps = []
        task.step_changed.connect(lambda s, state, d: steps.append((s, state, d)))
        return task.run(), task, steps

    def test_icons_are_uploaded_before_the_style(self):
        self.graph.assets_ready_after = 2                                 # GeoServer takes a moment
        ok, task, steps = self._run(svg_layer(("#ff0000", "#00aa00", "#ff0000")))
        self.assertTrue(ok, task.error)
        self.assertEqual(self.graph.asset_uploads, [["plane_ff0000.svg", "plane_00aa00.svg"]])
        body = self.graph.style_bodies[task.style_used]
        self.assertEqual(hrefs(body), sorted(self.graph.style_assets))   # the style points at them
        self.assertEqual(task.icons_uploaded, sorted(self.graph.style_assets))
        self.assertIn(("style", "done", f"{task.style_used} with 2 SVG icons"), steps)

    def test_published_again_the_icons_are_reused(self):
        self._run(svg_layer(), "airports")
        ok, task, _ = self._run(svg_layer(), "airports-2")
        self.assertTrue(ok, task.error)
        self.assertEqual(len(self.graph.style_assets), 1)                 # same bytes, same file

    def test_icons_never_ready(self):
        icons.READY_TIMEOUT_S = 0
        self.addCleanup(setattr, icons, "READY_TIMEOUT_S", 2 * 60)
        self.graph.assets_ready_after = 99
        ok, task, _ = self._run(svg_layer())
        self.assertFalse(ok)
        self.assertIn("doesn't have the style's icons yet", task.error)
        self.assertNotIn("airports", self.graph.layers)                    # nothing published without them

    def test_a_window_waits_less_than_the_publish_task(self):
        found = icons.collect(StyleExporter.export(svg_layer())[1])
        self.graph.assets_ready_after = 99
        with mock.patch.object(icons.time, "sleep") as sleep, mock.patch.object(icons, "READY_TIMEOUT_S", 3600):
            clock = iter(range(0, 10_000, 5))
            with mock.patch.object(icons.time, "time", lambda: next(clock)):
                with self.assertRaises(GraphError) as e:
                    icons.upload(self.client, "", found, timeout_s=icons.WINDOW_TIMEOUT_S)
        self.assertIn("Try again in a minute", str(e.exception))
        self.assertLessEqual(sleep.call_count, icons.WINDOW_TIMEOUT_S // 5)           # not the publish task's 2 min

    def test_graph_refuses_a_style_naming_a_missing_icon(self):
        """The fake checks like Graph task 3222: what the plugin sends must name uploaded icons."""
        with self.assertRaises(GraphError) as e:
            self.client.create_style("broken", StyleExporter.export(svg_layer())[1])     # not rewritten
        self.assertIn("not uploaded to this workspace", str(e.exception))


class PublishTabIconsTest(unittest.TestCase):
    def setUp(self):
        from geopublisher.ui import session as session_module
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.addCleanup(QgsProject.instance().removeAllMapLayers)

    def _tab(self, layer):
        from geopublisher.ui.publish_tab import PublishTab
        QgsProject.instance().addMapLayer(layer)
        tab = PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, tab)
        tab.select_layer(layer)
        return tab

    def test_icons_are_listed_not_refused(self):
        tab = self._tab(svg_layer(("#ff0000", "#00aa00")))
        notes = [c.text for c in tab._active_checks()]
        self.assertTrue(any("2 SVG icons will be uploaded with the style" in t for t in notes), notes)
        self.assertFalse(any(c.level == "error" for c in tab._active_checks()), notes)
        self.assertTrue(tab._validate())
        rows = dict(tab._summary())                                       # "Commit Publish?"
        self.assertEqual(rows["SVG icons"], "plane.svg (fill #ff0000, outline #000000, outline width 1); "
                                            "plane.svg (fill #00aa00, outline #000000, outline width 1)")
        from qgis.PyQt.QtWidgets import QLabel
        from geopublisher.ui.publish_tab import ConfirmPublishDialog
        dialog = ConfirmPublishDialog("airports", "ws", "vector", tab._sections())
        labels = dialog.findChildren(QLabel)
        self.assertIn("fill #00aa00, outline #000000, outline width 1", [label.text() for label in labels])
        self.assertIn("2 uploaded with the style", [label.text() for label in labels])
        previews = [label for label in labels if label.pixmap() is not None and not label.pixmap().isNull()]
        self.assertEqual(len(previews), 2)                                # one preview per icon
        tab.style_combo.setCurrentIndex(tab.style_combo.findText("polygon-blue"))   # a Graph style: no icons
        self.assertNotIn("SVG icons", dict(tab._summary()))

    def test_refused_icon_blocks(self):
        script = os.path.join(tempfile.mkdtemp(), "bad.svg")
        with open(script, "wb") as fh:
            fh.write(SVG.replace(b"</svg>", b"<script>alert(1)</script></svg>"))
        tab = self._tab(svg_layer(path=script))
        errors = [c.text for c in tab._active_checks() if c.level == "error"]
        self.assertTrue(any("<script>" in t for t in errors), errors)
        self.assertFalse(tab._validate())

    def test_graph_without_icons_still_refuses(self):
        self.graph.stores_icons = False
        tab = self._tab(svg_layer())
        errors = [c.text for c in tab._active_checks() if c.level == "error"]
        self.assertTrue(any("images on this computer" in t for t in errors), errors)


    def test_an_edited_icon_isnt_published_with_an_older_spare_style(self):
        """A publish that failed after making its style leaves it for the next publish of the same
        SLD; an icon file edited meanwhile (same path, same SLD text) needs a new style instead."""
        from geopublisher.ui import session as session_module
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = icons.READY_INTERVAL_S = 0
        tab = self._tab(svg_layer())
        tab.name.setText("airports")
        self.graph.layers["airports"] = "vector"                 # taken: the style is made, the layer refused
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"), \
                mock.patch.object(type(tab), "_confirm", return_value=True):
            tab._publish()
        self.assertFalse(tab.task.run())
        tab._on_finished(False)
        spare = list(tab._spare_styles.values())
        self.assertEqual(len(spare), 1)

        del self.graph.layers["airports"]
        session_module.session().refresh_layers()               # the name is free again
        tab._back_to_form()
        real = icons.collect

        def edited(sld):                                          # the SVG file was edited in Inkscape
            found = real(sld)
            for icon in found.icons:
                icon.content = icon.content.replace(b"</svg>", b"<!-- edited --></svg>")
            return found
        with mock.patch.object(publisher.icons, "collect", edited), \
                mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"), \
                mock.patch.object(type(tab), "_confirm", return_value=True):
            tab._publish()
        self.assertEqual(tab.task.job.style_name, "")             # a new style, with the edited icon
        tab._back_to_form()
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"), \
                mock.patch.object(type(tab), "_confirm", return_value=True):
            tab._publish()                                        # the icons as before: the spare is reused
        self.assertEqual(tab.task.job.style_name, spare[0])


class IconCheckCostTest(unittest.TestCase):
    """The Publish tab checks the style on every edit and selection: icons are baked once while
    their file is unchanged, a selection doesn't export the style again, and a Graph that doesn't
    answer whether it stores icons isn't asked on every check."""

    ASSETS = ("GET", "/graph/api/v1/geopublisher/style-assets")

    def setUp(self):
        from geopublisher.ui import session as session_module
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.session = session_module.session()
        self.addCleanup(QgsProject.instance().removeAllMapLayers)
        icons._baked.clear()
        self.svg = os.path.join(tempfile.mkdtemp(), "plane.svg")
        with open(PLANE, "rb") as src, open(self.svg, "wb") as dst:
            dst.write(src.read())

    def _tab(self, layer):
        from geopublisher.ui.publish_tab import PublishTab
        QgsProject.instance().addMapLayer(layer)
        tab = PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, tab)
        tab.select_layer(layer)
        return tab

    def test_an_unchanged_icon_is_baked_once(self):
        with mock.patch.object(icons, "_bake", wraps=icons._bake) as bake:
            tab = self._tab(svg_layer(("#ff0000", "#00aa00"), path=self.svg))
            self.assertEqual(bake.call_count, 2)                          # one per colour
            for _ in range(3):
                tab._recheck()
            self.assertEqual(bake.call_count, 2)
            self.assertEqual(len(tab._style_icons.icons), 2)
            with open(self.svg, "ab") as fh:                              # the file changed
                fh.write(b"\n<!-- edited -->\n")
            os.utime(self.svg, ns=(time.time_ns() + 10**9,) * 2)
            tab._recheck()
            self.assertEqual(bake.call_count, 4)

    def test_an_icon_edited_just_now_is_baked_as_it_is_now(self):
        """QGIS's SVG cache serves a file it has read for up to 30 s after it changes: an edit made
        right after a check, even one keeping the file's size and time, is baked as edited."""
        svg = os.path.join(tempfile.mkdtemp(), "pin.svg")

        def write(title):
            with open(svg, "w") as fh:
                fh.write('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
                         f'<title>{title}</title><rect width="10" height="10" fill="param(fill)"/></svg>')
        sld = ('<StyledLayerDescriptor xmlns="http://www.opengis.net/sld" xmlns:xlink="http://www.w3.org/1999/xlink">'
               f'<ExternalGraphic><OnlineResource xlink:href="{svg}?fill=%23ff0000"/>'
               '<Format>image/svg+xml</Format></ExternalGraphic></StyledLayerDescriptor>')
        write("FIRST")
        first = icons.collect(sld).icons[0].content
        self.assertIn(b"FIRST", first)
        stat = os.stat(svg)
        write("AGAIN")                                                    # same size
        os.utime(svg, ns=(stat.st_atime_ns, stat.st_mtime_ns))            # same time
        again = icons.collect(sld).icons[0].content
        self.assertIn(b"AGAIN", again)
        self.assertIn(b"#ff0000", again.lower())                          # still coloured

    def test_a_selection_reuses_the_style_checks(self):
        from geopublisher.ui import publish_tab
        layer = svg_layer(path=self.svg)
        tab = self._tab(layer)
        before = [c.text for c in tab._active_checks()]
        with mock.patch.object(publish_tab.StyleExporter, "export", wraps=StyleExporter.export) as export:
            layer.selectByIds([layer.allFeatureIds()[0]])
            tab._on_selection_changed()
            tab.selected_only.setChecked(True)
            self.assertEqual(export.call_count, 0)
            self.assertEqual([c.text for c in tab._active_checks() if c.code == "qgis-style"],
                             [t for t in before if "SVG icon" in t])
            self.assertEqual(len(tab._style_icons.icons), 1)
            tab._recheck()                                                # anything else: checked again
            self.assertEqual(export.call_count, 1)

    def test_a_graph_that_doesnt_answer_is_asked_again_later(self):
        from geopublisher.ui import session as session_module
        self.graph.stores_icons = 500
        tab = self._tab(svg_layer(path=self.svg))
        asked = self.graph.requests.count(self.ASSETS)
        self.assertGreaterEqual(asked, 1)
        errors = [c.text for c in tab._active_checks() if c.level == "error"]
        self.assertTrue(any("images on this computer" in t for t in errors), errors)
        for _ in range(3):
            tab._recheck()
        self.assertEqual(self.graph.requests.count(self.ASSETS), asked)   # not on every check
        self.graph.stores_icons = True
        later = time.monotonic() + session_module.STORES_ICONS_RETRY_S + 1
        with mock.patch.object(session_module, "_now", return_value=later):   # this module's clock only
            tab._recheck()
        self.assertGreater(self.graph.requests.count(self.ASSETS), asked)
        self.assertTrue(self.session.stores_icons())
        self.assertFalse([c for c in tab._active_checks() if c.level == "error"])


class StylesAndLayerStatusTest(unittest.TestCase):
    """The other ways a QGIS style reaches Graph: the Styles tab and the Layer Status pane."""

    def setUp(self):
        from geopublisher.ui import session as session_module
        icons.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.session = session_module.session()
        self.addCleanup(QgsProject.instance().removeAllMapLayers)

    def test_styles_tab_creates_a_style_with_icons(self):
        from geopublisher.ui.styles_tab import StylesTab
        tab = StylesTab()
        self.addCleanup(close_widget, tab)
        layer = svg_layer(("#ff0000", "#00aa00"))
        QgsProject.instance().addMapLayer(layer)
        tab.start_create()
        self.assertTrue(tab.fill_from_layer(layer))
        self.assertIn("2 SVG icons", tab.create_message.text())          # told, not refused
        self.assertIn("will be uploaded when you click Create Style", tab.create_message.text())
        tab.new_name.setText("airports")
        self.assertTrue(tab.create(), tab.create_message.text())
        self.assertEqual(hrefs(self.graph.style_bodies["airports"]), sorted(self.graph.style_assets))
        self.assertEqual(len(self.graph.style_assets), 2)

    def test_styles_tab_saves_a_pasted_svg(self):
        """An SLD pasted with a path on this computer: the file is uploaded and the editor shows
        the style as saved, naming the icon."""
        from geopublisher.ui.styles_tab import StylesTab
        self.graph.style_bodies["polygon-blue"] = "<StyledLayerDescriptor/>"
        tab = StylesTab()
        self.addCleanup(close_widget, tab)
        tab.open_style("polygon-blue")
        tab.body.setPlainText(StyleExporter.export(svg_layer())[1])
        self.assertTrue(tab.save(), tab.save_message.text())
        saved = self.graph.style_bodies["polygon-blue"]
        self.assertEqual(hrefs(saved), sorted(self.graph.style_assets))
        self.assertEqual(tab.body.toPlainText(), saved)

    def test_styles_tab_saves_a_style_naming_icons_on_graphs_server(self):
        """A style already on Graph names SVG files on Graph's server, not on this computer: it is
        saved with them as they are and a warning, as before icons were uploaded; a file on this
        computer in the same style is still uploaded."""
        from geopublisher.ui.styles_tab import StylesTab
        local = StyleExporter.export(svg_layer())[1]
        server = ('<sld:ExternalGraphic><sld:OnlineResource xlink:type="simple" xlink:href="symbols/pin.svg?fill=%23ff0000"/>'
                  '<sld:Format>image/svg+xml</sld:Format></sld:ExternalGraphic>'
                  '<sld:ExternalGraphic><sld:OnlineResource xlink:type="simple" '
                  'xlink:href="file:/var/geoserver/data/styles/x.svg?fill=%23ff0000"/>'
                  '<sld:Format>image/svg+xml</sld:Format></sld:ExternalGraphic>')
        self.assertIn("<sld:ExternalGraphic>", local)
        body = local.replace("<sld:ExternalGraphic>", server + "<sld:ExternalGraphic>", 1)
        self.graph.style_bodies["polygon-blue"] = body
        tab = StylesTab()
        self.addCleanup(tab.detach)
        tab.open_style("polygon-blue")
        self.assertTrue(tab.save(), tab.save_message.text())
        saved = self.graph.style_bodies["polygon-blue"]
        self.assertIn("symbols/pin.svg?fill=%23ff0000", saved)                 # left as it is
        self.assertIn("file:/var/geoserver/data/styles/x.svg", saved)
        self.assertEqual(len(self.graph.style_assets), 1)                      # the local file uploaded
        self.assertIn("not on this computer, left as it is", tab.save_message.text())

    def test_a_new_style_naming_missing_icons_is_refused(self):
        from geopublisher.ui.styles_tab import StylesTab
        tab = StylesTab()
        self.addCleanup(tab.detach)
        tab.start_create()
        tab.new_name.setText("pins")
        tab.new_body.setPlainText(StyleExporter.export(svg_layer(path="/nowhere/pin.svg"))[1])
        self.assertFalse(tab.create())
        self.assertIn("no such file", tab.create_message.text())
        self.assertNotIn("pins", self.graph.style_bodies)

    def test_layer_status_uses_a_qgis_style_with_icons(self):
        from geopublisher.ui import layer_details
        from geopublisher.ui.layers_tab import LayersTab
        self.graph.layers["airports"] = "vector"
        self.session.refresh_layers()
        layer = svg_layer()
        QgsProject.instance().addMapLayer(layer)
        tab = LayersTab()
        self.addCleanup(close_widget, tab)
        tab.table.selectRow([r["name"] for r in tab._rows].index("airports"))

        def exec_(picker):
            picker.chosen, picker.qgis_layer = "", layer
            return 1
        with mock.patch.object(layer_details.StylePickerDialog, "exec", exec_):
            tab.details._edit_style()
        message = tab.details.style_message.text()
        self.assertIn("Default style set to airports", message)
        self.assertIn("Uploaded 1 SVG icon", message)
        self.assertEqual(hrefs(self.graph.style_bodies["airports"]), sorted(self.graph.style_assets))

    def test_older_graph_is_asked_once_and_only_for_svg_styles(self):
        from geopublisher.ui.styles_tab import StylesTab
        self.graph.stores_icons = False
        tab = StylesTab()
        self.addCleanup(close_widget, tab)
        plain = QgsVectorLayer("Point?crs=EPSG:4326", "plain", "memory")
        tab.start_create()
        tab.fill_from_layer(plain)
        self.assertNotIn(("GET", "/graph/api/v1/geopublisher/style-assets"), self.graph.requests)   # no SVG: not asked
        from qgis.PyQt.QtWidgets import QMessageBox
        replace = mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes)
        with replace:                                                     # over plain's body
            tab.fill_from_layer(svg_layer())
        self.assertIn("images on this computer", tab.create_message.text())
        with replace:
            tab.fill_from_layer(svg_layer())
        asked = [r for r in self.graph.requests if r == ("GET", "/graph/api/v1/geopublisher/style-assets")]
        self.assertEqual(len(asked), 1)                                   # once per sign-in
        self.session.sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.assertIsNone(self.session._stores_icons)                     # a new sign-in asks again


if __name__ == "__main__":
    unittest.main()
