"""Use cases by goal: the table, what is sent to Graph, the checks, and the picker."""

import unittest

from qgis_env import app

app()

from qgis.PyQt.QtWidgets import QAbstractButton, QLabel, QWidget  # noqa: E402

from geopublisher.core import rules  # noqa: E402

def offered_keywords_in(text):
    """The offered keywords written in `text` (people see names, not keywords). `point` and
    `enrichment` are also plain words, so only the others can be told apart in a sentence."""
    words = set(text.replace(",", " ").replace("(", " ").replace(")", " ").split())
    return sorted(k for k in rules.USE_CASE if k in words and k not in ("point", "enrichment")) + (
        ["sends"] if "sends" in words else [])


RISK, ADDITIONAL, LOCAL = ("pdf:hazardlookup:global:risk", "pdf:hazardlookup:global:additional",
                           "pdf:hazardlookup:local")


class TableTest(unittest.TestCase):
    def test_groups_and_keywords(self):
        by_group = {}
        for use_case in rules.USE_CASES:
            by_group.setdefault(use_case.group, []).append(use_case.keyword)
        self.assertEqual(list(by_group), ["Map", "Point hazard lookup", "Points enrichment", "PDF report"])
        self.assertEqual(by_group["Map"], ["point", "selection:feature"])
        self.assertEqual(by_group["Point hazard lookup"], ["hazardlookup"])
        self.assertEqual(by_group["Points enrichment"], ["enrichment"])
        self.assertEqual(by_group["PDF report"], [RISK, ADDITIONAL, LOCAL])     # Graph's priority order

    def test_every_use_case_is_described(self):
        for use_case in rules.USE_CASES:
            self.assertTrue(use_case.label and use_case.help and use_case.short and use_case.needs, use_case.keyword)
            self.assertTrue(set(use_case.kinds) <= {"raster", "vector"})
        self.assertEqual(rules.USE_CASE["point"].kinds, ("vector",))
        self.assertEqual(rules.USE_CASE["selection:feature"].kinds, ("vector",))
        self.assertEqual(rules.USE_CASE["hazardlookup"].kinds, ("raster", "vector"))

    def test_the_docs_table_agrees(self):
        import os
        path = os.path.join(os.path.dirname(__file__), "..", "docs", "reference", "use-cases.md")
        with open(path, encoding="utf-8") as f:
            rows = [line for line in f if line.startswith("| ") and "`" in line]
        for use_case in rules.USE_CASES:
            row = next((r for r in rows if f"| `{use_case.keyword}` |" in r), "")
            self.assertIn(f"| {use_case.group} | {use_case.label} |", row, use_case.keyword)
            self.assertIn(f"| {use_case.help} | {use_case.needs} |", row, use_case.keyword)

    def test_hidden_and_popup_keywords_are_not_offered(self):
        offered = {u.keyword for u in rules.USE_CASES}
        for keyword in ("GeoTIFF", "features", "selection", "portfolio"):
            self.assertNotIn(keyword, offered)


class KeywordsTest(unittest.TestCase):
    def test_order_keeps_other_keywords_as_they_were(self):
        self.assertEqual(rules.ordered_keywords(["legacy", "GeoTIFF", "hazardlookup", "portfolio", "legacy",
                                                 "", "point"]),
                         ["point", "hazardlookup", "legacy", "GeoTIFF", "portfolio"])
        self.assertEqual(rules.other_keywords(["point", "legacy", "GeoTIFF", "selection"]),
                         ["legacy", "GeoTIFF", "selection"])

    def test_case_is_kept(self):
        self.assertEqual(rules.other_keywords(["HazardLookup", "geotiff"]), ["HazardLookup", "geotiff"])

    def test_one_pdf_section_and_it_needs_the_lookup(self):
        self.assertEqual(rules.pdf_section(["enrichment", LOCAL, RISK]), RISK)      # the one Graph uses
        self.assertEqual(rules.pdf_section(["enrichment"]), "")
        self.assertEqual(rules.with_pdf_section(["enrichment", LOCAL, "legacy"], ADDITIONAL),
                         ["hazardlookup", "enrichment", ADDITIONAL, "legacy"])
        self.assertEqual(rules.with_pdf_section(["hazardlookup", LOCAL], ""), ["hazardlookup"])

    def test_geotiff_follows_the_template(self):
        self.assertEqual(rules.with_popup_keyword(["hazardlookup"], True), ["hazardlookup", "GeoTIFF"])
        self.assertEqual(rules.with_popup_keyword(["GeoTIFF", "hazardlookup"], True), ["hazardlookup", "GeoTIFF"])
        self.assertEqual(rules.with_popup_keyword(["GeoTIFF", "legacy"], False), ["legacy"])

    def test_names_for_people(self):
        self.assertEqual(rules.short_label("hazardlookup"), "Point hazard lookup")
        self.assertEqual(rules.short_label("legacy"), "legacy")


class ProblemsTest(unittest.TestCase):
    def levels(self, keywords, kind, has_template):
        return [level for level, _text in rules.use_case_problems(keywords, kind, has_template)]

    def test_selection_with_a_template_is_refused(self):
        found = rules.use_case_problems(["selection:feature"], "vector", True)
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn("Select portfolio sites by clicking a shape", found[0][1])
        self.assertEqual(self.levels(["selection:feature"], "vector", False), [])

    def test_more_than_one_pdf_section(self):
        found = rules.use_case_problems(["hazardlookup", RISK, LOCAL], "raster", True)
        self.assertEqual([level for level, _ in found], ["error"])
        self.assertIn("Global risk score", found[0][1])

    def test_lookup_without_a_template(self):
        for keyword in ("hazardlookup", "enrichment", RISK):
            self.assertEqual(self.levels([keyword], "raster", False), ["warning"], keyword)
            self.assertEqual(self.levels([keyword], "raster", True), [], keyword)
            self.assertEqual(self.levels([keyword], "raster", None), [], keyword)    # can't tell: no warning
        found = rules.use_case_problems(["hazardlookup", "enrichment"], "raster", False)
        self.assertEqual(len(found), 1)                                            # one line for all of them
        self.assertIn("Error", found[0][1])

    def test_map_use_cases_on_a_raster(self):
        found = rules.use_case_problems(["point", "selection:feature"], "raster", False)
        self.assertEqual([level for level, _ in found], ["warning", "warning"])
        self.assertIn("no effect", found[0][1])
        self.assertEqual(self.levels(["point"], "vector", False), [])

    def test_messages_name_use_cases_not_keywords(self):
        everything = list(rules.USE_CASE)
        for kind, has_template in (("raster", True), ("raster", False), ("vector", True)):
            for _level, text in rules.use_case_problems(everything, kind, has_template):
                self.assertEqual(offered_keywords_in(text), [], text)
        for text in rules.template_conflicts(everything):
            self.assertEqual(offered_keywords_in(text), [], text)

    def test_every_group_says_what_it_is_for(self):
        self.assertEqual(sorted(rules.GROUP_HELP), sorted(rules.GROUPS))
        self.assertTrue(all(rules.GROUP_HELP.values()))

    def test_template_conflicts(self):
        self.assertEqual(len(rules.template_conflicts(["selection:feature"])), 1)
        self.assertEqual(rules.template_conflicts(["hazardlookup"]), [])


class PickerTest(unittest.TestCase):
    def picker(self, selected, **kw):
        from geopublisher.ui.keyword_picker import KeywordPickerDialog
        picker = KeywordPickerDialog(selected, **kw)
        self.addCleanup(picker.deleteLater)
        return picker

    def test_groups(self):
        picker = self.picker([], kind="vector")
        self.assertEqual(picker.group_titles(), ["Map", "Point hazard lookup", "Points enrichment", "PDF report"])
        self.assertEqual(picker.boxes["point"].text(), "Clickable points when zoomed in")
        texts = [label.text() for label in picker.findChildren(QLabel)]
        for group, help_text in rules.GROUP_HELP.items():
            self.assertIn(help_text, texts, group)                                 # what each group is for
        self.assertEqual([b.text() for b in picker.pdf_buttons()],
                         ["Not in the report", "Global risk score", "Global additional", "Local"])
        self.assertIn("v2", picker.pdf_note.text())

    def test_no_keywords_shown_except_other_keywords(self):
        picker = self.picker(list(rules.USE_CASE) + ["legacy"], kind="vector", has_template=True)
        shown = [w.text() for w in picker.findChildren(QLabel) + picker.findChildren(QAbstractButton)]
        shown += [w.toolTip() for w in picker.findChildren(QWidget)]
        self.assertEqual(offered_keywords_in(" ".join(shown)), [])
        self.assertIn("legacy", [b.text() for b in picker.other_boxes.values()])     # no name for it: as it is

    def test_fits_a_narrow_window(self):
        """At its narrowest the window still shows every option whole, whatever the system font."""
        from qgis.PyQt.QtWidgets import QApplication
        self.assertLessEqual(self.picker([]).minimumWidth(), 480)                 # compact at the usual size
        font = QApplication.font()
        for points in (font.pointSizeF(), font.pointSizeF() + 3):            # Linux fonts run wider
            bigger = type(font)(font)
            bigger.setPointSizeF(points)
            QApplication.setFont(bigger)
            self.addCleanup(QApplication.setFont, font)
            picker = self.picker(["hazardlookup", "legacy"], kind="raster", has_template=False)
            picker.resize(picker.minimumWidth(), 500)
            picker.show()
            self.addCleanup(picker.close)
            content = picker.scroll.widget()
            self.assertLessEqual(content.minimumSizeHint().width(), picker.scroll.viewport().width(), points)

    def test_ticks_send_keywords(self):
        picker = self.picker([], kind="vector")
        picker.boxes["point"].setChecked(True)
        picker.boxes["enrichment"].setChecked(True)
        self.assertEqual(picker.chosen, ["point", "enrichment"])
        picker.boxes["point"].setChecked(False)
        self.assertEqual(picker.chosen, ["enrichment"])

    def test_pdf_section_is_one_choice_and_ticks_the_lookup(self):
        picker = self.picker([], kind="raster")
        picker.pdf_button(LOCAL).setChecked(True)
        self.assertTrue(picker.boxes["hazardlookup"].isChecked())
        self.assertEqual(picker.chosen, ["hazardlookup", LOCAL])
        picker.pdf_button(RISK).setChecked(True)
        self.assertEqual(picker.chosen, ["hazardlookup", RISK])
        picker.pdf_button("").setChecked(True)
        self.assertEqual(picker.chosen, ["hazardlookup"])

    def test_old_layer_with_two_sections_keeps_the_one_graph_uses(self):
        picker = self.picker(["hazardlookup", LOCAL, RISK], kind="raster", has_template=True)
        self.assertTrue(picker.pdf_button(RISK).isChecked())
        self.assertEqual(picker.chosen, ["hazardlookup", RISK])
        self.assertIn("more than one", picker.pdf_note.text())

    def test_other_keywords_are_kept_and_can_be_removed(self):
        picker = self.picker(["selection", "legacy", "point"], kind="vector")
        self.assertEqual(sorted(picker.other_boxes), ["legacy", "selection"])
        self.assertTrue(all(b.isChecked() for b in picker.other_boxes.values()))
        self.assertEqual(picker.chosen, ["point", "selection", "legacy"])
        picker.other_boxes["legacy"].setChecked(False)                       # removed on purpose
        self.assertEqual(picker.chosen, ["point", "selection"])
        self.assertTrue(self.picker([], kind="vector").other_group.isHidden())

    def test_locked_keyword_stays(self):
        picker = self.picker(["enrichment"], locked={"GeoTIFF": "Kept while the layer has a map popup."})
        self.assertIn("GeoTIFF", picker.chosen)
        box = picker.other_boxes["GeoTIFF"]
        self.assertFalse(box.isEnabled())
        self.assertEqual(box.toolTip(), "Kept while the layer has a map popup.")

    def test_vector_only_use_cases_on_a_raster(self):
        picker = self.picker([], kind="raster")
        self.assertFalse(picker.boxes["point"].isEnabled())
        self.assertFalse(picker.boxes["selection:feature"].isEnabled())
        picker = self.picker(["point"], kind="raster")                       # already on: can be removed
        self.assertTrue(picker.boxes["point"].isEnabled())

    def test_problems_shown_and_errors_block_apply(self):
        picker = self.picker([], kind="vector", has_template=True)
        picker.boxes["selection:feature"].setChecked(True)
        self.assertIn("Select portfolio sites", picker.problems.text())
        self.assertFalse(picker.apply_button.isEnabled())
        picker.boxes["selection:feature"].setChecked(False)
        self.assertTrue(picker.apply_button.isEnabled())
        picker = self.picker(["hazardlookup"], kind="raster", has_template=False)
        self.assertIn("Error", picker.problems.text())
        self.assertTrue(picker.apply_button.isEnabled())                     # a warning doesn't block


class FieldTest(unittest.TestCase):
    def test_chips_show_short_labels(self):
        from geopublisher.ui.keyword_picker import UseCasesField
        field = UseCasesField()
        self.addCleanup(field.deleteLater)
        field.set_selected(["enrichment", "legacy", "point"])
        self.assertEqual(field.selected(), ["point", "enrichment", "legacy"])
        chips = [field.chips.itemAt(i).widget() for i in range(field.chips.count())]
        self.assertEqual(chips[0].text(), "Clickable points  ✕")
        self.assertIn("Clickable points when zoomed in", chips[0].toolTip())
        self.assertEqual(offered_keywords_in(" ".join(c.toolTip() for c in chips)), [])
        self.assertEqual(chips[2].text(), "legacy  ✕")


if __name__ == "__main__":
    unittest.main()
