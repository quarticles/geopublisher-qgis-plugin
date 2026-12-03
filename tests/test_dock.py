"""The GeoPublisher dock: sign-in inside the dock, the sidebar tabs with counts, and the
My layers refresh running only while the Layers tab is on screen."""

import unittest
from unittest import mock

from qgis_env import app, close_widget

app()

from qgis.PyQt.QtTest import QTest  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsSettings  # noqa: E402
from qgis.PyQt.QtWidgets import QLabel  # noqa: E402

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import settings  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402
from geopublisher.ui import report  # noqa: E402
from geopublisher.ui.dock import TABS, GeoPublisherDock  # noqa: E402
from geopublisher.ui.signin_form import SignInForm  # noqa: E402
from test_publish import make_vector_layer  # noqa: E402


def sld(rule="<Rule><PolygonSymbolizer/></Rule>"):
    return ('<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld"><NamedLayer>'
            f"<Name>x</Name><UserStyle><FeatureTypeStyle>{rule}</FeatureTypeStyle></UserStyle></NamedLayer>"
            "</StyledLayerDescriptor>")


STAR_DIAMOND = sld("<Rule><PointSymbolizer><Graphic><Mark><WellKnownName>star_diamond</WellKnownName>"
                   "</Mark></Graphic></PointSymbolizer></Rule>")


class DockTest(unittest.TestCase):
    def setUp(self):
        self.graph = FakeGraph()
        self.graph.styles = {"polygon-blue", "point-red"}
        session_module.SESSION = None
        self.iface = mock.MagicMock()
        self.dock = GeoPublisherDock(self.iface)
        self.dock.show()

    def tearDown(self):
        self.dock.detach()
        self.dock.deleteLater()
        QgsProject.instance().removeAllMapLayers()
        self.graph.close()

    def sign_in(self):
        form = self.dock.signin
        form.server.setCurrentText(self.graph.url)
        form.method.setCurrentIndex(form.method.findData(settings.PASSWORD))   # API token is the default
        form.username.setText("analyst1")
        form.password.setText("secret")
        form.remember.setChecked(False)
        self.assertTrue(form.sign_in())

    def test_sign_in_inside_the_dock(self):
        self.assertEqual(self.dock.body.currentIndex(), 0)
        self.assertFalse(self.dock.account.isVisible())

        self.dock.signin.server.setCurrentText(self.graph.url)
        self.assertFalse(self.dock.signin.sign_in())          # no username / password
        self.assertTrue(self.dock.signin.error.isVisible())

        self.sign_in()
        self.assertEqual(self.dock.body.currentIndex(), 1)
        self.assertEqual(self.dock.account.text(), "analyst1  ▾")
        self.assertEqual(self.dock.current_tab(), "layers")
        self.assertEqual([self.dock.sidebar.item(i).data(256) for i in range(4)], [k for k, _, _ in TABS])

    def test_sign_in_with_api_token(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        form = self.dock.signin
        form.server.setCurrentText(self.graph.url)
        form.method.setCurrentIndex(form.method.findData(settings.API_TOKEN))
        self.assertTrue(form.token.isVisibleTo(form))
        self.assertFalse(form.password.isVisibleTo(form))
        self.assertFalse(form.sign_in())                          # no token
        self.assertIn("API token", form.error.text())

        form.token.setText("01JTOKEN")
        form.remember.setChecked(False)
        self.assertTrue(form.sign_in())
        self.assertEqual(self.dock.account.text(), "API token  ▾")
        access = [k for k, _, _ in TABS].index("access")
        self.assertTrue(self.dock.sidebar.item(access).isHidden())

        session_module.session().sign_out()                       # the form keeps the choice
        self.assertEqual(self.dock.signin.method.currentData(), settings.API_TOKEN)
        settings.remember_method(self.graph.url, settings.PASSWORD)

    def test_api_token_is_the_default_sign_in(self):
        form = self.dock.signin
        self.assertEqual(form.method.itemData(0), settings.API_TOKEN)            # listed first
        form.server.setCurrentText("https://never-used.example")
        self.assertEqual(form.method.currentData(), settings.API_TOKEN)         # chosen for a new server
        self.assertFalse(form.token.isHidden())

    def test_typing_a_server_keeps_the_cursor_in_server(self):
        """Typing an address doesn't move the cursor to the token box after each character; picking
        a remembered server or another sign-in method does."""
        form = self.dock.signin
        self.dock.activateWindow()
        QApplication.setActiveWindow(self.dock)
        field = form.server.lineEdit()
        field.clear()
        field.setFocus()
        QTest.keyClicks(field, "https://graph.example")
        self.assertIs(QApplication.focusWidget(), form.server)
        self.assertEqual(form.server.currentText(), "https://graph.example")

        form.method.setCurrentIndex(form.method.findData(settings.PASSWORD))
        self.assertIs(QApplication.focusWidget(), form.username)

        field.setFocus()
        form.server.addItem(self.graph.url)
        form.server.setCurrentIndex(form.server.count() - 1)   # as when picked from the list
        form.server.activated.emit(form.server.count() - 1)
        self.assertIn(QApplication.focusWidget(), (form.token, form.username, form.password))

    def test_change_wms_token_with_either_sign_in(self):
        self.sign_in()                                             # username and password
        self.assertTrue(self.dock.wms_token_action.isVisible())
        session_module.session().sign_out()
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        self.assertTrue(self.dock.wms_token_action.isVisible())   # for when the map refuses the API token
        session_module.session().sign_out()

    def test_remembered_api_token_signs_in(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        dock_session = session_module.session()
        settings._settings().remove(settings._server_key(self.graph.url, "wms_authcfg"))
        dock_session.sign_in_with_token(self.graph.url, "01JTOKEN", remember=True)
        self.assertEqual(settings.wms_authcfg(self.graph.url), "")  # the saved WMS token isn't touched
        fresh = session_module.Session()                          # as when QGIS starts again
        self.assertTrue(fresh.try_remembered_sign_in())
        self.assertTrue(fresh.client.uses_api_token)
        fresh.sign_out(forget=True)
        self.assertEqual(settings.load_api_token(self.graph.url), "")
        self.assertFalse(fresh.try_remembered_sign_in())
        dock_session.sign_out()
        settings.remember_method(self.graph.url, settings.PASSWORD)

    def test_password_saved_by_1_5_still_signs_in(self):
        """1.5 and earlier saved the password but not the sign-in method: after the upgrade the
        saved password still signs in, and the form opens on Password for that server."""
        settings.save_password(self.graph.url, "analyst1", "secret")
        settings.remember_server(self.graph.url, "analyst1")
        settings._settings().remove(settings._server_key(self.graph.url, "method"))   # as 1.5 left it
        self.assertEqual(settings.method_for(self.graph.url), settings.PASSWORD)
        fresh = session_module.Session()                          # as when QGIS starts again
        self.assertTrue(fresh.try_remembered_sign_in())
        self.assertFalse(fresh.client.uses_api_token)
        fresh.sign_out()
        settings._settings().remove(settings._server_key(self.graph.url, "method"))
        self.dock.signin.server.setCurrentText(self.graph.url)
        self.assertEqual(self.dock.signin.method.currentData(), settings.PASSWORD)
        settings.forget_password(self.graph.url)
        settings.remember_method(self.graph.url, settings.PASSWORD)

    def test_sign_out_and_forget(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=True)
        kept = settings.token_wms_authcfg(self.graph.url, "01JTOKEN")
        self.dock.forget_action.trigger()
        self.assertFalse(session_module.session().signed_in)
        self.assertEqual(settings.load_api_token(self.graph.url), "")
        self.assertIsNone(settings._load_config(kept))
        settings.remember_method(self.graph.url, settings.PASSWORD)

    def test_refused_saved_token_says_why(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=True)
        session_module.session().sign_out()
        self.graph.api_tokens["01JTOKEN"]["workspace"] = ""      # Graph refuses the saved token now
        self.assertFalse(self.dock.sign_in())
        self.assertTrue(self.dock.signin.error.isVisibleTo(self.dock.signin))
        self.assertIn("Couldn't sign you in with your saved API token: This API token can't publish yet: it has no workspace",
                      self.dock.signin.error.text())
        settings.forget_api_token(self.graph.url)
        settings.remember_method(self.graph.url, settings.PASSWORD)

    def test_counts_follow_the_session(self):
        self.graph.layers = {"rivers": "vector", "roads": "vector"}
        self.sign_in()
        self.assertEqual(self.dock._items["layers"].count.text(), "2")
        self.assertEqual(self.dock._items["styles"].count.text(), "2")
        self.assertEqual(self.dock._items["publish"].count.text(), "")

        self.graph.styles.add("line-green")
        session_module.session().refresh_styles()
        self.assertEqual(self.dock._items["styles"].count.text(), "3")

        session_module.session().sign_out()
        self.assertEqual(self.dock._items["layers"].count.text(), "")
        self.assertEqual(self.dock.body.currentIndex(), 0)

    def test_tabs_are_built_when_shown_and_dropped_on_sign_out(self):
        self.sign_in()
        self.assertEqual(set(self.dock._pages), {"layers"})
        for key in ("publish", "access", "styles"):
            self.dock.show_tab(key)
            self.assertIn(key, self.dock._pages)
        self.assertEqual(self.dock.publish_page().style_combo.count(), 3)    # QGIS style + 2

        session_module.session().sign_out()
        self.assertEqual(self.dock._pages, {})

    def test_layers_refresh_only_while_its_tab_is_shown(self):
        self.sign_in()
        layers = self.dock._pages["layers"]
        self.assertTrue(layers.heartbeat.isActive())
        self.dock.show_tab("publish")
        self.assertFalse(layers.heartbeat.isActive())
        self.dock.show_tab("layers")
        self.assertTrue(layers.heartbeat.isActive())
        self.dock.hide()
        self.assertFalse(layers.heartbeat.isActive())

    def test_open_publish_waits_for_sign_in(self):
        layer = make_vector_layer()
        QgsProject.instance().addMapLayer(layer)
        self.dock.open_publish(layer)
        self.assertEqual(self.dock.body.currentIndex(), 0)       # signed out: sign-in form

        self.sign_in()
        self.assertEqual(self.dock.current_tab(), "publish")
        publish = self.dock.publish_page()
        self.assertIs(publish.layer.currentLayer(), layer)
        self.assertEqual(publish.name.text(), "natura-2000")

    def test_publish_follows_the_qgis_layers_panel(self):
        import os
        import tempfile
        from qgis.core import QgsRasterLayer
        from test_publish import make_raster
        vector = make_vector_layer()
        raster = QgsRasterLayer(make_raster(os.path.join(tempfile.mkdtemp(), "flood.tif")), "flood")
        tiles = QgsRasterLayer("type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png", "osm", "wms")
        QgsProject.instance().addMapLayers([vector, raster, tiles])
        self.sign_in()
        self.dock.show_tab("publish")
        page = self.dock.publish_page()
        self.iface.currentLayerChanged.connect.assert_any_call(page._follow_layer)

        page._follow_layer(raster)                                   # clicked in the Layers panel
        self.assertIs(page.layer.currentLayer(), raster)
        self.assertEqual((page.heading.text(), page.name.text()), ("Publish a Raster", "flood"))
        self.assertTrue(page.kind_buttons["raster"].isChecked())
        self.assertFalse(page.srs.isHidden())

        page._choose_kind("raster")                                  # the list narrowed to rasters
        page._follow_layer(vector)
        self.assertIs(page.layer.currentLayer(), vector)
        self.assertEqual((page.heading.text(), page.name.text()), ("Publish a Vector", "natura-2000"))
        self.assertTrue(page.kind_buttons["vector"].isChecked())
        self.assertTrue(page.srs.isHidden())
        self.assertFalse(page.epsg_row.isHidden())

        page._follow_layer(tiles)                                    # can't be published: ignored
        page._follow_layer(None)
        self.assertIs(page.layer.currentLayer(), vector)

        self.dock.show_tab("layers")                                 # tab hidden: taken when shown
        page._follow_layer(raster)
        self.assertIs(page.layer.currentLayer(), vector)
        self.dock.show_tab("publish")
        self.assertIs(page.layer.currentLayer(), raster)

        page._set_page("progress")                                   # a publish is showing
        page._follow_layer(vector)
        self.assertIs(page.layer.currentLayer(), raster)
        page._back_to_form()
        self.assertIs(page.layer.currentLayer(), vector)
        self.assertEqual(page.heading.text(), "Publish a Vector")

    def test_layers_tab_selects_a_layer_hidden_by_the_search(self):
        self.graph.layers = {"rivers": "vector", "roads": "vector"}
        self.sign_in()
        layers = self.dock._pages["layers"]
        layers.search.setText("riv")
        self.assertEqual(len(layers._rows), 1)
        self.assertTrue(layers.select("roads"))
        self.assertEqual(layers.search.text(), "")
        self.assertEqual(layers._selected()[0], "roads")
        self.assertEqual(layers.details.full_name.text(), "GRAPHVECTOR:roads")
        self.assertEqual([layers.details.tabs.tabText(i) for i in range(layers.details.tabs.count())],
                         ["Details", "Unpublish"])
        self.assertFalse(layers.select("missing"))


    def test_access_tab_hidden_without_the_right(self):
        self.graph.can_manage_access = False
        self.sign_in()
        row = [k for k, _, _ in TABS].index("access")
        self.assertTrue(self.dock.sidebar.item(row).isHidden())
        self.dock.show_tab("access")                                 # e.g. still selected from before
        session_module.session().sign_out()
        self.sign_in()
        self.assertNotEqual(self.dock.current_tab(), "access")

    def test_access_tab_lists_layers_and_edits_access(self):
        self.graph.layers = {"rivers": "vector", "roads": "vector", "dem": "raster"}
        self.graph.roles = [{"id": 1, "name": "Analysts"}, {"id": 2, "name": "Clients"}]
        self.graph.layer_access = {"GRAPHVECTOR:rivers": {2}}
        self.sign_in()
        self.dock.show_tab("access")
        tab = self.dock._pages["access"]
        names = [tab.list.item(i).text() for i in range(tab.list.count())]
        self.assertEqual(names[0].split(":")[-1], "dem")
        self.assertEqual(tab.heading.text(), "Layers  3")
        self.assertEqual(tab.selected(), names[0])                   # the first layer, right away
        self.assertEqual(tab.editor_stack.currentIndex(), 1)

        tab.search.setText("riv")
        self.assertEqual(tab.summary.text(), "Showing 1 of 3 layers")
        self.assertTrue(tab.select("rivers"))
        self.assertEqual(tab.selected(), "GRAPHVECTOR:rivers")
        with_access = [tab.access.with_list.item(i).text() for i in range(tab.access.with_list.count())]
        self.assertEqual(with_access, ["Clients"])
        tab.access._toggle(tab.access.without_list.item(0))         # grant Analysts
        tab.access.save_button.click()
        self.assertEqual(self.graph.last_access_request["role_ids"], [1, 2])

        tab.search.setText("zzz")
        self.assertEqual(tab.list_stack.currentIndex(), 1)
        self.assertEqual(tab.empty_text.text(), "No layers match “zzz”.")
        tab.clear_button.click()
        self.assertEqual(tab.list.count(), 3)
        self.assertEqual(tab.selected(), "GRAPHVECTOR:rivers")      # kept

        del self.graph.layers["rivers"]                              # unpublished elsewhere
        session_module.session().refresh_layers()
        self.assertEqual(tab.list.count(), 2)
        self.assertEqual(tab.editor_stack.currentIndex(), 0)
        self.assertEqual(tab.selected(), "")


    def test_styles_tab_library_and_editor(self):
        self.graph.styles = {"polygon-blue", "point-red", "line-green"}
        self.graph.style_bodies = {"point-red": sld()}
        self.sign_in()
        self.dock.show_tab("styles")
        tab = self.dock._pages["styles"]
        self.assertEqual(tab.heading.text(), "Style Library  3")
        self.assertEqual(tab.summary.text(), "Styles available in this workspace.")
        self.assertEqual([tab.list.item(i).text() for i in range(tab.list.count())],
                         ["line-green", "point-red", "polygon-blue"])
        self.assertEqual(tab.panel.currentIndex(), 0)               # "Select a style to edit…"
        self.graph.styles.add("made-in-the-browser")                # Graph's web app adds one
        self.dock.show_tab("layers")
        self.dock.show_tab("styles")                                # read again when the tab opens
        self.assertEqual(tab.heading.text(), "Style Library  4")
        self.graph.styles.discard("made-in-the-browser")
        self.dock.show_tab("layers")
        self.dock.show_tab("styles")

        tab.search.setText("red")
        self.assertEqual(tab.summary.text(), "Showing 1 of 3 styles")
        tab.search.setText("zzz")
        self.assertEqual(tab.empty_text.text(), "No styles match “zzz”.")
        tab.clear_button.click()

        self.assertTrue(tab.open_style("point-red"))
        self.assertEqual(tab.body.toPlainText(), sld())
        self.assertEqual(tab.style_info.text(), "GRAPHVECTOR · SLD")
        tab.body.setPlainText(sld("<Rule><LineSymbolizer/></Rule>"))
        self.assertTrue(tab.save())
        self.assertIn(("PUT", "/graph/api/v1/geopublisher/styles/point-red"), self.graph.requests)
        self.assertEqual(self.graph.style_bodies["point-red"], sld("<Rule><LineSymbolizer/></Rule>"))
        self.assertTrue(tab.save_message.text().startswith("Saved point-red at "))

        saves = self.graph.requests.count(("PUT", "/graph/api/v1/geopublisher/styles/point-red"))
        tab.body.setPlainText("<StyledLayerDescriptor><NamedLayer>")  # checked before it's sent
        self.assertFalse(tab.save())
        self.assertIn("isn't valid XML", tab.save_message.text())
        self.assertEqual(self.graph.requests.count(("PUT", "/graph/api/v1/geopublisher/styles/point-red")), saves)
        tab.body.setPlainText(STAR_DIAMOND)        # Graph accepts it: saved, with a warning
        self.assertTrue(tab.save())
        self.assertEqual(self.graph.requests.count(("PUT", "/graph/api/v1/geopublisher/styles/point-red")), saves + 1)
        self.assertIn("but the web map may not draw all of it", tab.save_message.text())
        self.assertIn("The web map has no “star_diamond” marker", tab.save_message.text())
        self.assertFalse(tab.fix_body.isHidden())
        tab.fix_body.click()
        self.assertIn("<WellKnownName>star</WellKnownName>", tab.body.toPlainText())
        self.assertEqual(tab.save_message.text(), "Replaced star_diamond → star. Check the style, then save it.")
        self.assertTrue(tab.fix_body.isHidden())
        self.assertTrue(tab.save())

    def test_publish_says_which_markers_are_replaced(self):
        from qgis.core import Qgis, QgsMarkerSymbol, QgsSimpleMarkerSymbolLayer, QgsSingleSymbolRenderer, QgsVectorLayer
        layer = QgsVectorLayer("Point?crs=EPSG:3857&field=type:string", "airports", "memory")
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(1, 1)))
        layer.dataProvider().addFeatures([feature])
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol(
            [QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.DiamondStar)])))
        QgsProject.instance().addMapLayer(layer)
        self.sign_in()
        self.dock.open_publish(layer)
        page = self.dock.publish_page()
        note = "they&#x27;ll be replaced: star_diamond → star."   # rich text
        self.assertIn(note, page.checks_details.text())
        page.style_combo.setCurrentIndex(page.style_combo.findText("polygon-blue"))   # a Graph style
        self.assertNotIn(note, page.checks_details.text())

    def test_publish_refuses_svg_symbols_on_a_graph_without_icons(self):
        from qgis.core import (QgsMarkerSymbol, QgsPathResolver, QgsSingleSymbolRenderer, QgsSvgMarkerSymbolLayer,
                               QgsSymbolLayerUtils, QgsVectorLayer)
        layer = QgsVectorLayer("Point?crs=EPSG:3857", "planes", "memory")
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(1, 1)))
        layer.dataProvider().addFeatures([feature])
        svg = QgsSymbolLayerUtils.svgSymbolNameToPath("gpsicons/plane.svg", QgsPathResolver())
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol([QgsSvgMarkerSymbolLayer(svg)])))
        QgsProject.instance().addMapLayer(layer)
        self.graph.stores_icons = False             # before Graph task 3222 (test_icons covers uploading them)
        self.sign_in()
        self.dock.open_publish(layer)
        page = self.dock.publish_page()
        self.assertIn("images on this computer (plane.svg)", page.checks_label.text())
        self.assertFalse(page.publish_button.isEnabled())
        page.style_combo.setCurrentIndex(page.style_combo.findText("polygon-blue"))   # a Graph style
        self.assertNotIn("plane.svg", page.checks_label.text())
        self.assertTrue(page.publish_button.isEnabled())

    def test_styles_tab_creates_a_style(self):
        layer = make_vector_layer()
        QgsProject.instance().addMapLayer(layer)
        self.sign_in()
        self.dock.show_tab("styles")
        tab = self.dock._pages["styles"]
        tab.new_button.click()
        self.assertEqual(tab.panel.currentIndex(), 2)
        self.assertFalse(tab.create_button.isEnabled())               # needs a name and a body

        tab.new_name.setText("natura")
        tab.new_body.setPlainText('{"version": 8}')                   # not SLD
        self.assertFalse(tab.create())
        self.assertEqual(tab.create_message.text(), "Only SLD (XML) styles are supported — paste an SLD document.")

        tab.new_name.setText("polygon-blue")                          # taken
        tab.new_body.setPlainText(sld())
        self.assertFalse(tab.create())
        self.assertIn("already exists", tab.create_message.text())

        tab.new_name.setText("airports")                              # Graph or GeoServer would refuse
        tab.new_body.setPlainText("<StyledLayerDescriptor/>")
        self.assertFalse(tab.create())
        self.assertEqual(tab.create_message.text().splitlines()[0],
                         "The StyledLayerDescriptor needs a version attribute, for example version=\"1.0.0\".")
        tab.new_body.setPlainText(STAR_DIAMOND)
        self.assertFalse(tab.create())
        self.assertNotIn("airports", self.graph.style_bodies)
        tab.fix_new.click()
        self.assertTrue(tab.create())
        self.assertIn("<WellKnownName>star</WellKnownName>", self.graph.style_bodies["airports"])
        tab.new_button.click()

        tab.new_name.clear()
        self.assertTrue(tab.fill_from_layer(layer))                   # the QGIS layer's style
        self.assertEqual(tab.new_name.text(), "natura-2000")
        self.assertIn("PolygonSymbolizer", tab.new_body.toPlainText())
        self.assertTrue(tab.create())
        self.assertIn("PolygonSymbolizer", self.graph.style_bodies["natura-2000"])
        self.assertEqual(tab.panel.currentIndex(), 1)                 # opened in the editor
        self.assertEqual(tab.style_name.text(), "natura-2000")
        self.assertEqual(tab.list.currentItem().text(), "natura-2000")
        self.assertEqual(self.dock._items["styles"].count.text(), "4")
        self.assertIn("natura-2000", [self.dock.publish_page().style_combo.itemText(i)
                                      for i in range(self.dock.publish_page().style_combo.count())])

        tab.new_button.click()
        tab.cancel_create()                                           # back to the style being edited
        self.assertEqual(tab.panel.currentIndex(), 1)


class FirstStartTest(unittest.TestCase):
    """A new user's sign-in form names no server: they type their own, nothing is pre-filled."""

    def setUp(self):
        QgsSettings().remove("geopublisher")
        session_module.SESSION = None
        self.form = SignInForm()
        self.addCleanup(close_widget, self.form)
        self.form.show()
        self.form.activateWindow()
        QApplication.setActiveWindow(self.form)

    def test_no_server_is_filled_in(self):
        self.form.reset()
        self.assertEqual(settings.servers(), [])
        self.assertEqual(self.form.server.count(), 0)
        self.assertEqual(self.form.server.currentText(), "")
        self.assertIn("example", self.form.server.lineEdit().placeholderText())
        self.assertIs(QApplication.focusWidget(), self.form.server)          # start with the server

    def test_signing_in_without_a_server_asks_for_it(self):
        self.form.reset()
        self.form.token.setText("abc")
        self.assertFalse(self.form.sign_in())
        self.assertIn("Enter the server", self.form.error.text())

    def test_no_silent_sign_in_without_a_server(self):
        with mock.patch.object(session_module.Session, "sign_in_with_token") as token, \
                mock.patch.object(session_module.Session, "sign_in") as password:
            self.assertFalse(session_module.session().try_remembered_sign_in())
        token.assert_not_called()
        password.assert_not_called()


class SignInMessagesTest(unittest.TestCase):
    """The sign-in form says what to do in one plain sentence; the technical reason (which right,
    which status) goes to the details a problem report collects, for support."""

    def setUp(self):
        self.graph = FakeGraph()
        session_module.SESSION = None
        self.form = SignInForm()
        self.addCleanup(close_widget, self.form)
        self.form.show()
        self.form.server.setCurrentText(self.graph.url)
        self.form.remember.setChecked(False)

    def tearDown(self):
        self.graph.close()
        settings.remember_method(self.graph.url, settings.PASSWORD)

    def use(self, method):
        self.form.method.setCurrentIndex(self.form.method.findData(method))

    def fails_with(self, message):
        self.assertFalse(self.form.sign_in())
        self.assertEqual(self.form.error.text(), message)
        self.assertTrue(self.form.report.isVisibleTo(self.form))
        return report.build(session_module.session())[1]

    def test_heading_and_hints(self):
        self.assertIn("Sign in", [label.text() for label in self.form.findChildren(QLabel)])
        self.use(settings.API_TOKEN)
        self.assertEqual(self.form.hint.text(), "Need an API token? Ask your administrator.")
        self.use(settings.PASSWORD)
        self.assertTrue(self.form.hint.text().startswith("Need an account? Ask your administrator."))
        self.assertFalse(self.form.report.isVisibleTo(self.form))       # nothing to report yet

    def test_wrong_api_token(self):
        self.use(settings.API_TOKEN)
        self.form.token.setText("01JWRONG")
        details = self.fails_with("This API token isn't valid. Check it, or ask your administrator for help.")
        self.assertIn("401", details)
        self.assertIn("Invalid claims", details)
        self.assertNotIn("01JWRONG", details)
        with mock.patch.object(report, "send") as send:
            self.form.report.click()
        subject, body = send.call_args[0][1:]
        self.assertIn(f"Step: Sign in to {self.graph.url}", body)
        self.assertIn("Error: This API token isn't valid.", body)

    def test_wrong_password(self):
        self.use(settings.PASSWORD)
        self.form.username.setText("analyst1")
        self.form.password.setText("nope")
        details = self.fails_with("Wrong username or password. Check them, or ask your administrator for help.")
        self.assertIn("401", details)
        self.assertNotIn("nope", details)

    def test_api_token_without_the_publishing_right(self):
        self.graph.api_tokens = {"01JREAD": {"rights": {"READ_GEOSERVER"}}}
        self.use(settings.API_TOKEN)
        self.form.token.setText("01JREAD")
        details = self.fails_with("This API token can't publish layers. Ask your administrator for help.")
        self.assertIn("403", details)
        self.assertIn("WRITE_PUBLISHING", details)

    def test_api_token_without_a_workspace(self):
        self.graph.api_tokens = {"01JNOWS": {"rights": {"WRITE_PUBLISHING"}, "workspace": ""}}
        self.use(settings.API_TOKEN)
        self.form.token.setText("01JNOWS")
        details = self.fails_with("This API token can't publish yet: it has no workspace. "
                                  "Ask your administrator for help.")
        self.assertIn("geopublisher:workspace", details)

    def test_account_without_a_workspace(self):
        self.graph.workspace = ""
        self.use(settings.PASSWORD)
        self.form.username.setText("analyst1")
        self.form.password.setText("secret")
        details = self.fails_with("This account can't publish yet: it has no workspace. "
                                  "Ask your administrator for help.")
        self.assertIn("workspace", details)

    def test_wrong_address(self):
        self.form.server.setCurrentText(self.graph.url + "/elsewhere")
        for method in (settings.API_TOKEN, settings.PASSWORD):
            self.use(method)
            self.form.token.setText("01JTOKEN")
            self.form.username.setText("analyst1")
            self.form.password.setText("secret")
            details = self.fails_with("No GeoPublisher server answered at this address. "
                                      "Use the address you open the web app with.")
            self.assertIn("404", details)


class SignInLayoutTest(unittest.TestCase):
    """The rows of the sign-in method not in use take no space: no gap where they would be."""

    def setUp(self):
        self.form = SignInForm()
        self.addCleanup(close_widget, self.form)
        self.form.show()

    def gap(self, method, above, below):
        self.form.method.setCurrentIndex(self.form.method.findData(method))
        self.form.adjustSize()
        QApplication.processEvents()
        return below.geometry().top() - above.geometry().bottom()

    def test_hidden_rows_leave_no_gap(self):
        form = self.form
        row_gap = self.gap(settings.API_TOKEN, form.server, form.method)
        self.assertEqual(self.gap(settings.API_TOKEN, form.method, form.token), row_gap)
        self.assertEqual(self.gap(settings.PASSWORD, form.method, form.username), row_gap)
        self.assertEqual(self.gap(settings.PASSWORD, form.username, form.password), row_gap)
        self.assertEqual(self.gap(settings.PASSWORD, form.password, form.remember),
                         self.gap(settings.API_TOKEN, form.token, form.remember))


if __name__ == "__main__":
    unittest.main()
