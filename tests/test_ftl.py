"""The FTL generator and checks copied from process-data run inside QGIS's Python."""

import math
import os
import re
import tempfile
import unittest
from unittest import mock

from qgis_env import app, close_widget

app()

from geopublisher.core.ftl.ftl_templates import (  # noqa: E402
    FtlRefused,
    GenerateFtlTemplates,
    classes_from_sld,
    codes_from_sld,
)
from geopublisher.core.ftl.ftl_validator import static_checks, strict_json  # noqa: E402
from geopublisher.core import popup  # noqa: E402
from geopublisher.core.style_export import StyleExporter  # noqa: E402
from qgis.core import (  # noqa: E402
    Qgis,
    QgsColorRampShader,
    QgsPalettedRasterRenderer,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt.QtGui import QColor  # noqa: E402

SLD_INTERVALS = """<StyledLayerDescriptor xmlns="http://www.opengis.net/sld"><NamedLayer><UserStyle><FeatureTypeStyle>
<Rule><RasterSymbolizer><ColorMap type="intervals">
<ColorMapEntry quantity="-9999" color="#000000" opacity="0"/>
<ColorMapEntry quantity="20" color="#00ff00" label="Low"/>
<ColorMapEntry quantity="40" color="#ffff00" label="Moderate"/>
<ColorMapEntry quantity="1000" color="#ff0000" label="High"/>
</ColorMap></RasterSymbolizer></Rule></FeatureTypeStyle></UserStyle></NamedLayer></StyledLayerDescriptor>"""

gen = GenerateFtlTemplates()


class FtlTest(unittest.TestCase):
    def test_classified_from_a_style(self):
        warnings = []
        breaks, labels, _ = classes_from_sld(SLD_INTERVALS, warnings)
        self.assertEqual((breaks, labels), ([20.0, 40.0], ["Low", "Moderate", "High"]))
        ftl = gen.build_classified("Wind gust", "Hazard", breaks, labels, [-9999.0])
        self.assertTrue(ftl.startswith('<#ftl output_format="JSON">'))
        self.assertNotIn("@@", ftl)
        checks = static_checks(ftl)
        self.assertTrue(checks["json_header"])
        self.assertFalse(checks["no_esc"] or checks["js_string"])
        self.assertEqual(checks["class_table"], [])

    def test_categorical_and_value(self):
        codes = codes_from_sld(SLD_INTERVALS.replace('type="intervals"', 'type="values"'), [])
        for ftl in (gen.build_categorical("Land cover", "Class", codes, [0.0]),
                    gen.build_value("Elevation", "Height", [-9999.0], unit="m")):
            self.assertTrue(static_checks(ftl)["json_header"])
            self.assertNotIn("@@", ftl)

    def test_refusals(self):
        with self.assertRaises(FtlRefused):
            gen.check_layer(None, {"title": "T", "keywords": ["selection:feature"]}, "classified")
        with self.assertRaises(ValueError):
            gen.build_classified("T", "N", [40.0, 20.0], ["a", "b", "c"], [])

    def test_strict_json_refuses_nan(self):
        self.assertEqual(strict_json('[{"key":"a","value":"1"}]'), [{"key": "a", "value": "1"}])
        with self.assertRaises(ValueError):
            strict_json('[{"key":"a","value":NaN}]')

    def test_copies_are_unchanged(self):
        """The copies carry process-data's own header, so a hand edit or a partial sync shows."""
        from geopublisher.core.ftl import ftl_templates
        self.assertIn("run_generate_ftl.py", ftl_templates.GENERATED_MARKERS)
        with open(ftl_templates.ASSETS.parent / "SOURCE", encoding="utf-8") as fh:
            self.assertRegex(fh.readline(), re.compile(r"^process-data [0-9a-f]{7,} \(\d{4}-\d\d-\d\d\)$"))


def raster_layer(nodata=-9999, dtype=None):
    from osgeo import gdal
    from test_publish import make_raster
    path = make_raster(os.path.join(tempfile.mkdtemp(), "gust.tif"), dtype=dtype or gdal.GDT_Int16,
                       nodata=(nodata,), fill=((10, 50),))
    return QgsRasterLayer(path, "Wind gust")


def pseudocolor(layer, method, stops):
    shader = QgsColorRampShader(0, 100)
    shader.setColorRampType(method)
    shader.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor("red"), label) for v, label in stops])
    raster_shader = QgsRasterShader()
    raster_shader.setRasterShaderFunction(shader)
    layer.setRenderer(QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, raster_shader))


class PopupTest(unittest.TestCase):
    def test_classes_from_the_qgis_style(self):
        layer = raster_layer()
        pseudocolor(layer, Qgis.ShaderInterpolationMethod.Discrete,
                    [(20, "Low"), (40, "Moderate"), (float("inf"), "High")])
        classes = popup.classes_from_layer(layer)
        self.assertEqual((classes.kind, classes.labels), (popup.CLASSIFIED, ["Low", "Moderate", "High"]))
        self.assertEqual(classes.breaks, [math.nextafter(20, math.inf), math.nextafter(40, math.inf)])
        self.assertEqual(classes.unlabelled, [])
        pseudocolor(layer, Qgis.ShaderInterpolationMethod.Linear, [(0, "0"), (100, "100")])
        self.assertEqual(popup.classes_from_layer(layer).kind, popup.VALUE)       # a ramp: the value
        layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(10, QColor("green"), "Forest"),
            QgsPalettedRasterRenderer.Class(50, QColor("blue"), "Water")]))
        classes = popup.classes_from_layer(layer)
        self.assertEqual((classes.kind, classes.codes), (popup.CATEGORICAL, {"10": "Forest", "50": "Water"}))
        layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, [     # QGIS's unedited labels
            QgsPalettedRasterRenderer.Class(20, QColor("green"), "20 years"),
            QgsPalettedRasterRenderer.Class(200, QColor("blue"), "200"),
            QgsPalettedRasterRenderer.Class(500, QColor("red"), "")]))
        classes = popup.classes_from_layer(layer)
        self.assertEqual(classes.unlabelled, ["200", "500"])
        self.assertIn("2 categories have no label in the style (200, 500)", classes.label_warning())

    def test_a_value_on_a_bound_gets_the_class_qgis_and_geoserver_give_it(self):
        """QGIS's Discrete class takes values <= its bound; the template and GeoServer's intervals
        take values < the next bound. The exported SLD and the popup both use the next double up."""
        layer = raster_layer()
        pseudocolor(layer, Qgis.ShaderInterpolationMethod.Discrete,
                    [(20, "Low"), (40, "Moderate"), (float("inf"), "High")])
        breaks = popup.classes_from_layer(layer).breaks
        labels = ["Low", "Moderate", "High"]
        index = lambda v: next((i for i, b in enumerate(breaks) if v < b), len(labels) - 1)  # the template's rule
        self.assertEqual([labels[index(v)] for v in (19.5, 20, 20.5, 40, 41)],
                         ["Low", "Low", "Moderate", "Moderate", "High"])
        ok, sld, _ = StyleExporter.export(layer)
        self.assertTrue(ok)
        self.assertIn('<ColorMap type="intervals">', sld)
        self.assertEqual(classes_from_sld(sld, [])[0], breaks)                   # the same bounds on the map
        self.assertIn('quantity="1.7976931348623157e+308"', sld)                 # not "inf"

    def test_classes_from_a_graph_style(self):
        self.assertEqual(popup.classes_from_style(SLD_INTERVALS).labels, ["Low", "Moderate", "High"])
        self.assertEqual(popup.classes_from_style(SLD_INTERVALS.replace("intervals", "values")).kind,
                         popup.CATEGORICAL)
        self.assertEqual(popup.classes_from_style(SLD_INTERVALS.replace(' type="intervals"', "")).kind, popup.VALUE)
        self.assertEqual(popup.classes_from_style(SLD_INTERVALS.replace('label="High"', "")).unlabelled, ["1000"])
        broken = SLD_INTERVALS.replace('quantity="20" ', "")                      # an entry without a quantity
        self.assertEqual(popup.classes_from_style(broken).kind, popup.VALUE)
        no_map = popup.classes_from_style("<StyledLayerDescriptor/>")
        self.assertEqual(no_map.kind, popup.VALUE)
        self.assertTrue(no_map.warnings)

    def test_a_transparent_class_keeps_its_place(self):
        """A class drawn transparent (opacity 0) is still a class: leaving it out moved every class
        after it onto the wrong values."""
        def sld(ctype, *entries):
            rows = "".join(f'<ColorMapEntry quantity="{q}" color="#ff0000"'
                           + (f' label="{label}"' if label else "") + f' opacity="{op}"/>'
                           for q, label, op in entries)
            return SLD_INTERVALS.split("<ColorMap")[0] + f'<ColorMap type="{ctype}">{rows}</ColorMap>' \
                + SLD_INTERVALS.split("</ColorMap>")[1]

        def label_of(classes, value):                       # the template's rule: the first bound above
            return classes.labels[next((i for i, b in enumerate(classes.breaks) if value < b),
                                       len(classes.labels) - 1)]

        cases = {   # transparent: first (labelled), middle, last
            "first": [(10, "A", 0), (20, "B", 1), (30, "C", 1)],
            "middle": [(10, "A", 1), (20, "B", 0), (30, "C", 1)],
            "last": [(10, "A", 1), (20, "B", 1), (30, "C", 0)],
        }
        for where, entries in cases.items():
            with self.subTest(where):
                classes = popup.classes_from_style(sld("intervals", *entries))
                self.assertEqual((classes.breaks, classes.labels), ([10.0, 20.0], ["A", "B", "C"]))
                self.assertEqual([label_of(classes, v) for v in (5, 15, 25, 35)], ["A", "B", "C", "C"])
                hidden = next(label for _q, label, op in entries if op == 0)
                self.assertIn(hidden, classes.warnings[0])
        # An unlabelled transparent first entry only covers values below the table: still left out.
        self.assertEqual(popup.classes_from_style(SLD_INTERVALS).breaks, [20.0, 40.0])
        self.assertEqual(popup.classes_from_style(SLD_INTERVALS).warnings, [])
        # An unlabelled transparent middle class keeps its place, and is listed as unlabelled.
        classes = popup.classes_from_style(sld("intervals", (10, "A", 1), (20, "", 0), (30, "C", 1)))
        self.assertEqual((classes.breaks, classes.labels, classes.unlabelled), ([10.0, 20.0], ["A", "20", "C"], ["20"]))

        categories = popup.classes_from_style(sld("values", (1, "Land", 1), (3, "Water", 0), (9, "", 0)))
        self.assertEqual(categories.codes, {"1": "Land", "3": "Water"})   # 9 would only show itself
        self.assertEqual(popup.classes_from_style(sld("ramp", (0, "", 0), (50, "", 1))).kind, popup.VALUE)

    def test_a_transparent_qgis_class_gives_the_same_popup_from_qgis_and_from_graph(self):
        layer = raster_layer()
        pseudocolor(layer, Qgis.ShaderInterpolationMethod.Discrete,
                    [(20, "Low"), (40, "Hidden"), (float("inf"), "High")])
        shader = layer.renderer().shader().rasterShaderFunction()
        items = shader.colorRampItemList()
        items[1].color = QColor(0, 0, 0, 0)
        shader.setColorRampItemList(items)
        ok, sld, _ = StyleExporter.export(layer)
        self.assertTrue(ok)
        self.assertIn('label="Hidden" opacity="0"', sld)
        from_qgis, from_graph = popup.classes_from_layer(layer), popup.classes_from_style(sld)
        self.assertEqual((from_graph.breaks, from_graph.labels), (from_qgis.breaks, from_qgis.labels))

    def test_generate_and_check(self):
        layer = raster_layer()
        info = popup.raster_info(layer)
        self.assertEqual((info["nodata"], info["type"], info["bands"]), (-9999, "Int16", 1))
        classes = popup.classes_from_style(SLD_INTERVALS)
        settings = popup.PopupSettings(popup.GENERATE)
        with self.assertRaisesRegex(FtlRefused, "Type"):
            popup.generate(settings, classes, "Wind gust", info)
        settings.type_name = "Hazard"
        text, warnings = popup.generate(settings, classes, "Wind gust", info)
        self.assertIn('"Wind gust"', text)
        self.assertIn("-9999", text)                               # the raster's nodata
        self.assertTrue(any("integer" in w for w in warnings))     # Int16 with classes: maybe codes?
        self.assertEqual(popup.check(text), [])
        self.assertTrue(any("?no_esc" in c.text for c in popup.check(text + "${x?no_esc}")))
        settings.kind = popup.CATEGORICAL                          # the style has no categories
        with self.assertRaisesRegex(FtlRefused, "categories"):
            popup.generate(settings, classes, "Wind gust", info)
        settings.kind, settings.unit = popup.VALUE, "m/s"
        self.assertIn('"m/s"', popup.generate(settings, classes, "Wind gust", info)[0])
        self.assertFalse(any("bytes" in c.text for c in popup.check(text)))
        self.assertIn("the server accepts up to 65,536", popup.check(text + " " * 70000)[0].text)

    def test_preview_examples(self):
        """What Graph's map shows today: Type and the pixel value; the label or the unit stays in the
        template's class, which Graph's map leaves out (batch feature info reads it)."""
        info = {"min": 10.0, "max": 50.0}
        settings = popup.PopupSettings(popup.GENERATE, type_name="Hazard")
        classes = popup.classes_from_style(SLD_INTERVALS)
        found = popup.examples(settings, classes, info)
        self.assertEqual([(choice, hidden) for choice, _value, hidden in found],
                         [("Low", "Low"), ("Moderate", "Moderate"), ("High", "High"), ("No Data", "")])
        self.assertEqual(found[-1][1], "No Data")
        for index, (label, value, _hidden) in enumerate(found[:-1]):        # each sample is in its class
            self.assertEqual(popup._class_of(float(value), classes.breaks), index, (label, value, classes.breaks))
        categories = popup.classes_from_style(SLD_INTERVALS.replace("intervals", "values"))
        self.assertEqual(popup.examples(settings, categories, info)[0], ("20 · Low", "20", "Low"))
        settings.kind, settings.unit, settings.decimals = popup.VALUE, "m", 1
        self.assertEqual(popup.examples(settings, classes, info)[0], ("30 m", "30", "30 m"))
        self.assertEqual(popup.examples(settings, classes, {"min": 1.25, "max": 1.3})[0][1], "1.3")
        settings.unit = ""
        self.assertEqual(popup.examples(settings, classes, info)[0], ("30", "30", ""))      # nothing hidden
        settings.kind = popup.CLASSIFIED                                   # the style has no classes:
        self.assertEqual(popup.examples(settings, popup.Classes(popup.VALUE), info)[0][2], "")   # nothing hidden

    def test_preview_samples(self):
        """Code review: the number shown is in its class once printed, never nodata, and the
        raster's range may be unknown (Layer Status)."""
        def classes_of(samples, breaks):
            return [popup._class_of(float(v), breaks) for v in samples]

        bound = lambda v: math.nextafter(v, math.inf)                      # as style_export writes them
        breaks = [bound(20.0), bound(100.0)]
        samples = popup.class_samples(breaks, {}, 3)                        # range unknown
        self.assertEqual(classes_of(samples, breaks), [0, 1, 2])
        self.assertEqual(samples[0], "19.999")                              # not "20": that's the next class
        tight = [1.0, 2.0, 3.0]
        self.assertEqual(classes_of(popup.class_samples(tight, {"min": 0.0, "max": 4.0}, 0), tight), [0, 1, 2, 3])
        self.assertEqual(popup.class_samples([], {}, 3), ["0"])               # one class, no range: no crash
        self.assertEqual(popup.class_samples([-10.0, 10.0], {}, 0)[1], "0")    # the middle…
        self.assertEqual(popup.class_samples([-10.0, 10.0], {"nodata": 0}, 0)[1], "-10")   # …unless it's nodata
        self.assertEqual(popup.format_value(2.5, 0), "3")                   # FreeMarker ?round: half up
        self.assertEqual(popup.format_value(-2.5, 0), "-2")
        self.assertEqual(popup.format_value(1.25, 1), "1.3")
        codes = popup.Classes(popup.CATEGORICAL, codes={"0": "Water", "1": "Forest"})
        settings = popup.PopupSettings(popup.GENERATE, type_name="Land")
        self.assertEqual([c for c, _v, _h in popup.examples(settings, codes, {"nodata": 0})],
                         ["1 · Forest", "No Data"])                         # code 0 is nodata: No Data

    def test_a_class_labelled_no_data(self):
        """A style class labelled "No Data" is a real class: its example shows a number and isn't
        mistaken for the nodata one, and Checks warn about it."""
        classes = popup.classes_from_style(SLD_INTERVALS.replace('label="Low"', 'label="No data"'))
        self.assertTrue(any("“No data”" in w and "real class" in w for w in classes.warnings))
        settings = popup.PopupSettings(popup.GENERATE, type_name="Hazard")
        found = popup.examples(settings, classes, {"nodata": -9999})
        self.assertEqual([choice for choice, _v, _h in found], ["No data (class)", "Moderate", "High", "No Data"])
        self.assertNotEqual(found[0][1], "No Data")                         # a value in that class
        self.assertEqual(found[-1][1], "No Data")
        self.assertFalse(popup.classes_from_style(SLD_INTERVALS).warnings[1:])  # only the hidden quantity


class PopupUiTest(unittest.TestCase):
    def setUp(self):
        from fake_graph import FakeGraph
        from geopublisher.ui import session as session_module
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        from osgeo import gdal
        self.layer = raster_layer(dtype=gdal.GDT_Float32)
        pseudocolor(self.layer, Qgis.ShaderInterpolationMethod.Discrete,
                    [(20, "Low"), (40, "Moderate"), (float("inf"), "High")])
        QgsProject.instance().addMapLayer(self.layer)
        self.addCleanup(QgsProject.instance().removeAllMapLayers)

    def test_dialog_generates_and_goes_custom(self):
        from geopublisher.ui.popup_template import PopupTemplateDialog
        classes = popup.classes_from_layer(self.layer)
        dialog = PopupTemplateDialog(popup.PopupSettings(), classes, "Wind gust",
                                     popup.raster_info(self.layer), [])
        self.assertTrue(dialog.editor.isHidden() and dialog.ftl_toggle.isHidden())
        self.assertEqual([b.text() for b in dialog.mode_buttons.values()], ["None", "Generate", "Paste or load"])
        dialog.mode_buttons[popup.GENERATE].click()
        self.assertFalse(dialog.apply_button.isEnabled())          # no Type yet
        self.assertIn("Type", dialog.checks_label.text())
        dialog.type_name.setText("Hazard")
        self.assertTrue(dialog.apply_button.isEnabled())
        self.assertTrue(dialog.editor.isHidden())                   # generated: the FTL stays closed
        dialog.ftl_toggle.click()
        self.assertFalse(dialog.editor.isHidden())
        self.assertIn('"Moderate"', dialog.editor.toPlainText())
        self.assertIn("\n  <#list BREAKS as b>", dialog.editor.toPlainText())    # indentation kept
        self.assertTrue(dialog.editor.isReadOnly())
        self.assertEqual(dialog.kind_hint.text(), "From the style: 3 classes.")
        self.assertEqual(dialog.preview.title.text(), "Wind gust")
        self.assertEqual(dialog.example.currentText(), "Low")
        self.assertEqual((dialog.preview.type_value.text(), dialog.preview.value.text()), ("Hazard", "15"))   # as Graph
        self.assertFalse(dialog.hidden_note.isHidden())
        self.assertIn("“Low”", dialog.hidden_note.text())             # the label Graph's map leaves out
        dialog.example.setCurrentIndex(dialog.example.findText("No Data"))
        self.assertEqual(dialog.preview.value.text(), "No Data")
        self.assertTrue(dialog.hidden_note.isHidden())
        dialog.copy_button.click()
        from qgis.PyQt.QtGui import QGuiApplication
        self.assertEqual(QGuiApplication.clipboard().text(), dialog.editor.toPlainText())
        dialog.mode_buttons[popup.CUSTOM].click()                   # starts from the generated text
        self.assertFalse(dialog.editor.isReadOnly() or dialog.editor.isHidden())
        self.assertTrue(dialog.preview_panel.isHidden())
        self.assertIn('"Moderate"', dialog.settings.text)

    def test_dialog_keeps_the_decimals_of_graphs_template(self):
        """Decimals seeded from a template with more than 6 stay as they are in the window."""
        from geopublisher.ui.popup_template import PopupTemplateDialog
        text = GenerateFtlTemplates().build_value(title="Gust", type_name="Speed", nodata=[], unit="m/s",
                                                  decimals=8, extras=[("Source", "ERA5")], band="Band1")
        settings, _nodata = popup.settings_from_template(text)
        dialog = PopupTemplateDialog(settings, popup.Classes(popup.VALUE), "Gust",
                                     {"nodata": None, "type": "Float32", "bands": 1, "min": None, "max": None}, [])
        self.addCleanup(close_widget, dialog)
        dialog.mode_buttons[popup.GENERATE].click()
        self.assertEqual(dialog.decimals.value(), 8)
        self.assertEqual(dialog.editor.toPlainText(), text)
        fresh = PopupTemplateDialog(popup.PopupSettings(), popup.Classes(popup.VALUE), "Gust",
                                    {"nodata": None, "type": "Float32", "bands": 1, "min": None, "max": None}, [])
        self.addCleanup(close_widget, fresh)
        self.assertEqual(fresh.decimals.maximum(), 6)                   # the Publish tab's range, as before

    def test_example_kept_when_the_settings_change(self):
        """The Example stays the one chosen (by position, not by its text) when the settings change."""
        from geopublisher.ui.popup_template import PopupTemplateDialog
        classes = popup.classes_from_style(SLD_INTERVALS.replace('label="Low"', 'label="No Data"'))
        dialog = PopupTemplateDialog(popup.PopupSettings(popup.GENERATE, type_name="Hazard"), classes, "Wind gust",
                                     {"nodata": -9999, "bands": 1}, [])
        dialog.example.setCurrentIndex(dialog.example.count() - 1)
        self.assertEqual(dialog.preview.value.text(), "No Data")
        dialog.decimals.setValue(1)                                 # the examples are made again
        self.assertEqual(dialog.example.currentIndex(), dialog.example.count() - 1)
        self.assertEqual(dialog.preview.value.text(), "No Data")
        dialog.example.setCurrentIndex(0)                           # the class labelled No Data: a number
        self.assertNotEqual(dialog.preview.value.text(), "No Data")

    def test_publish_tab_field_follows_the_form(self):
        from geopublisher.ui.publish_tab import PublishTab
        tab = PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, tab)
        tab.select_layer(self.layer)
        self.assertFalse(tab.popup.isHidden())
        self.assertEqual(tab.popup.summary.text(), "None")
        tab.popup.settings = popup.PopupSettings(popup.GENERATE, type_name="Hazard")
        tab.title.setText("Gusts")                                  # the title follows into the template
        text, problems = tab.popup.text()
        self.assertIn('"Gusts"', text)
        self.assertEqual(problems, [])
        tab.use_cases.set_selected(["selection:feature"])
        found = [c for c in tab._active_checks() if c.code == "use-cases"]
        self.assertIn("error", [c.level for c in found])            # sent now: a problem blocks Publish
        self.assertIn("Select portfolio sites", found[0].text)
        self.assertFalse(tab._validate())
        tab.use_cases.set_selected([])
        self.assertTrue(tab._validate())
        self.assertEqual(tab.popup_label.text(), "Map popup")
        tab.popup._render()
        self.assertEqual(tab.popup.summary.text(), "Classes · 3 from the style · Type: Hazard")

    def test_geotiff_follows_the_template(self):
        from geopublisher.ui import publish_tab
        tab = publish_tab.PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, tab)
        tab.select_layer(self.layer)
        self.assertEqual(tab.use_cases.selected(), [])
        tab.popup.settings = popup.PopupSettings(popup.GENERATE, type_name="Hazard")
        tab.use_cases.set_selected(["hazardlookup"])
        tab.popup.changed.emit()                                    # Apply Template
        self.assertEqual(tab.use_cases.selected(), ["hazardlookup"])  # not a choice in Use cases
        self.assertEqual(tab._keywords(), ["hazardlookup", "GeoTIFF"])   # but sent with the popup
        self.assertEqual(dict(tab._summary())["Use cases"], "Point hazard lookup")   # names, no keywords
        self.assertFalse(any(c.code == "popup" and "GeoTIFF" in c.text for c in tab._active_checks()))
        self.assertFalse([c for c in tab._active_checks() if c.code == "use-cases"])
        tab.popup.reset()                                           # no popup: no GeoTIFF
        self.assertEqual(tab._keywords(), ["hazardlookup"])
        found = [c for c in tab._active_checks() if c.code == "use-cases"]
        self.assertEqual([c.level for c in found], ["warning"])     # the lookup reads the template
        self.assertEqual(tab._options.horizontalSpacing(), publish_tab.FORM_SPACING)

    def test_graph_without_map_popups_blocks_publishing_one(self):
        from geopublisher.ui import publish_tab
        self.graph.layers["existing"] = "raster"
        session_module = __import__("geopublisher.ui.session", fromlist=["session"])
        session_module.session().refresh_layers()
        tab = publish_tab.PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, tab)
        tab.select_layer(self.layer)
        tab.popup.settings = popup.PopupSettings(popup.GENERATE, type_name="Hazard")
        tab.popup.changed.emit()
        self.assertTrue(tab._validate())                            # this Graph stores them
        self.assertIn(("Template", tab.popup.summary.text()), tab._summary())
        self.assertIn('"Hazard"', tab._popup_text())
        self.graph.stores_ftl = False
        tab._ftl_support.clear()
        self.assertFalse(tab._validate())
        self.assertTrue(any("doesn't store map popups yet" in c.text and c.level == "error"
                            for c in tab._active_checks()))
        tab.popup.reset()                                           # None: publishable again
        self.assertTrue(tab._validate())

    def test_typing_makes_the_popup_once_and_asks_the_server_once(self):
        """Each keystroke checks the map popup once (it reads the raster's statistics), and a server
        that couldn't say whether it stores map popups isn't asked again on each one."""
        from geopublisher.core.client import GraphClient, GraphError
        from geopublisher.ui import publish_tab
        self.graph.layers["existing"] = "raster"
        session_module = __import__("geopublisher.ui.session", fromlist=["session"])
        session_module.session().refresh_layers()
        tab = publish_tab.PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, tab)
        tab.select_layer(self.layer)
        tab.popup.settings = popup.PopupSettings(popup.GENERATE, type_name="Hazard")
        with mock.patch.object(GraphClient, "layer_detail", side_effect=GraphError("No answer")) as asked, \
                mock.patch.object(popup, "raster_info", wraps=popup.raster_info) as made:
            tab.popup.changed.emit()
            made.reset_mock()
            for text in ("w", "wi", "win"):
                tab.name.setText(text)                              # each keystroke validates
            self.assertEqual(made.call_count, 3)
            self.assertEqual(asked.call_count, 1)
            self.assertTrue(tab._validate())                        # unknown: the publish reads it back
            session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
            self.assertEqual(asked.call_count, 2)                   # asked again after signing in

    def test_graph_error_opens_the_ftl_at_its_line(self):
        from qgis.PyQt.QtWidgets import QApplication
        from geopublisher.ui.popup_template import PopupTemplateDialog
        text = "\n".join(f"<#-- {i} -->" for i in range(1, 9)) + "\n<#if x>\n"
        settings = popup.PopupSettings(popup.CUSTOM, text=text)
        error = "invalid request: invalid ftl at line 9, column 1: <#if> is never closed"
        dialog = PopupTemplateDialog(settings, popup.classes_from_layer(self.layer), "Wind gust",
                                     popup.raster_info(self.layer), [], graph_error=error)
        dialog.show()
        QApplication.processEvents()
        self.assertFalse(dialog.editor.isHidden())
        self.assertEqual(dialog.editor.textCursor().blockNumber(), 8)       # line 9
        self.assertIn("The server refused it", dialog.checks_label.text())
        dialog.editor.setPlainText(text + "</#if>")                         # fixed: the old error goes
        self.assertNotIn("The server refused it", dialog.checks_label.text())
        dialog.close()

    def test_window_fits_its_content_and_the_screen(self):
        from qgis.PyQt.QtGui import QGuiApplication
        from qgis.PyQt.QtWidgets import QApplication
        from geopublisher.ui.popup_template import PopupTemplateDialog
        classes = popup.classes_from_layer(self.layer)
        dialog = PopupTemplateDialog(popup.PopupSettings(), classes, "GLOBAL Haskoning Cold Risk Index Map - Cold "
                                     "Days Below 0°C - SSP3-7.0 2041-2060", popup.raster_info(self.layer), [])
        dialog.show()
        QApplication.processEvents()
        dialog.mode_buttons[popup.GENERATE].click()                 # opened small, then Generate
        dialog.type_name.setText("Return Period")
        QApplication.processEvents()
        self.assertGreaterEqual(dialog.height(), dialog.sizeHint().height())
        title, type_row, value = (dialog.preview.title, dialog.preview.type_value, dialog.preview.value)
        self.assertGreaterEqual(title.height(), 2 * title.fontMetrics().height())   # wraps, not squashed
        self.assertLessEqual(title.geometry().bottom(), type_row.geometry().top())
        self.assertLess(type_row.geometry().bottom(), value.geometry().top())     # rows don't overlap
        screen = QGuiApplication.primaryScreen().availableGeometry()
        dialog.move(screen.left() + 10, screen.bottom() - 200)      # near the bottom of the screen
        dialog.ftl_toggle.click()
        QApplication.processEvents()
        self.assertTrue(screen.contains(dialog.frameGeometry()))    # Checks and buttons stay visible
        self.assertTrue(dialog.apply_button.isVisible())
        dialog.ftl_toggle.click()                                   # closed again: no empty band
        QApplication.processEvents()
        self.assertEqual(dialog.height(), max(dialog.sizeHint().height(), dialog.minimumSizeHint().height()))
        dialog.close()

if __name__ == "__main__":
    unittest.main()
