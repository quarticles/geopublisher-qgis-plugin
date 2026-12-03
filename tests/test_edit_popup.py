"""Editing a published layer's map popup from Layer Status: Graph's current template, the changes
before anything is sent, Replace on Graph, and GeoTIFF kept in the use cases."""

import unittest
from unittest import mock

from qgis_env import app

app()


from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import popup  # noqa: E402
from geopublisher.core.ftl.ftl_templates import GenerateFtlTemplates  # noqa: E402
from test_ftl import SLD_INTERVALS  # noqa: E402
from geopublisher.core.client import GraphClient, GraphError  # noqa: E402
from geopublisher.ui import layer_details  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402

OLD = '<#ftl output_format="JSON">\n[{\n    "key":"layerName",\n    "value":"Heat Days"\n},\n{\n    "key":"a",\n    "value":"1"\n}]\n'
NEW = OLD.replace('"value":"1"', '"value":"2"')


class CoreTest(unittest.TestCase):
    def test_diff(self):
        diff = popup.template_diff(OLD, NEW)
        self.assertEqual((diff.added, diff.removed, len(diff.hunks)), (1, 1, 1))
        marks = [row[0] for row in diff.hunks[0]]
        self.assertIn("-", marks)
        self.assertIn("+", marks)
        self.assertLess(len(diff.hunks[0]), len(NEW.splitlines()))            # only around the change
        whole = popup.template_diff(OLD, NEW, context=None)
        self.assertEqual(len(whole.hunks[0]), len(OLD.splitlines()) + 1)       # every line, the changed one twice
        self.assertFalse(popup.template_diff(OLD, OLD).changed)

    def test_diff_headings_name_one_templates_lines(self):
        """Each place's heading counts lines in one template: the new one's, or the old one's when
        the place only removes lines."""
        from geopublisher.ui.popup_diff import diff_lines
        old = "\n".join(f"line {n}" for n in range(1, 11))
        new = "\n".join(f"top {n}" for n in range(1, 21)) + "\n" + old.replace("line 9", "line nine")
        headings = [text for kind, text in diff_lines(popup.template_diff(old, new)) if kind == "@"]
        self.assertEqual(headings, ["Lines 1–22 of the new template", "Lines 27–30 of the new template"])
        headings = [text for kind, text in diff_lines(popup.template_diff(old, "")) if kind == "@"]
        self.assertEqual(headings, ["Lines 1–10 of the old template"])
        headings = [text for kind, text in diff_lines(popup.template_diff("a\nb", "a\nc")) if kind == "@"]
        self.assertEqual(headings, ["Lines 1–2 of the new template"])
        headings = [text for kind, text in diff_lines(popup.template_diff("a", "b")) if kind == "@"]
        self.assertEqual(headings, ["Line 1 of the new template"])

    def test_title(self):
        self.assertEqual(popup.template_title(OLD, "x"), "Heat Days")
        self.assertEqual(popup.template_title("<#-- none -->", "glb-hs"), "glb-hs")

    def test_title_of_a_generated_template(self):
        """process-data's generator writes the title as a parameter (TITLE), not in the row."""
        title = 'Earthquake "PGA", 475-Year \\ ${x}'
        text = GenerateFtlTemplates().build_value(title=title, type_name="PGA", nodata=[-9999])
        self.assertIn("${TITLE?json_string}", text)
        self.assertEqual(popup.template_title(text, "gem"), title)
        self.assertEqual(popup.template_title(text.replace("<#assign TITLE", "<#assign OTHER"), "gem"), "gem")

    def test_settings_of_a_generated_template(self):
        """Generate starts from what Graph's template was made with, so it gives the same template."""
        gen = GenerateFtlTemplates()
        text = gen.build_classified(title="Heat", type_name="Hazard", breaks=[20, 40], labels=["L", "M", "H"],
                                    nodata=[-9999], decimals=2)
        settings, nodata = popup.settings_from_template(text)
        self.assertEqual((settings.mode, settings.kind, settings.type_name, settings.decimals),
                         (popup.GENERATE, popup.CLASSIFIED, "Hazard", 2))
        self.assertEqual(nodata, [-9999])
        settings, nodata = popup.settings_from_template(
            gen.build_value(title="Heat", type_name="Depth", nodata=[], unit="m/s", decimals=0))
        self.assertEqual((settings.kind, settings.unit, settings.decimals, nodata), (popup.VALUE, "m/s", 0, []))
        settings, nodata = popup.settings_from_template(
            gen.build_categorical(title="Heat", type_name="Land", codes={"1": "Forest"}, nodata=[0]))
        self.assertEqual((settings.kind, settings.type_name, settings.decimals, nodata),
                         (popup.CATEGORICAL, "Land", 3, [0]))
        self.assertIsNone(popup.settings_from_template(OLD))                    # not generated: nothing to start from
        self.assertIsNone(popup.settings_from_template(""))

    def test_range_rows_kept_while_the_classes_match(self):
        """Graph's template's range row (RANGE_KEY, one RANGES entry per class) is kept while the
        style has as many classes; otherwise it's left out, and the warnings say so."""
        gen = GenerateFtlTemplates()
        text = gen.build_classified(title="Heat", type_name="Hazard", breaks=[20, 40], labels=["L", "M", "H"],
                                    nodata=[-9999], range_key="Range", ranges=["< 20", "20 - 40", "> 40"])
        settings, _nodata = popup.settings_from_template(text)
        self.assertEqual((settings.range_key, settings.ranges), ("Range", ["< 20", "20 - 40", "> 40"]))
        info = {"nodata": -9999.0, "type": "Float32", "bands": 1}
        same = popup.Classes(popup.CLASSIFIED, breaks=[20, 40], labels=["L", "M", "H"])
        self.assertEqual(popup.generate(settings, same, "Heat", info)[0], text)
        more = popup.Classes(popup.CLASSIFIED, breaks=[20, 40, 60], labels=["L", "M", "H", "X"])
        generated, warnings = popup.generate(settings, more, "Heat", info)
        self.assertEqual(popup.template_params(generated)["RANGE_KEY"], "")
        self.assertTrue(any("Range" in w and "4 classes" in w for w in warnings))
        plain = gen.build_classified(title="Heat", type_name="Hazard", breaks=[20], labels=["L", "H"], nodata=[])
        self.assertEqual(popup.settings_from_template(plain)[0].range_key, "")

    def _round_trip(self, text, classes):
        """Generate on the settings read from `text`: (template, warnings)."""
        settings, nodata = popup.settings_from_template(text)
        info = {"nodata": nodata or None, "type": "Float32", "bands": 1, "min": None, "max": None}
        return popup.generate(settings, classes, popup.template_title(text, "x"), info)

    def test_generate_gives_graphs_template_back(self):
        """Extra rows, the band and decimals above 6 that process-data's generator wrote are kept, so
        Generate on an unchanged template gives it back byte for byte."""
        gen = GenerateFtlTemplates()
        classes = popup.Classes(popup.CLASSIFIED, breaks=[20, 40], labels=["L", "M", "H"])
        codes = popup.Classes(popup.CATEGORICAL, codes={"1": "Forest", "2": "Water"})
        extras = [("Source", 'GEM "2024" \\ é'), ("Model", "v2")]
        for text, style in (
                (gen.build_classified(title="Heat", type_name="Hazard", breaks=[20, 40], labels=["L", "M", "H"],
                                      nodata=[-9999], band="Band1", extras=extras, decimals=7), classes),
                (gen.build_categorical(title="Land", type_name="Cover", codes={"1": "Forest", "2": "Water"},
                                       nodata=[0], band="Band1", extras=extras), codes),
                (gen.build_value(title="Depth", type_name="Depth", nodata=[-1], unit="m", band="b1",
                                 decimals=9, extras=[("Source", "X")]), popup.Classes(popup.VALUE)),
                (gen.build_value(title="Depth", type_name="Depth", nodata=[-1], unit="m", decimals=0),
                 popup.Classes(popup.VALUE))):
            generated, warnings = self._round_trip(text, style)
            self.assertEqual(generated, text)
            self.assertEqual(warnings, [])
        settings = popup.settings_from_template(gen.build_value(title="D", type_name="D", nodata=[], decimals=7))[0]
        self.assertEqual(settings.decimals, 7)

    def test_what_generate_cant_give_back_is_a_warning(self):
        """Spaces around the Type or unit, and a DECIMALS that isn't a power of ten, aren't written
        by Generate: the window's checks say so instead of changing them silently."""
        gen = GenerateFtlTemplates()
        text = gen.build_value(title="D", type_name=" Depth ", nodata=[], unit=" m", decimals=2)
        generated, warnings = self._round_trip(text, popup.Classes(popup.VALUE))
        self.assertEqual(popup.template_params(generated)["TYPE_NAME"], "Depth")
        self.assertTrue(any("“ Depth ”" in w and "spaces" in w for w in warnings), warnings)
        self.assertTrue(any("“ m”" in w and "spaces" in w for w in warnings), warnings)
        odd = text.replace("<#assign DECIMALS = 100>", "<#assign DECIMALS = 50>")
        generated, warnings = self._round_trip(odd, popup.Classes(popup.VALUE))
        self.assertTrue(any("DECIMALS" in w and "50" in w for w in warnings), warnings)
        for scale, decimals, kept in (("1000000000000000", 15, True), ("1" + "0" * 28, 15, False), ("0.1", 0, False)):
            settings = popup.settings_from_template(text.replace("DECIMALS = 100>", f"DECIMALS = {scale}>"))[0]
            self.assertEqual(settings.decimals, decimals)
            self.assertEqual(any("DECIMALS" in w for w in settings.unkept), not kept, settings.unkept)
        edited = gen.build_value(title="D", type_name="D", nodata=[], unit="m").replace(
            "</#if>\n]", '</#if>\n,{"key":"a","value":${x}}\n]')
        generated, warnings = self._round_trip(edited, popup.Classes(popup.VALUE))
        self.assertTrue(any("row" in w and "left out" in w for w in warnings), warnings)

    def test_publish_tab_settings_unchanged(self):
        """Settings not read from a template (the Publish tab) give the band and rows as before."""
        settings = popup.PopupSettings(popup.GENERATE, type_name="Depth", unit=" m ")
        info = {"nodata": None, "type": "Float32", "bands": 1}
        text, warnings = popup.generate(settings, popup.Classes(popup.VALUE), "D", info)
        self.assertEqual(text, GenerateFtlTemplates().build_value(title="D", type_name="Depth", nodata=[], unit="m"))
        self.assertFalse(any("spaces" in w for w in warnings))

    def test_every_nodata_value_kept(self):
        """A template with several nodata values (the raster's and the CR's) keeps them all, so none
        is printed as a number on Graph's map."""
        classes = popup.Classes(popup.CLASSIFIED, breaks=[20, 40], labels=["L", "M", "H"])
        settings = popup.PopupSettings(popup.GENERATE, type_name="Hazard")
        info = {"nodata": [-9999.0, 0.0], "type": "Float32", "bands": 1}
        text, warnings = popup.generate(settings, classes, "Heat", info)
        self.assertEqual(popup.template_params(text)["NODATA"], [-9999.0, 0.0])
        self.assertFalse(any("declares no nodata" in w for w in warnings))
        self.assertNotIn("0", popup.class_samples([-10.0, 10.0], {"nodata": [5.0, 0.0]}, 0))
        self.assertIn("-9999", popup.generate(settings, classes, "Heat", dict(info, nodata=-9999.0))[0])
        settings.kind = popup.CATEGORICAL
        codes = popup.Classes(popup.CATEGORICAL, codes={"0": "Water", "1": "Forest"})
        self.assertEqual([c for c, _v, _h in popup.examples(settings, codes, info)], ["1 · Forest", "No Data"])


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        self.graph.layers["dem"] = "raster"
        self.client = GraphClient(self.graph.url, "analyst1", "secret")
        self.client.sign_in()

    def test_replace(self):
        saved = self.client.set_layer_ftl("dem", OLD)
        self.assertEqual(self.graph.layer_ftl["dem"], OLD)
        self.assertEqual(saved["keywords"], ["GeoTIFF"])                       # Graph adds the use case
        self.assertIn(("PATCH", "/graph/api/v1/geopublisher/layers/dem/ftl"), self.graph.requests)

    def test_refused(self):
        with self.assertRaises(GraphError):
            self.client.set_layer_ftl("dem", "  ")                             # Graph can't remove one
        self.graph.layer_keywords["dem"] = ["selection:feature"]
        with self.assertRaisesRegex(GraphError, "selection:feature"):
            self.client.set_layer_ftl("dem", OLD)


class LayerStatusTest(unittest.TestCase):
    def setUp(self):
        from geopublisher.ui.layers_tab import LayersTab
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        self.graph.layers.update({"heat": "raster", "roads": "vector"})
        self.graph.layer_ftl["heat"] = OLD
        self.graph.layer_keywords["heat"] = ["GeoTIFF", "enrichment"]
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.tab = LayersTab()
        self.addCleanup(self.tab.detach)
        self.details = self.tab.details

    def _select(self, name):
        self.tab.table.selectRow([r["name"] for r in self.tab._rows].index(name))

    def _edit(self, texts, reviews):
        """Edit… with the window returning each of `texts` in turn (then Cancel) and the review
        answering `reviews`."""
        texts, reviews, opened = list(texts), list(reviews), []

        def window(dialog):
            opened.append(dialog)
            if not texts:
                return 0                                                       # then Cancel
            dialog.settings = popup.PopupSettings(popup.CUSTOM, text=texts.pop(0))
            return 1
        with mock.patch.object(layer_details.PopupTemplateDialog, "exec", window), \
                mock.patch.object(layer_details.PopupDiffDialog, "exec", lambda _d: reviews.pop(0)):
            self.details._edit_popup()
        return opened

    def test_section_for_rasters(self):
        self._select("heat")
        self.assertFalse(self.details.popup_box.isHidden())
        self.assertEqual(self.details.popup_summary.text(), f"Template · {len(OLD.splitlines())} lines")
        self._select("roads")
        self.assertTrue(self.details.popup_box.isHidden())                     # vectors: as on the Publish tab

    def test_generate_starts_from_graphs_template(self):
        """A template made by the generator: Generate gives it back (Type, decimals, nodata), not
        the defaults."""
        self.graph.styles.add("heat-classes")
        self.graph.style_bodies["heat-classes"] = SLD_INTERVALS
        self.graph.layer_style["heat"] = "heat-classes"
        current = GenerateFtlTemplates().build_classified(
            title="Heat Days", type_name="Hazard", breaks=[20, 40], labels=["Low", "Moderate", "High"],
            nodata=[-9999, 0], decimals=2, range_key="Range", ranges=["< 20", "20 - 40", "> 40"])
        self.graph.layer_ftl["heat"] = current
        self._select("heat")
        opened = []

        def window(dialog):
            opened.append(dialog)
            dialog.mode_buttons[popup.GENERATE].click()
            return len(opened) == 1                                            # a review: Back, then Cancel
        with mock.patch.object(layer_details.PopupTemplateDialog, "exec", window), \
                mock.patch.object(layer_details.PopupDiffDialog, "exec", lambda _d: 0):
            self.details._edit_popup()
        dialog = opened[0]
        self.assertEqual((dialog.type_name.text(), dialog.decimals.value(), dialog.kind.currentData()),
                         ("Hazard", 2, popup.CLASSIFIED))
        self.assertEqual(dialog.preview.title.text(), "Heat Days")
        self.assertEqual(dialog.editor.toPlainText(), current)
        self.assertIn("No changes", self.details.popup_message.text())
        dialog.example.setCurrentIndex(dialog.example.count() - 1)
        self.assertEqual(dialog.preview.value.text(), "No Data")

    def test_without_one(self):
        del self.graph.layer_ftl["heat"]
        self._select("heat")
        self.assertEqual(self.details.popup_summary.text(), "None: the web map's default popup")

    def test_older_graph(self):
        self.graph.stores_ftl = False
        self._select("heat")
        self.assertTrue(self.details.popup_box.isHidden())

    def test_replace_after_review(self):
        self._select("heat")
        opened = self._edit([NEW, NEW], [0, 1])                               # Back to Editing, then Replace
        self.assertEqual(len(opened), 2)
        self.assertEqual(opened[1].settings.text, NEW)                         # back where it was left
        self.assertEqual(opened[0].windowTitle(), "Map Popup — heat")
        self.assertTrue(opened[0].mode_buttons[popup.NONE].isHidden())          # Graph can't remove one
        self.assertEqual(opened[0].apply_button.text(), "Review Changes…")
        self.assertEqual(self.graph.layer_ftl["heat"], NEW)
        self.assertIn("Map popup replaced at", self.details.popup_message.text())

    def test_nothing_sent_without_replace(self):
        self._select("heat")
        self._edit([NEW], [0])
        with mock.patch.object(layer_details.PopupTemplateDialog, "exec", lambda _d: 0):
            self.details._edit_popup()                                         # cancelled in the window
        self._edit([OLD], [])                                                  # unchanged: no review
        self.assertIn("No changes", self.details.popup_message.text())
        self.assertNotIn(("PATCH", "/graph/api/v1/geopublisher/layers/heat/ftl"), self.graph.requests)

    def test_graph_refuses(self):
        self._select("heat")
        self._edit(["<#if x>broken"], [1])
        self.assertIn("could not be replaced", self.details.popup_message.text())
        self.assertIn("invalid ftl", self.details._popup_errors["heat"])
        self.assertEqual(self.graph.layer_ftl["heat"], OLD)

    def test_geotiff_locked(self):
        self._select("heat")
        chosen = []

        def picker(dialog):
            chosen.append(dict(dialog.locked))
            dialog.chosen = ["enrichment"]                                      # tries to drop GeoTIFF
            return 0
        with mock.patch.object(layer_details.KeywordPickerDialog, "exec", picker):
            self.details._edit_keywords()
        self.assertIn("GeoTIFF", chosen[0])
        del self.graph.layer_ftl["heat"]
        self.details.forget_styles()
        self._select("roads")
        self._select("heat")
        with mock.patch.object(layer_details.KeywordPickerDialog, "exec", picker):
            self.details._edit_keywords()
        self.assertEqual(chosen[1], {})                                        # no popup: not locked

    def test_editing_use_cases_keeps_geotiff_with_a_popup(self):
        """Graph's keyword update replaces the whole list and doesn't add GeoTIFF back, so a layer
        with a map popup keeps it whatever the picker returns."""
        self._select("heat")

        def picker(dialog):
            self.assertEqual((dialog.kind, dialog.has_template), ("raster", True))
            dialog.chosen = ["hazardlookup"]
            return 1
        with mock.patch.object(layer_details.KeywordPickerDialog, "exec", picker):
            self.details._edit_keywords()
        self.assertEqual(self.graph.layer_keywords["heat"], ["hazardlookup", "GeoTIFF"])

class DiffDialogTest(unittest.TestCase):
    def test_changes_and_whole(self):
        from geopublisher.ui.popup_diff import PopupDiffDialog
        dialog = PopupDiffDialog("heat", "geopublisher", OLD, NEW)
        self.assertIn("+1", dialog.counts.text())
        self.assertIn("−1", dialog.counts.text())
        text = dialog.view.toPlainText()
        self.assertIn('−     "value":"1"', text)
        self.assertIn('+     "value":"2"', text)
        self.assertLess(text.count("\n"), len(NEW.splitlines()))
        self.assertGreater(len(dialog.view.extraSelections()), 2)                # heading, − and + rows coloured
        dialog.view_buttons["whole"].click()
        self.assertIn("<#ftl", dialog.view.toPlainText())
        self.assertTrue(dialog.replace_button.isDefault())
        self.assertIn("a new map popup", PopupDiffDialog("heat", "", "", NEW).counts.text())


if __name__ == "__main__":
    unittest.main()
