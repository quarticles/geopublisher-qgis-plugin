"""Smoke tests for the dialogs: they build, prefill and enable Publish at the right time."""

import unittest
from unittest import mock

from qgis_env import app, close_widget

app()

from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QMessageBox  # noqa: E402

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core.client import GraphError, recent_problems  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402
from geopublisher.ui.layer_access import LayerAccess  # noqa: E402
from geopublisher.ui.layers_tab import LayersTab  # noqa: E402
from geopublisher.ui.publish_tab import PublishTab  # noqa: E402
from test_publish import make_vector_layer  # noqa: E402


def show_layers_tab(tab):
    """Show the Layers tab as the dock does, with the titles' background task run here instead of
    in QGIS's task manager."""
    from geopublisher.ui import layers_tab
    with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
        tab.set_active(True)
    tab.heartbeat.stop()
    task = tab._titles_task
    if task is not None:
        task.finished(task.run())
    return task


def answer_unpublish(seen, tick=None, button=QMessageBox.StandardButton.Yes):
    """Answer the Unpublish confirmation with `button`, after setting its checkbox to `tick`
    (None: leave it). Appends (text, checkbox text or None, ticked) to `seen`."""
    def exec_(box):
        check = box.checkBox()
        if check is not None and tick is not None:
            check.setChecked(tick)
        seen.append((box.text(), check.text() if check else None, bool(check and check.isChecked())))
        box.button(button).click()
        return 0
    return mock.patch.object(QMessageBox, "exec", exec_)


class UnpublishMapLayersTest(unittest.TestCase):
    """Unpublish offers to remove the project's layers that show the Graph layer (Add to map's or
    added by hand); they go only after Graph has unpublished it. Graph's map serves the layer as
    <publishing workspace>:<name> (FakeGraph's workspace is GRAPHVECTOR); another workspace's layer
    with the same name isn't this one."""

    def setUp(self):
        from geopublisher.core import settings
        from geopublisher.ui import add_to_map
        self.graph = FakeGraph()
        session_module.SESSION = None
        self.graph.layers.update({"timis-dem": "raster", "roads": "vector"})
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem", "OTHER:timis-dem", "GRAPHVECTOR:roads"]
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        server = session_module.session().client.server_url
        authcfg = settings.save_wms_token(server, "WMS-TOKEN")
        project = QgsProject.instance()
        self.showing = [QgsRasterLayer(add_to_map.wms_uri(server, n, authcfg), t, "wms")
                        for n, t in (("GRAPHVECTOR:timis-dem", "Timiș DEM"), ("timis-dem", "DEM copy"))]
        self.roads = QgsRasterLayer(add_to_map.wms_uri(server, "GRAPHVECTOR:roads", authcfg), "roads", "wms")
        self.theirs = QgsRasterLayer(add_to_map.wms_uri(server, "OTHER:timis-dem", authcfg), "Their DEM", "wms")
        self.source = make_vector_layer()                                  # the layer it was published from
        project.addMapLayers(self.showing + [self.roads, self.theirs, self.source])
        self.tab = LayersTab()
        self.tab.table.selectRow([self.tab.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                                  for r in range(self.tab.table.rowCount())].index("timis-dem"))

    def tearDown(self):
        self.tab.detach()
        QgsProject.instance().removeAllMapLayers()
        self.graph.close()

    def _left(self):
        return sorted(layer.name() for layer in QgsProject.instance().mapLayers().values())

    def test_lists_and_removes_them(self):
        seen = []
        with answer_unpublish(seen):
            self.tab._unpublish()
        text, check, ticked = seen[0]
        self.assertIn("Timiș DEM", text)
        self.assertIn("DEM copy", text)
        self.assertNotIn("roads", text)
        self.assertNotIn("Their DEM", text)                    # another workspace's timis-dem
        self.assertEqual((check, ticked), ("Also remove 2 layers from this project", True))
        self.assertNotIn("timis-dem", self.graph.layers)
        self.assertEqual(self._left(), sorted(["Their DEM", "roads", self.source.name()]))

    def test_untick_keeps_them(self):
        with answer_unpublish([], tick=False):
            self.tab._unpublish()
        self.assertNotIn("timis-dem", self.graph.layers)
        self.assertEqual(self._left(), sorted(["DEM copy", "Their DEM", "Timiș DEM", "roads", self.source.name()]))

    def test_cancel_keeps_everything(self):
        with answer_unpublish([], button=QMessageBox.StandardButton.Cancel):
            self.tab._unpublish()
        self.assertIn("timis-dem", self.graph.layers)
        self.assertEqual(len(self._left()), 5)

    def test_failed_unpublish_removes_nothing(self):
        del self.graph.layers["timis-dem"]                                 # Graph answers 404
        with answer_unpublish([]):
            self.tab._unpublish()
        self.assertIn("Could not unpublish timis-dem", self.tab.error.text())
        self.assertEqual(len(self._left()), 5)

    def test_no_checkbox_when_nothing_shows_it(self):
        QgsProject.instance().removeMapLayers([layer.id() for layer in self.showing])
        seen = []
        with answer_unpublish(seen):
            self.tab._unpublish()
        self.assertIsNone(seen[0][1])
        self.assertNotIn("timis-dem", self.graph.layers)

    def test_one_layer(self):
        QgsProject.instance().removeMapLayer(self.showing[1].id())
        seen = []
        with answer_unpublish(seen):
            self.tab._unpublish()
        self.assertEqual(seen[0][1], "Also remove 1 layer from this project")
        self.assertEqual(self._left(), sorted(["Their DEM", "roads", self.source.name()]))


class UiTest(unittest.TestCase):
    def setUp(self):
        self.graph = FakeGraph()
        session_module.SESSION = None
        self.iface = mock.MagicMock()
        self.layer = make_vector_layer()
        QgsProject.instance().addMapLayer(self.layer)

        confirm = mock.patch.object(PublishTab, "_confirm", return_value=True)   # "Commit Publish"
        self.confirm = confirm.start()
        self.addCleanup(confirm.stop)

    def tearDown(self):
        QgsProject.instance().removeAllMapLayers()
        self.graph.close()

    def test_a_detached_tab_ignores_the_project(self):
        """A tab that's gone (detached, not yet deleted) doesn't follow the project's layers or the
        session: each layer change would otherwise check that layer against Graph."""
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        QgsProject.instance().removeAllMapLayers()
        tab = PublishTab(self.iface)
        self.addCleanup(close_widget, tab)
        tab.detach()
        tab.detach()                                                  # twice is fine
        with mock.patch.object(session_module.Session, "azure_files") as azure:
            QgsProject.instance().addMapLayer(make_vector_layer())    # the layer box picks it
            tab._selection_timer.start()
            tab._selection_timer.timeout.emit()
        self.assertEqual(tab.name.text(), "")                         # not filled in from the layer
        azure.assert_not_called()

    def test_detach_after_the_session_was_replaced(self):
        tab = PublishTab(self.iface)
        self.addCleanup(close_widget, tab)
        session_module.SESSION = None                                 # a new session (sign-in elsewhere)
        tab.detach()                                                  # disconnects from its own one

    def test_commit_publish_card(self):
        """Graph's "Commit Publish?" card: name, workspace and kind on top, a section per part of
        the setup, the Checks' warnings, Commit Publish as the default button."""
        from qgis.PyQt.QtWidgets import QLabel
        from geopublisher.ui.publish_tab import ConfirmPublishDialog
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        tab = PublishTab(self.iface)
        self.addCleanup(close_widget, tab)
        tab.select_layer(self.layer)
        tab.target_srid.setText("3857")
        sections = tab._sections()
        self.assertEqual([title for title, _rows in sections], ["Data", "Layer", "Style and display"])
        data = {row[0]: row[1:] for row in sections[0][1]}
        self.assertEqual(data["EPSG"], ("4326 → 3857", "Will be reprojected from EPSG:4326 to EPSG:3857."))
        self.assertEqual(dict(sections[1][1])["Use cases"], ())

        dialog = ConfirmPublishDialog("natura-2000", "graphvector", "vector",
                                      sections, ["12 features have no geometry and won't show on the map."], tab)
        texts = [label.text() for label in dialog.findChildren(QLabel)]
        for expected in ("natura-2000", "graphvector", "Vector", "DATA", "LAYER", "STYLE AND DISPLAY",
                         "4326 → 3857", "None"):
            self.assertIn(expected, texts)
        self.assertIn("1 warning in Checks", dialog.warnings.text())
        self.assertIn("no geometry", dialog.warnings.text())
        self.assertTrue(dialog.commit_button.isDefault())
        self.assertIsNone(ConfirmPublishDialog("x", "ws", "raster", sections, [], tab).warnings)

    def test_commit_publish_use_case_chips(self):
        from qgis.PyQt.QtWidgets import QLabel
        from geopublisher.ui.publish_tab import ConfirmPublishDialog
        dialog = ConfirmPublishDialog("dem", "ws", "raster", [("Layer", [("Use cases", ("portfolio", "features"))])])
        texts = [label.text() for label in dialog.findChildren(QLabel)]
        self.assertIn("portfolio", texts)
        self.assertIn("features", texts)
        self.assertNotIn("None", texts)

    def test_publish_prefills_and_validates(self):
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(self.layer)
        self.assertEqual(dialog.name.text(), "natura-2000")
        self.assertEqual(dialog.title.text(), "Natura 2000")
        self.assertEqual(dialog.heading.text(), "Publish a Vector")
        self.assertTrue(dialog.kind_buttons["vector"].isChecked())
        self.assertTrue(dialog._validate())
        self.assertEqual([dialog.style_combo.itemText(i) for i in range(dialog.style_combo.count())],
                         ["This layer's QGIS style", "polygon-blue"])

        self.graph.layers["natura-2000"] = "vector"
        session_module.session().refresh_layers()
        self.assertFalse(dialog._validate())
        self.assertIn("already published", dialog.name_hint.text())

        dialog.name.setText("Bad_Name")
        self.assertFalse(dialog._validate())
        dialog.name.setText("natura-2000-v2")
        self.assertTrue(dialog._validate())

        dialog.name.setText("")                                     # Publish shows what's missing
        dialog._publish()
        self.assertIsNone(dialog.task)
        self.confirm.assert_not_called()
        self.assertIn("Name is required.", dialog.name_hint.text())
        self.assertEqual(dialog.form_error.text(), "Fix the highlighted fields before publishing.")
        dialog.detach()

    def test_vector_table_too_long_for_graph_blocks_publish(self):
        """Graph accepts a 63-character name but its import refuses the <workspace>_<name> table
        it makes from it (over 63): Publish says so instead of failing after minutes."""
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(dialog.detach)
        dialog.select_layer(self.layer)
        name = "ch-seismic-zones-sia261-seismic-zones-sia261-test-applied-style"
        dialog.name.setText(name)
        self.assertFalse(dialog._validate())
        self.assertIn("Shorten the Name, or type a shorter Target Table.", dialog.name_hint.text())
        self.assertIn("has 75 characters", dialog.target_table_hint.text())   # graphvector_ + 63
        dialog._publish()
        self.assertIsNone(dialog.task)
        self.confirm.assert_not_called()

        dialog.target_table.setText("seismic_zones_sia261")             # a shorter table: fine
        self.assertTrue(dialog._validate())
        dialog.target_table.setText("x" * 64)
        self.assertFalse(dialog._validate())
        self.assertIn("Type a shorter Target Table.", dialog.target_table_hint.text())

    def test_vector_name_suggested_fits_the_table(self):
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.layer.setName("ch-seismic-zones-sia261-seismic-zones-sia261-test-applied-style")
        dialog = PublishTab(self.iface)
        self.addCleanup(dialog.detach)
        dialog.select_layer(self.layer)
        self.assertEqual(dialog.name.text(), "ch-seismic-zones-sia261-seismic-zones-sia261-test")
        self.assertTrue(dialog._validate())

    def _style_search_tab(self):
        self.graph.styles = {"polygon-blue", "line-red", "Blue-Points"}
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        tab = PublishTab(self.iface)
        self.addCleanup(tab.detach)
        tab.select_layer(self.layer)
        return tab

    @staticmethod
    def _matches(tab, text):
        completer = tab.style_combo.completer()
        completer.setCompletionPrefix(text)
        model = completer.completionModel()
        return [model.index(row, 0).data() for row in range(model.rowCount())]

    def test_style_search_filters_by_name(self):
        """Typing in Style lists the styles whose name contains the text, in any case."""
        tab = self._style_search_tab()
        combo = tab.style_combo
        self.assertTrue(combo.isEditable())
        self.assertEqual(combo.lineEdit().placeholderText(), "Search styles")
        self.assertEqual(combo.currentText(), "This layer's QGIS style")
        self.assertEqual(self._matches(tab, "BLUE"), ["Blue-Points", "polygon-blue"])
        self.assertEqual(self._matches(tab, "red"), ["line-red"])
        self.assertEqual(self._matches(tab, "qgis"), ["This layer's QGIS style"])
        self.assertEqual(self._matches(tab, "nothing"), [])

    def test_style_search_pick_chooses_the_style(self):
        """Picking a match chooses that style, as choosing it from the list does."""
        from qgis.PyQt.QtCore import QModelIndex
        tab = self._style_search_tab()
        combo = tab.style_combo
        picked = []
        combo.activated.connect(picked.append)
        completer = combo.completer()
        completer.setCompletionPrefix("red")
        completer.activated[QModelIndex].emit(completer.completionModel().index(0, 0))
        self.assertEqual(combo.currentData(), "line-red")
        self.assertEqual(combo.currentText(), "line-red")
        self.assertEqual(picked, [combo.findData("line-red")])
        self.assertEqual(dict(tab._sections()[2][1])["Style"], "line-red")

    def test_style_search_text_is_never_the_style(self):
        """Text that names no style is not chosen: the chosen style stays and the box shows it again."""
        from qgis.PyQt.QtTest import QTest
        tab = self._style_search_tab()
        combo = tab.style_combo
        combo.setCurrentIndex(combo.findData("polygon-blue"))
        picked = []
        combo.activated.connect(picked.append)
        combo.lineEdit().setText("no-such-style")
        QTest.keyClick(combo.lineEdit(), Qt.Key.Key_Return)
        self.assertEqual(combo.count(), 4)                       # nothing added
        self.assertEqual(combo.currentData(), "polygon-blue")
        self.assertEqual(picked, [])
        self.assertEqual(dict(tab._sections()[2][1])["Style"], "polygon-blue")
        combo.lineEdit().setText("no-such")
        combo.lineEdit().editingFinished.emit()                  # focus out
        self.assertEqual(combo.currentText(), "polygon-blue")
        self.assertTrue(tab._validate())

        session_module.session().styles_changed.emit()           # the list is read again
        self.assertEqual(combo.currentData(), "polygon-blue")
        self.assertEqual(combo.currentText(), "polygon-blue")

    def test_vector_projection_and_table(self):
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(self.layer)
        self.assertEqual(dialog.source_srid.text(), "4326")          # from the layer
        self.assertEqual(dialog.target_srid.text(), "3857")
        self.assertEqual(dialog.target_table.placeholderText(), "graphvector_natura_2000")   # as Graph names it
        dialog.target_table.setText("My-Table")
        self.assertEqual(dialog.target_table_hint.text(), "The server names the table my_table.")
        self.assertIn(("Target Table", "my_table"), dialog._summary())
        dialog.target_table.clear()
        self.assertTrue(dialog.srs.isHidden())
        self.assertTrue(dialog.input_layer.isHidden())              # only for GeoPackages in Azure

        self.assertIn("reprojected from EPSG:4326 to EPSG:3857", dialog.checks_details.text())
        dialog.target_srid.setText("2154")
        self.assertIn("reprojected from EPSG:4326 to EPSG:2154", dialog.checks_details.text())
        dialog.target_srid.setText("EPSG 2154")
        self.assertFalse(dialog._validate())
        self.assertIn("bare EPSG code", dialog.epsg_hint.text())
        dialog.target_srid.setText("4326")
        self.assertNotIn("reprojected", dialog.checks_details.text())   # already in that CRS
        dialog.target_table.setText("natura_sites")
        rows = dict(dialog._summary())
        self.assertEqual((rows["EPSG"], rows["Target Table"], rows["Style"]),
                         ("4326", "natura_sites", "This layer's QGIS style"))

        from geopublisher.core import publisher
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()
        self.confirm.assert_called_once()
        self.assertTrue(dialog.task.run(), dialog.task.error)
        upload = dict(self.graph.last_upload["fields"])
        self.assertEqual((upload["target_srid"], upload["target_table"]), ("4326", "natura_sites"))
        self.assertNotIn("source_srid", upload)                     # the GeoPackage says its CRS
        dialog.detach()

    def test_publish_only_selected_features(self):
        import os
        import tempfile
        from osgeo import ogr
        from qgis.core import QgsFeature, QgsGeometry
        layer = QgsVectorLayer("Point?crs=EPSG:3857&field=n:integer", "Stations", "memory")
        features = []
        for i in range(5):
            feature = QgsFeature(layer.fields())
            feature.setAttributes([i])
            feature.setGeometry(QgsGeometry.fromWkt(f"POINT({i} {i})"))
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        QgsProject.instance().addMapLayer(layer)
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(layer)
        self.assertTrue(dialog.selected_only.isHidden())             # nothing selected yet

        ids = sorted(layer.allFeatureIds())
        layer.selectByIds(ids[1:3])
        dialog._selection_timer.timeout.emit()                       # the selection settled
        self.assertFalse(dialog.selected_only.isHidden())
        self.assertFalse(dialog.selected_only.isChecked())           # unticked, as in QGIS
        self.assertEqual(dialog.selected_only.text(), "Only selected features (2 of 5)")
        self.assertIn("2 features are selected; tick Only selected features", dialog.checks_details.text())

        dialog.name.setText("stations")
        dialog.selected_only.setChecked(True)
        self.assertIn("Ready · 2 selected of 5 features", dialog.checks_label.text())
        self.assertEqual(dict(dialog._summary())["Features"], "2 selected of 5")

        layer.removeSelection()                                      # ticked, but nothing selected
        dialog._selection_timer.timeout.emit()
        self.assertFalse(dialog.selected_only.isHidden())
        self.assertIn("No features are selected", dialog.checks_label.text())
        self.assertFalse(dialog.publish_button.isEnabled())
        layer.selectByIds(ids[1:3])
        dialog._selection_timer.timeout.emit()

        from geopublisher.core import publisher
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()
        layer.selectByIds(ids)                                       # later selections don't count
        self.assertTrue(dialog.task.run(), dialog.task.error)
        _filename, data = next(iter(self.graph.last_upload["files"].values()))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "upload.gpkg")
            with open(path, "wb") as f:
                f.write(data)
            source = ogr.Open(path)
            self.assertEqual(sorted(f.GetField("n") for f in source.GetLayer(0)), [1, 2])
            source = None
        self.assertIn("2 selected of 5 features", dialog._layer_summary)
        dialog.detach()
        QgsProject.instance().removeMapLayer(layer.id())

    def test_style_and_selection_changes_dont_read_the_features_again(self):
        """Checking up to 100,000 geometries takes a while: a style edit, or a selection change while
        all features are published, keeps the last check's counts. Choosing the layer, or a selection
        that is published, checks them again."""
        from qgis.PyQt.QtGui import QColor
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        tab = PublishTab(self.iface)
        self.addCleanup(close_widget, tab)
        tab.select_layer(self.layer)                                  # a valid polygon and a bow tie
        self.assertIn("1 invalid geometries will be repaired", tab.checks_details.text())
        ids = sorted(self.layer.allFeatureIds())
        with mock.patch.object(self.layer, "getFeatures", wraps=self.layer.getFeatures) as read:
            self.layer.renderer().symbol().setColor(QColor("blue"))
            self.layer.emitStyleChanged()                             # as Symbology's Apply does
            tab._on_style_changed()
            self.layer.selectByIds(ids[:1])
            tab._selection_timer.timeout.emit()
            self.assertEqual(read.call_count, 0)
            self.assertIn("1 invalid geometries will be repaired", tab.checks_details.text())
            self.assertIn("1 feature is selected; tick Only selected features", tab.checks_details.text())

            tab.selected_only.setChecked(True)                        # only the selection is published
            self.assertEqual(read.call_count, 1)
            self.assertNotIn("invalid geometries", tab.checks_details.text())
            self.layer.selectByIds(ids)
            tab._selection_timer.timeout.emit()
            self.assertEqual(read.call_count, 2)
            self.assertIn("1 invalid geometries will be repaired", tab.checks_details.text())

            tab.select_layer(self.layer)                              # chosen again: checked again
            self.assertEqual(read.call_count, 3)

    def test_publish_use_cases_field(self):
        from geopublisher.ui import keyword_picker
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(self.layer)
        field = dialog.use_cases
        self.assertEqual(field.selected(), [])                      # polygons: none by default
        self.assertFalse(field.empty.isHidden())

        def choose(keywords):
            def exec_(picker):
                picker.chosen = keywords
                return 1
            return mock.patch.object(keyword_picker.KeywordPickerDialog, "exec", exec_)

        with choose(["enrichment", "legacy", "point", "hazardlookup"]):
            field.browse_button.click()
        self.assertEqual(field.selected(), ["point", "hazardlookup", "enrichment", "legacy"])   # the table's order
        self.assertTrue(field.empty.isHidden())
        chips = [field.chips.itemAt(i).widget() for i in range(field.chips.count())]
        self.assertEqual([c.text() for c in chips], ["Clickable points  ✕", "Point hazard lookup  ✕",
                                                     "Points enrichment  ✕", "+1 more"])
        chips[1].click()                                            # remove the point hazard lookup
        self.assertEqual(field.selected(), ["point", "enrichment", "legacy"])
        self.assertEqual(dict(dialog._summary())["Use cases"], "Clickable points, Points enrichment, legacy")
        found = [c for c in dialog._active_checks() if c.code == "use-cases"]
        self.assertEqual([c.level for c in found], ["warning"])     # enrichment without a map popup
        self.assertTrue(dialog.publish_button.isEnabled())          # a warning doesn't block

        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()
        self.assertEqual(dialog.task.job.keywords, ["point", "enrichment", "legacy"])  # as written, no GeoTIFF

    def test_failed_publish_style_is_reused(self):
        from geopublisher.core import publisher
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(self.layer)
        dialog.name.setText("natura-taken")
        self.graph.layers["natura-taken"] = "vector"            # published meanwhile, from elsewhere
        styles = lambda: self.graph.requests.count(("POST", "/graph/api/v1/geopublisher/publish/style"))  # noqa: E731

        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()
        self.assertFalse(dialog.task.run())                       # the style is made, the layer refused
        dialog._on_finished(False)
        self.assertEqual(styles(), 1)
        self.assertIn("The style natura-taken is in the Style Library; publishing again uses it.",
                      dialog.progress_error.text())
        self.assertIn("natura-taken", session_module.session().styles)

        del self.graph.layers["natura-taken"]
        dialog._back_to_form()
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()
        self.assertEqual(dialog.task.job.style_name, "natura-taken")
        self.assertTrue(dialog.task.run(), dialog.task.error)
        dialog._on_finished(True)
        self.assertEqual(styles(), 1)                             # no second copy
        self.assertEqual(dict(self.graph.last_upload["fields"])["default_style"], "natura-taken")
        self.assertEqual(dialog._spare_styles, {})
        dialog.detach()

    def test_title_rules_follow_graph(self):
        import os
        import tempfile
        from qgis.core import QgsRasterLayer
        from test_publish import make_raster
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(self.layer)                              # vector: title required
        dialog.title.setText("")
        self.assertFalse(dialog._validate())
        self.assertIn("Title is required.", dialog.title_hint.text())
        self.assertFalse(dialog.title_hint.isHidden())
        dialog.title.setText("Natura 2000")
        self.assertTrue(dialog._validate())
        self.assertTrue(dialog.title_hint.isHidden())

        raster = QgsRasterLayer(make_raster(os.path.join(tempfile.mkdtemp(), "flood.tif")), "flood")
        QgsProject.instance().addMapLayer(raster)
        dialog.select_layer(raster)                                  # raster: optional, falls back to the name
        dialog.title.setText("")
        self.assertTrue(dialog._validate())
        self.assertTrue(dialog.title_hint.isHidden())
        self.assertIn("name is used", dialog.title.placeholderText())
        self.assertEqual(dialog.heading.text(), "Publish a Raster")
        self.assertEqual(dialog.srs.text(), "EPSG:3857")
        self.assertFalse(dialog.srs.isEnabled())                     # uploads must be EPSG:3857
        self.assertTrue(dialog.target_table.isHidden())
        self.assertEqual(dialog.use_cases.selected(), [])            # no GeoTIFF (FTL) use case by default
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()
        self.assertEqual(dialog.task.job.title, "flood")

    def test_empty_layer_blocks_publish(self):
        empty = QgsVectorLayer("Point?crs=EPSG:4326", "empty", "memory")
        QgsProject.instance().addMapLayer(empty)
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(empty)
        self.assertFalse(dialog.publish_button.isEnabled())
        self.assertIn("no features", dialog.checks_label.text())

    def test_layers_tab_lists_layers(self):
        self.graph.layers.update({"b-layer": "vector", "a-layer": "raster"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.assertEqual(dialog.table.rowCount(), 2)
        self.assertEqual(dialog.table.item(0, 0).text(), "a-layer")   # no title known: the name
        dialog.detach()

    def test_layers_tab_shows_titles(self):
        from qgis.PyQt.QtCore import Qt
        from geopublisher.core import settings
        self.graph.layers.update({"timis-dem": "raster", "natura-2000": "vector", "roads": "vector"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        server = session_module.session().client.server_url
        settings.remember_title(server, "natura-2000", "Natura 2000 sites")   # published from the plugin
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_titles = {"GRAPHVECTOR:timis-dem": "Timiș DEM 10 m"}
        settings.save_wms_token(server, "WMS-TOKEN")
        dialog = LayersTab()
        show_layers_tab(dialog)
        rows = {dialog.table.item(r, 0).text(): dialog.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                for r in range(dialog.table.rowCount())}
        self.assertEqual(rows, {"Natura 2000 sites": "natura-2000", "Timiș DEM 10 m": "timis-dem",
                                "roads": "roads"})
        dialog.table.selectRow([dialog.table.item(r, 0).text() for r in range(3)].index("Timiș DEM 10 m"))
        self.assertEqual(dialog._selected()[0], "timis-dem")
        with answer_unpublish([]):
            dialog.table.selectRow([dialog.table.item(r, 0).text() for r in range(3)].index("Natura 2000 sites"))
            dialog._unpublish()
        self.assertNotIn("natura-2000", self.graph.layers)
        self.assertNotIn("natura-2000", settings.remembered_titles(server))
        dialog.detach()

    def test_layers_tab_titles_with_the_saved_wms_token(self):
        """An API token the map refuses: the titles come with the saved WMS token."""
        from geopublisher.core import settings
        self.graph.layers.update({"timis-dem": "raster"})
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_titles = {"GRAPHVECTOR:timis-dem": "Timiș DEM 10 m"}
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        settings.save_wms_token(session_module.session().client.server_url, "WMS-TOKEN")
        dialog = LayersTab()
        show_layers_tab(dialog)
        self.assertEqual(dialog.table.item(0, 0).text(), "Timiș DEM 10 m")
        dialog.detach()

    def test_layers_tab_titles_only_from_its_own_workspace(self):
        """Graph's map is shared by all workspaces: another workspace's layer with the same name
        doesn't give its title to this one."""
        from geopublisher.core import settings
        self.graph.layers.update({"timis-dem": "raster", "roads": "vector"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        settings.save_wms_token(session_module.session().client.server_url, "WMS-TOKEN")
        self.graph.wms_layers = ["OTHER:timis-dem", "GRAPHVECTOR:roads"]
        self.graph.wms_titles = {"OTHER:timis-dem": "Someone else's DEM", "GRAPHVECTOR:roads": "Roads"}
        dialog = LayersTab()
        show_layers_tab(dialog)
        self.assertEqual(sorted(dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())),
                         ["Roads", "timis-dem"])
        dialog.detach()

    def _map_requests(self):
        return sum(1 for _, path in self.graph.requests if path.startswith("/graph/layers/wms"))

    def test_layers_tab_reads_titles_in_the_background_once_per_sign_in(self):
        """Building the tab never waits for Graph's map (up to a minute): the titles are read in a
        hidden background task when the tab is shown, once per sign-in, and again on Refresh."""
        from geopublisher.ui import layers_tab
        self.graph.layers.update({"timis-dem": "raster"})
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}}
        self.graph.wms_token = "01JTOKEN"
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_titles = {"GRAPHVECTOR:timis-dem": "Timiș DEM 10 m"}
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        dialog = LayersTab()
        self.assertEqual(self._map_requests(), 0)                    # nothing on the main thread
        self.assertEqual(dialog.table.item(0, 0).text(), "timis-dem")
        task = show_layers_tab(dialog)
        self.assertTrue(task.flags() & layers_tab.QgsTask.Flag.Hidden)
        self.assertEqual(self._map_requests(), 1)
        self.assertEqual(dialog.table.item(0, 0).text(), "Timiș DEM 10 m")
        dialog.detach()

        again = LayersTab()                                          # the dock rebuilt: kept
        self.assertIsNone(show_layers_tab(again))
        self.assertEqual(self._map_requests(), 1)
        self.assertEqual(again.table.item(0, 0).text(), "Timiș DEM 10 m")
        self.graph.wms_titles = {"GRAPHVECTOR:timis-dem": "Timiș DEM 5 m"}
        with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
            again._refresh()                                         # Refresh reads them again
        again._titles_task.finished(again._titles_task.run())
        self.assertEqual(self._map_requests(), 2)
        self.assertEqual(again.table.item(0, 0).text(), "Timiș DEM 5 m")

        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        self.assertIsNone(session_module.session().map_titles)      # a new sign-in reads them again
        again.detach()

    def test_titles_read_after_the_tab_went_away_are_kept(self):
        self.graph.layers.update({"timis-dem": "raster"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        from geopublisher.core import settings
        settings.save_wms_token(session_module.session().client.server_url, "WMS-TOKEN")
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_titles = {"GRAPHVECTOR:timis-dem": "Timiș DEM 10 m"}
        dialog = LayersTab()
        from geopublisher.ui import layers_tab
        with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
            dialog.set_active(True)
        dialog.heartbeat.stop()
        task = dialog._titles_task
        dialog.detach()
        task.finished(task.run())                                    # no error from the detached tab
        self.assertEqual(session_module.session().map_titles, {"timis-dem": "Timiș DEM 10 m"})

    def test_titles_fall_back_only_when_the_map_refuses_the_token(self):
        """The same rule as Add to map and the check after publishing: an API token the map accepts
        (even one that sees no layers) isn't replaced by the saved WMS token."""
        from geopublisher.core import settings
        self.graph.layers.update({"timis-dem": "raster"})
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}}
        self.graph.wms_token = "01JTOKEN"
        self.graph.wms_layers = []                                   # the token sees no layers
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        settings.save_wms_token(session_module.session().client.server_url, "WMS-TOKEN")
        dialog = LayersTab()
        show_layers_tab(dialog)
        self.assertEqual(self._map_requests(), 1)                    # not asked again with the WMS token
        dialog.detach()

    def test_publish_remembers_title_and_use_cases(self):
        from geopublisher.core import publisher, settings
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        server = session_module.session().client.server_url
        dialog = PublishTab(self.iface)
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(self.layer)
        dialog.name.setText("natura-dated")
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()            # task not started in the background; run it here instead
        self.assertTrue(dialog.task.run(), dialog.task.error)
        dialog._on_finished(True)
        self.assertEqual(settings.remembered_titles(server)["natura-dated"], "Natura 2000")
        self.assertEqual(self.graph.last_upload["fields"].count(("keywords", "")), 1)   # none chosen, as Graph
        self.assertFalse(dialog.add_to_map_button.isHidden())
        self.assertIn("Published in", dialog.progress_step.text())
        self.assertFalse(dialog.view_status_button.isHidden())
        with mock.patch.object(dialog, "view_status") as view_status:
            dialog.view_status_button.click()
        view_status.emit.assert_called_once_with("natura-dated")

        self.graph.status_steps["natura-pending"] = [{"ready": False}]    # GeoServer never gets there
        dialog._back_to_form()
        dialog.name.setText("natura-pending")
        with mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"), \
                mock.patch.object(publisher, "READY_TIMEOUT_S", 0):
            dialog._publish()
            self.assertTrue(dialog.task.run(), dialog.task.error)
        dialog._on_finished(True)
        self.assertTrue(dialog.add_to_map_button.isHidden())
        self.assertIn("still setting it up", dialog.progress_step.text())
        self.assertFalse(dialog.progress_steps.isHidden())

    def test_layers_tab_status_filters_and_sort(self):
        from qgis.PyQt.QtCore import Qt
        self.graph.layers.update({"ready-a": "vector", "pending-b": "raster", "failed-c": "vector",
                                  "hidden-d": "vector"})
        self.graph.layer_status = {
            "pending-b": {"kind": "raster", "name": "pending-b", "ready": False},
            "failed-c": {"kind": "vector", "name": "failed-c", "ready": False, "conditions": [
                {"type": "Ready", "status": "False"},
                {"type": "Failed", "status": "True", "message": "datastore not found"}]},
        }
        self.graph.layer_enabled = {"hidden-d": False}
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()

        def names():
            return [dialog.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(dialog.table.rowCount())]

        def status(name):
            return dialog.table.item(names().index(name), 3).text()

        self.assertEqual(names(), ["hidden-d", "ready-a", "pending-b", "failed-c"])   # Ready first
        self.assertEqual(status("failed-c"), "Failed")
        self.assertEqual(status("pending-b"), "Pending")
        self.assertEqual(dialog.table.item(names().index("failed-c"), 3).toolTip(), "datastore not found")
        self.assertEqual(dialog.table.item(0, 1).text(), "GRAPHVECTOR · hidden-d")
        self.assertEqual(dialog.chips["status:Ready"].text(), "Ready  2")
        self.assertTrue(dialog.chips["status:Unknown"].isHidden())
        self.assertEqual(dialog.chips["availability:Unavailable"].text(), "Unavailable  1")

        dialog.table.selectRow(names().index("failed-c"))
        self.assertFalse(dialog.add_button.isEnabled())
        self.assertIn("datastore not found", dialog.details.status.text())

        dialog._header_clicked(3)                                   # Failed first
        self.assertEqual(names()[0], "failed-c")
        self.assertEqual(dialog._selected()[0], "failed-c")         # selection kept

        dialog.chips["status:Failed"].click()
        self.assertEqual(names(), ["failed-c"])
        self.assertIn("Showing 1 of 4 layers · Failed", dialog.summary.text())
        dialog.chips["status:Failed"].click()                       # clicking again clears it
        self.assertEqual(len(names()), 4)

        dialog.chips["availability:Unavailable"].click()
        self.assertEqual(names(), ["hidden-d"])
        dialog.search.setText("ready")
        self.assertEqual(dialog.stack.currentIndex(), 1)
        self.assertEqual(dialog.empty_text.text(), "No Unavailable layers match “ready”.")
        self.assertEqual(dialog.reset_button.text(), "Clear Search && Filter")
        dialog.reset_button.click()
        self.assertEqual(len(names()), 4)
        self.assertEqual(dialog.search.text(), "")
        dialog.detach()

    def test_layers_tab_change_style(self):
        from geopublisher.ui import layer_details
        from geopublisher.ui.style_picker import StylePickerDialog
        self.graph.layers.update({"natura-2000": "vector", "timis-dem": "raster"})
        self.graph.styles |= {"polygon-red", "raster"}
        self.graph.layer_style = {"natura-2000": "polygon-blue"}
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        dialog.table.selectRow([r["name"] for r in dialog._rows].index("natura-2000"))
        self.assertEqual(dialog.details.full_name.text(), "GRAPHVECTOR:natura-2000")
        self.assertIn("polygon-blue", dialog.details.styles_list.text())
        self.assertIn("(default)", dialog.details.styles_list.text())

        picker = StylePickerDialog(["polygon-blue", "polygon-red", "raster"], "polygon-blue", "vector")
        self.assertEqual(picker.list.item(0).data(256), "polygon-blue")      # current style first
        self.assertEqual(picker.list.item(1).text(), "Not selected")
        self.assertTrue(picker.from_qgis.isEnabled())                       # the project has a vector layer
        picker.search.setText("zzz")
        self.assertEqual(picker.empty.text(), "No styles match “zzz”.")

        def choose(style=None, qgis_layer=None):
            def exec_(picker):
                picker.chosen, picker.qgis_layer = style or picker.chosen, qgis_layer
                return 1
            return mock.patch.object(layer_details.StylePickerDialog, "exec", exec_)

        with choose("polygon-red"):
            dialog.details._edit_style()
        self.assertEqual(self.graph.layer_style["natura-2000"], "polygon-red")
        self.assertIn(("PATCH", "/graph/api/v1/geopublisher/vector/natura-2000/style"), self.graph.requests)
        self.assertIn("Default style set to polygon-red", dialog.details.style_message.text())
        self.assertIn("polygon-red", dialog.details.styles_list.text())

        with choose(qgis_layer=self.layer):                                 # the QGIS layer's style
            dialog.details._edit_style()
        self.assertEqual(self.graph.layer_style["natura-2000"], "natura-2000")
        self.assertIn("StyledLayerDescriptor", self.graph.last_style["params"]["body"])
        with choose(qgis_layer=self.layer):                                 # name taken: natura-2000-2
            dialog.details._edit_style()
        self.assertEqual(self.graph.layer_style["natura-2000"], "natura-2000-2")

        dialog.table.selectRow([r["name"] for r in dialog._rows].index("timis-dem"))
        self.assertIn("No styles assigned", dialog.details.styles_list.text())
        self.graph.styles.discard("raster")
        with choose("raster"):                                              # Graph refuses
            dialog.details._edit_style()
        self.assertIn("could not be updated", dialog.details.style_message.text())
        self.assertIn("not found", dialog.details.style_message.text())
        self.assertIn(("PATCH", "/graph/api/v1/geopublisher/layers/timis-dem/style"), self.graph.requests)
        dialog.detach()

    def test_layers_tab_edit_use_cases(self):
        from geopublisher.ui import layer_details
        from geopublisher.ui.keyword_picker import KeywordPickerDialog
        self.graph.layers.update({"timis-dem": "raster", "natura-2000": "vector", "roads": "vector"})
        self.graph.layer_keywords = {"timis-dem": ["GeoTIFF"]}
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.graph.layer_keywords["natura-2000"] = ["selection", "legacy"]       # vectors too, as Graph
        dialog = LayersTab()
        details = dialog.details

        def select(name):
            dialog.table.selectRow([r["name"] for r in dialog._rows].index(name))

        def choose(keywords):
            def exec_(picker):
                picker.chosen = keywords
                return 1
            return mock.patch.object(layer_details.KeywordPickerDialog, "exec", exec_)

        select("timis-dem")                                        # raster: Graph reports them
        self.assertEqual(details.keywords_caption.text(), "USE CASES (1)")
        self.assertEqual(details.keywords_list.text(), "Map popup")
        with choose(["GeoTIFF", "hazardlookup"]):
            details._edit_keywords()
        self.assertEqual(self.graph.layer_keywords["timis-dem"], ["hazardlookup", "GeoTIFF"])
        self.assertIn(("PATCH", "/graph/api/v1/geopublisher/layers/timis-dem/keywords"), self.graph.requests)
        self.assertEqual(details.keywords_list.text(), "Point hazard lookup, Map popup")   # names, not keywords
        self.assertNotIn("hazardlookup", details.keywords_list.toolTip())
        self.assertIn("Use cases saved", details.keywords_message.text())

        select("natura-2000")                                      # vector: Graph reports them too
        self.assertEqual(details.keywords_caption.text(), "USE CASES (2)")
        self.assertEqual(details.keywords_list.text(), "selection, legacy")
        picker = KeywordPickerDialog(details._layer_keywords())    # keywords the picker doesn't offer are kept
        self.addCleanup(picker.deleteLater)
        self.assertEqual(picker.chosen, ["selection", "legacy"])
        self.assertEqual(sorted(picker.other_boxes), ["legacy", "selection"])
        with choose(["selection:feature"] + picker.chosen):
            details._edit_keywords()
        self.assertEqual(self.graph.layer_keywords["natura-2000"], ["selection:feature", "selection", "legacy"])
        select("roads")                                            # vector without use cases
        self.assertEqual(details.keywords_caption.text(), "USE CASES (0)")
        self.assertEqual(details.keywords_note.text(), "No use cases set.")
        with choose(["point"]):
            details._edit_keywords()
        self.assertEqual(self.graph.layer_keywords["roads"], ["point"])
        self.assertIn(("PATCH", "/graph/api/v1/geopublisher/vector/roads/keywords"), self.graph.requests)
        self.assertEqual(details.keywords_caption.text(), "USE CASES (1)")

        del self.graph.layers["roads"]                             # gone meanwhile: Graph refuses
        with choose(["point"]):
            details._edit_keywords()
        self.assertIn("could not be updated", details.keywords_message.text())

        dialog.detach()

    def test_layers_tab_layer_access(self):
        self.graph.layers.update({"natura-2000": "vector"})
        self.graph.roles = [{"id": 1, "name": "Analysts"}, {"id": 2, "name": "brokers"},
                            {"id": 3, "name": "Clients"}, {"id": 9, "name": "Publishers", "isCallerRole": True}]
        self.graph.layer_access = {"GRAPHVECTOR:natura-2000": {2, 9}}
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        access = LayerAccess()
        access.load("GRAPHVECTOR:natura-2000")

        def names(lst):
            return [lst.item(i).text() for i in range(lst.count())]

        self.assertEqual(names(access.with_list), ["brokers"])      # your own role is left out
        self.assertEqual(names(access.without_list), ["Analysts", "Clients"])
        self.assertFalse(access.save_button.isEnabled())             # nothing changed yet
        access._toggle(access.without_list.item(0))                  # grant Analysts
        access._toggle(access.with_list.item(1))                     # revoke brokers
        self.assertEqual(names(access.with_list), ["Analysts"])
        self.assertTrue(access.save_button.isEnabled())
        self.assertFalse(hasattr(self.graph, "last_access_request"))  # nothing sent before Save

        access.save_button.click()
        self.assertEqual(self.graph.last_access_request,
                         {"layer_name": "GRAPHVECTOR:natura-2000", "role_ids": [1]})
        self.assertIn("Access saved at", access.message.text())
        self.assertFalse(access.save_button.isEnabled())

        access.search.setText("cli")
        self.assertEqual(names(access.without_list), ["Clients"])
        self.assertEqual(access.with_empty.text(), "No roles match the search.")
        access.search.setText("")
        access._toggle(access.with_list.item(0))                     # revoke everyone
        self.assertEqual(access.with_empty.text(), "No roles have access yet.")

        access.load("GRAPHVECTOR:natura-2000")                       # draft kept for the same layer
        self.assertEqual(names(access.with_list), [])

    def test_layers_tab_layer_access_without_the_right(self):
        self.graph.layers.update({"natura-2000": "vector"})
        self.graph.can_manage_access = False
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        access = LayerAccess()
        access.load("GRAPHVECTOR:natura-2000")
        self.assertEqual(access.stack.currentIndex(), 0)
        self.assertEqual(access.status.text(),
                         "You can't change who has access to layers. Ask your administrator for help.")
        self.assertIn("MANAGE_ROLES_SUBSET_LAYER_ACCESS", recent_problems()[-1])   # for the problem report

    def test_layers_tab_refreshes_every_10_seconds(self):
        from qgis.PyQt.QtCore import Qt
        from geopublisher.ui import layers_tab
        self.graph.layers.update({"natura-2000": "vector"})
        self.graph.layer_status = {"natura-2000": {"ready": False}}
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.assertFalse(dialog.heartbeat.isActive())                # only while the tab is shown
        dialog.set_active(True)
        self.assertTrue(dialog.heartbeat.isActive())
        self.assertEqual(dialog.heartbeat.interval(), 10_000)
        dialog.table.selectRow(0)
        self.assertEqual(dialog.table.item(0, 3).text(), "Pending")

        def tick():
            """One heartbeat, with the background task run here instead of in QGIS's task manager."""
            with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
                dialog._heartbeat()
            task = dialog._heartbeat_task
            self.assertTrue(task.flags() & layers_tab.QgsTask.Flag.Hidden)
            self.assertEqual(dialog.updated.text(), "Syncing…")
            with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
                dialog._heartbeat()                                  # still running: no second one
            self.assertIs(dialog._heartbeat_task, task)
            task.finished(task.run())

        self.graph.layer_status = {}                                 # GeoServer finished meanwhile
        self.graph.layers["roads"] = "vector"
        tick()
        self.assertEqual(dialog.table.rowCount(), 2)
        row = [dialog.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(2)].index("natura-2000")
        self.assertEqual(dialog.table.item(row, 3).text(), "Ready")
        self.assertEqual(dialog._selected()[0], "natura-2000")       # selection kept
        self.assertIn("Ready", dialog.details.status.text())         # pane follows
        self.assertTrue(dialog.updated.text().startswith("Updated "))

        self.graph.users["analyst1"] = "changed"                     # Graph refuses: list kept, said so
        session_module.session().client._jwt = ""
        tick()
        self.assertTrue(dialog.updated.text().startswith("Couldn't refresh at "))
        self.assertIn("Wrong username or password", dialog.updated.toolTip())
        self.assertEqual(dialog.table.rowCount(), 2)

        dialog.set_active(False)
        self.assertFalse(dialog.heartbeat.isActive())                # stops when hidden
        with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
            dialog._heartbeat_task = None
            dialog.heartbeat.start(); dialog._heartbeat(); dialog.heartbeat.stop()
        late = dialog._heartbeat_task                                # finishes after the tab was hidden
        self.graph.users["analyst1"] = "secret"
        late.finished(late.run())
        self.assertTrue(dialog.updated.text().startswith("Syncing"))   # ignored
        dialog.detach()

    def test_layers_tab_background_refresh_older_than_the_list(self):
        """A background refresh that started before Refresh (or Unpublish) and ends after it
        must not put the older list back."""
        from geopublisher.ui import layers_tab
        self.graph.layers.update({"natura-2000": "vector", "roads": "vector"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.addCleanup(dialog.detach)
        dialog.set_active(True)
        with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
            dialog._heartbeat()
        task = dialog._heartbeat_task
        ok = task.run()                                              # Graph answers with both layers…
        del self.graph.layers["roads"]
        dialog.refresh_button.click()                                # …then Refresh reads the newer list
        self.assertEqual(dialog.table.rowCount(), 1)
        task.finished(ok)                                            # the older answer lands last
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(session_module.session().layer_names(), {"natura-2000"})
        self.assertTrue(dialog.updated.text().startswith("Updated "))
        self.assertIsNone(dialog._heartbeat_task)                    # the next heartbeat can run

    def _late_heartbeat(self, dialog):
        """A background refresh started now, to be finished later with task.finished(ok)."""
        from geopublisher.ui import layers_tab
        with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
            dialog._heartbeat()
        return dialog._heartbeat_task

    def test_layers_tab_older_answers_after_a_failed_read(self):
        """Code review: a change whose list read fails still outdates the reads running before it."""
        self.graph.layers.update({"natura-2000": "vector", "roads": "vector"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.addCleanup(dialog.detach)
        dialog.set_active(True)
        dialog.select("roads")
        task = self._late_heartbeat(dialog)
        ok = task.run()                                              # read with roads
        client = session_module.session().client
        with answer_unpublish([]), \
                mock.patch.object(client, "layers", side_effect=GraphError("timed out")):
            dialog._unpublish()                                      # unpublished; the list read fails
        self.assertIn("Unpublished roads, but the layer list couldn't be read", dialog.error.text())
        self.assertFalse(session_module.session().is_current(task.client, task.version))   # outdated
        task.finished(ok)                                            # the older answer: dropped
        self.assertIn("roads", session_module.session().layer_names())   # the list on screen, not the old answer
        self.assertFalse(dialog.error.isHidden())                    # not cleared by an older read
        self.assertTrue(dialog.updated.text().startswith("Updated "))
        late = self._late_heartbeat(dialog)
        late.finished(late.run())                                    # a newer read: roads gone, error cleared
        self.assertEqual(session_module.session().layer_names(), {"natura-2000"})
        self.assertTrue(dialog.error.isHidden())

    def test_layers_tab_older_failure_after_refresh(self):
        self.graph.layers.update({"natura-2000": "vector"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.addCleanup(dialog.detach)
        dialog.set_active(True)
        task = self._late_heartbeat(dialog)
        dialog.refresh_button.click()                                # works
        task.error, task.layers = "timed out", None
        task.finished(False)                                         # the older read failed: not shown
        self.assertTrue(dialog.updated.text().startswith("Updated "))

    def test_layers_tab_refresh_error_clears(self):
        from geopublisher.ui import layers_tab
        self.graph.layers.update({"natura-2000": "vector"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.addCleanup(dialog.detach)
        dialog.set_active(True)
        with mock.patch.object(session_module.session().client, "layers", side_effect=GraphError("timed out")):
            dialog.refresh_button.click()
        self.assertFalse(dialog.error.isHidden())
        with mock.patch.object(layers_tab.QgsApplication, "taskManager"):
            dialog._heartbeat()
        task = dialog._heartbeat_task
        task.finished(task.run())                                    # the next refresh works
        self.assertTrue(dialog.error.isHidden())

    def test_layers_tab_refresh_does_not_read_a_failing_layer_again(self):
        """Code review: a selected layer whose details or styles the server fails to read is asked
        once when selected, not again on every automatic refresh (each a wait of up to a minute
        with QGIS blocked). Selecting it again, or Refresh, asks again."""
        self.graph.layers.update({"natura-2000": "vector", "roads": "vector"})
        self.graph.broken_layers = {"natura-2000"}
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.addCleanup(dialog.detach)
        dialog.set_active(True)

        def reads():
            return sum(1 for method, path in self.graph.requests if method == "GET" and path in (
                "/graph/api/v1/geopublisher/layers/natura-2000",
                "/graph/api/v1/geopublisher/styles/layer/natura-2000"))

        dialog.select("natura-2000")
        self.assertEqual(reads(), 2)                                 # details and styles, once each
        self.assertIn("Couldn't load the use cases", dialog.details.keywords_message.text())
        self.assertIn("Couldn't load the styles", dialog.details.style_message.text())
        task = self._late_heartbeat(dialog)
        task.finished(task.run())
        self.assertEqual(reads(), 2)                                 # not asked again
        self.assertFalse(dialog.details.keywords_message.isHidden())   # still said
        self.assertEqual(dialog._selected()[0], "natura-2000")

        dialog.select("roads")
        dialog.select("natura-2000")                                 # selected again: asked again
        self.assertEqual(reads(), 4)
        self.graph.broken_layers = set()
        dialog.refresh_button.click()                                # so does Refresh
        self.assertEqual(reads(), 6)
        self.assertEqual(dialog.details.keywords_caption.text(), "USE CASES (0)")

    def test_layers_tab_refresh_keeps_the_pane_messages(self):
        """An automatic refresh redraws the list without unselecting the layer: what the pane
        said (Use cases saved at …) stays."""
        from geopublisher.ui import layer_details
        self.graph.layers.update({"natura-2000": "vector"})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.addCleanup(dialog.detach)
        dialog.set_active(True)
        dialog.select("natura-2000")

        def exec_(picker):
            picker.chosen = ["point"]
            return 1
        with mock.patch.object(layer_details.KeywordPickerDialog, "exec", exec_):
            dialog.details._edit_keywords()
        task = self._late_heartbeat(dialog)
        task.finished(task.run())
        self.assertIn("Use cases saved", dialog.details.keywords_message.text())
        self.assertFalse(dialog.details.keywords_message.isHidden())

    def test_layers_tab_reads_remembered_titles_once_per_redraw(self):
        """Code review: the titles remembered in the settings are read once per redraw of the
        list, not for every layer in the search, the sort and each row."""
        from geopublisher.core import settings
        from geopublisher.ui import layers_tab
        self.graph.layers.update({f"layer-{i}": "vector" for i in range(5)})
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        settings.remember_title(self.graph.url, "layer-3", "Roads of the county")
        self.addCleanup(settings.remember_title, self.graph.url, "layer-3", "")
        dialog = LayersTab()
        self.addCleanup(dialog.detach)
        with mock.patch.object(layers_tab.settings, "remembered_titles",
                               wraps=settings.remembered_titles) as read:
            dialog.search.setText("roads")                           # matches the remembered title
        self.assertEqual(read.call_count, 1)
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 0).text(), "Roads of the county")

    def test_layers_tab_empty(self):
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        dialog = LayersTab()
        self.assertEqual(dialog.stack.currentIndex(), 1)
        self.assertEqual(dialog.empty_text.text(), "No published layers in this workspace yet.")
        self.assertTrue(dialog.reset_button.isHidden())
        self.assertTrue(dialog.chips_row.isHidden())
        dialog.detach()


if __name__ == "__main__":
    unittest.main()
