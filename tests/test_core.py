"""Rules, client (over real HTTP against FakeGraph), settings and style export."""

import time
import unittest

from qgis_env import app

app()

from qgis.core import QgsApplication, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QUrl  # noqa: E402
from qgis.PyQt.QtNetwork import QNetworkRequest  # noqa: E402

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import rules, settings  # noqa: E402
from geopublisher.core.client import (  # noqa: E402
    GraphClient, GraphError, jwt_expiry, normalize_server_url, recent_problems)
from geopublisher.core import sld_check  # noqa: E402
from geopublisher.core.style_export import StyleExporter  # noqa: E402


class RulesTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(rules.name_from_text("Natura_2000 Sites (EU)"), "natura-2000-sites-eu")
        self.assertEqual(rules.name_from_text("__"), "")
        self.assertEqual(len(rules.name_from_text("a" * 100)), 63)
        self.assertIsNone(rules.name_error("natura2000-sites"))
        self.assertIsNotNone(rules.name_error("Natura"))
        self.assertIsNotNone(rules.name_error("with_underscore"))
        self.assertIsNotNone(rules.name_error("-start"))
        self.assertIsNotNone(rules.name_error("a" * 64))

    def test_titles(self):
        self.assertEqual(rules.title_from_text("flood_depth-ro"), "Flood Depth Ro")

    def test_layer_status(self):
        failed = {"type": "Failed", "status": "True", "message": " no such store "}
        self.assertEqual(rules.layer_status(None), ("Unknown", ""))
        self.assertEqual(rules.layer_status({"ready": True}), ("Ready", ""))
        self.assertEqual(rules.layer_status({"ready": False}), ("Pending", ""))
        self.assertEqual(rules.layer_status({"ready": False, "conditions": [failed]}), ("Failed", "no such store"))
        self.assertEqual(rules.layer_status({"ready": True, "conditions": [failed]})[0], "Failed")   # Failed wins
        self.assertEqual(rules.layer_status(
            {"ready": False, "conditions": [{"type": "Failed", "status": "False"}]}), ("Pending", ""))

    def test_target_table_as_graph_names_it(self):
        self.assertEqual(rules.table_name("GRAPHVECTOR", "natura-2000"), "graphvector_natura_2000")
        self.assertEqual(rules.table_name("GRAPHVECTOR", "x", " My-Table.v2 "), "my_table_v2")
        self.assertEqual(rules.table_name("WS", "x", "__a__"), "a")

    def test_table_graph_can_import_into(self):
        """Graph's import DAG (dag_import_vector_to_postgis validate_conf) refuses a table that
        isn't a plain PostgreSQL identifier of at most 63 characters; Graph then says only
        "import job failed"."""
        self.assertIsNone(rules.table_error("geopublisher_natura_2000"))
        self.assertIsNone(rules.table_error("_" + "a" * 62))
        table = "geopublisher_ch_seismic_zones_sia261_seismic_zones_sia261_test_applied_style"
        self.assertEqual(rules.table_error(table),
                         f"The table name {table} has 76 characters; the server's import allows at most 63.")
        self.assertIn("start with a letter or '_'", rules.table_error("2024_floods"))
        self.assertIsNotNone(rules.table_error(""))

    def test_name_suggested_for_a_workspace_fits_its_table(self):
        """For a vector the suggested name leaves room for <workspace>_ in the table (63 in all),
        cut where a word ends."""
        text = "ch-seismic-zones-sia261-seismic-zones-sia261-test-applied-style"
        self.assertEqual(rules.name_from_text(text), text)                    # a valid name, 63
        name = rules.name_from_text(text, workspace="geopublisher")
        self.assertEqual(name, "ch-seismic-zones-sia261-seismic-zones-sia261-test")
        self.assertIsNone(rules.table_error(rules.table_name("geopublisher", name)))
        self.assertEqual(rules.name_from_text("natura-2000", workspace="geopublisher"), "natura-2000")
        self.assertEqual(len(rules.name_from_text("a" * 100, workspace="geopublisher")), 50)   # no '-'

    def test_name_suggested_for_a_workspace_too_long_for_any_table(self):
        """A workspace of 62 characters or more leaves no room for a name in <workspace>_<name>:
        the suggestion is then a valid name as without a workspace (the Target Table is the way
        out), never longer than a name may be, nor empty or ending with '-'."""
        text = "ch-seismic-zones-sia261-seismic-zones-sia261-test-applied-style-extra"
        for workspace in ("w" * 62, "w" * 70):
            self.assertEqual(rules.name_from_text(text, workspace=workspace), rules.name_from_text(text))
            self.assertEqual(rules.name_from_text("Flood Zones", workspace=workspace), "flood-zones")
            self.assertEqual(rules.name_from_text("a" * 100, workspace=workspace), "a" * 63)
            self.assertIsNone(rules.name_error(rules.name_from_text(text, workspace=workspace)))

    def test_keywords_keep_the_ones_that_are_not_use_cases(self):
        self.assertEqual(rules.ordered_keywords(["legacy", "GeoTIFF", "portfolio", "legacy", "", "point"]),
                         ["point", "legacy", "GeoTIFF", "portfolio"])

    def test_urls(self):
        self.assertEqual(normalize_server_url("geopublisher.example.com/graph/"), "https://geopublisher.example.com")
        self.assertEqual(normalize_server_url("https://x.ro/graph/api/v1"), "https://x.ro")
        self.assertEqual(normalize_server_url("https://graph-pr-430.platform.example.internal/graph/ui/"),
                         "https://graph-pr-430.platform.example.internal")
        self.assertEqual(normalize_server_url("x.ro/graph/ui/map?layer=a#b"), "https://x.ro")
        self.assertEqual(normalize_server_url("https://x.ro/apps/graph/ui"), "https://x.ro/apps")
        self.assertEqual(normalize_server_url("http://127.0.0.1:8080"), "http://127.0.0.1:8080")
        self.assertEqual(normalize_server_url(""), "")


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.graph = FakeGraph()
        self.client = GraphClient(self.graph.url, "analyst1", "secret")

    def tearDown(self):
        self.graph.close()

    def test_sign_in_reads_workspace(self):
        info = self.client.sign_in()
        self.assertEqual(self.client.workspace, "GRAPHVECTOR")
        self.assertIn("polygon-blue", info["styles"])

    def test_an_error_isnt_answered_from_the_cache(self):
        """QGIS keeps its answers in a network cache shared by every QGIS run, and answers a failed
        request from it: an error after a success at the same URL must still be an error."""
        self.client.sign_in()
        self.assertTrue(self.client.stores_icons())                   # a 200, now in QGIS's cache
        self.graph.stores_icons = 500                                 # Graph fails to answer
        with self.assertRaises(GraphError) as raised:
            self.client.stores_icons()
        self.assertEqual(raised.exception.status, 500)

    def test_a_patch_waits_without_taking_clicks(self):
        """Code review: the other requests keep QGIS waiting while they run; a PATCH (a layer's
        style, use cases or map popup) waited in an event loop that took clicks and typing, so a
        click on another layer meanwhile changed the layer the Layer Status pane was saving for.
        It waits like the others: clicks and typing are handled once the answer is in."""
        from unittest import mock
        from qgis.PyQt.QtCore import QEventLoop
        from geopublisher.core import http
        waits = []

        class Loop(QEventLoop):
            def exec(self, flags=QEventLoop.ProcessEventsFlag.AllEvents):
                waits.append(flags)
                return super().exec(flags)

        self.client.sign_in()
        self.graph.layers["roads"] = "vector"
        with mock.patch.object(http, "QEventLoop", Loop):
            self.client.set_layer_keywords("vector", "roads", ["point"])
        self.assertEqual(self.graph.layer_keywords["roads"], ["point"])
        self.assertTrue(waits)
        self.assertTrue(all(flags & QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents for flags in waits))

    def test_wrong_password(self):
        with self.assertRaises(GraphError) as ctx:
            GraphClient(self.graph.url, "analyst1", "nope").sign_in()
        self.assertIn("Wrong username or password", str(ctx.exception))

    def test_unreachable_server(self):
        with self.assertRaises(GraphError) as ctx:
            GraphClient("http://127.0.0.1:9", "a", "b").sign_in()
        self.assertIn("Cannot reach", str(ctx.exception))

    def test_signs_in_again_when_session_rejected(self):
        self.client.sign_in()
        self.graph.reject_next_token = True
        self.assertEqual(self.client.layers(), [])
        logins = [r for r in self.graph.requests if r[1].endswith("/login")]
        self.assertEqual(len(logins), 2)

    def test_signs_in_again_before_expiry(self):
        self.graph.jwt_lifetime = 60  # inside the 120 s margin
        self.client.sign_in()
        self.client.layers()
        logins = [r for r in self.graph.requests if r[1].endswith("/login")]
        self.assertGreaterEqual(len(logins), 2)

    def test_jwt_expiry(self):
        from fake_graph import make_jwt
        exp = int(time.time()) + 10
        self.assertEqual(jwt_expiry(make_jwt(exp)), exp)
        self.assertEqual(jwt_expiry("garbage"), 0)

    def test_rights_from_the_token(self):
        from fake_graph import make_jwt
        from geopublisher.core.client import jwt_rights
        self.assertEqual(jwt_rights(make_jwt(0, ["WRITE_PUBLISHING", "READ_RIGHTS"])),
                         {"WRITE_PUBLISHING", "READ_RIGHTS"})
        self.assertIsNone(jwt_rights("garbage"))                    # not listed: unknown
        self.client.sign_in()
        self.assertEqual(self.client.rights, {"READ_PUBLISHING", "MANAGE_ROLES_SUBSET_LAYER_ACCESS"})
        self.assertTrue(self.client.can_manage_access)
        self.graph.can_manage_access = False
        self.client.sign_in()
        self.assertFalse(self.client.can_manage_access)
        self.client.rights = {"WRITE_PUBLISHING"}                   # publishing admins manage it too
        self.assertTrue(self.client.can_manage_access)
        self.client.rights = None
        self.assertTrue(self.client.can_manage_access)

    def test_sign_in_with_api_token(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        client = GraphClient.with_api_token(self.graph.url, ' "Bearer 01JTOKEN" ')
        client.sign_in()
        self.assertEqual(client.workspace, "GRAPHVECTOR")
        self.assertEqual(client.username, "API token")
        self.assertFalse(client.can_manage_access)                 # Graph keeps layer access for users
        self.assertEqual(client.layers(), [])
        self.assertFalse([r for r in self.graph.requests if r[1].endswith("/login")])

    def test_api_token_refused(self):
        self.graph.api_tokens = {"01READ": {"rights": {"READ_GEOSERVER"}},
                                 "01NOWS": {"rights": {"WRITE_PUBLISHING"}, "workspace": ""}}
        for token, message, detail in (
                ("01READ", "This API token can't publish layers.", "WRITE_PUBLISHING right"),
                ("01NOWS", "This API token can't publish yet: it has no workspace.",
                 "geopublisher:workspace on one of the token's roles"),
                ("01WRONG", "This API token isn't valid.", "only allowed from other IP addresses")):
            with self.assertRaises(GraphError) as ctx:
                GraphClient.with_api_token(self.graph.url, token).sign_in()
            self.assertIn(message, str(ctx.exception))
            self.assertIn("administrator for help.", str(ctx.exception))
            self.assertIn(detail, ctx.exception.detail)                # for the problem report
            self.assertIn(detail, recent_problems()[-1])
        requests = len(self.graph.requests)
        with self.assertRaises(GraphError):
            GraphClient.with_api_token(self.graph.url, "01WRONG").layers()
        self.assertEqual(len(self.graph.requests), requests + 1)    # a token isn't retried

    def test_refusals_are_short_and_keep_the_reason(self):
        """A 403 says what happened and to ask the administrator; the call, its status and the
        server's answer go to the problem report."""
        from geopublisher.core.http import Response
        answer = b'{"message": "Insufficient rights for this operation"}'
        client = GraphClient("https://server.test", "analyst1", "secret",
                             transport=lambda *args, **kwargs: Response(403, answer))
        client._jwt, client._jwt_exp = "a.b.c", time.time() + 3600
        with self.assertRaises(GraphError) as ctx:
            client.create_style("roads", "<sld/>")
        self.assertEqual(str(ctx.exception), "This account can't publish layers. Ask your administrator for help.")
        with self.assertRaises(GraphError) as ctx:
            client.unpublish("vector", "roads")
        self.assertEqual(str(ctx.exception), "You aren't allowed to do this. Ask your administrator for help.")
        self.assertIn("DELETE /geopublisher/vector/roads → 403: Insufficient rights", ctx.exception.detail)
        self.assertIn("DELETE /geopublisher/vector/roads → 403", recent_problems()[-1])

    def test_duplicate_layer_message(self):
        import tempfile, os
        self.client.sign_in()
        self.graph.layers["taken"] = "raster"
        path = os.path.join(tempfile.mkdtemp(), "taken.tif")
        with open(path, "wb") as f:
            f.write(b"II*\x00")
        with self.assertRaises(GraphError) as ctx:
            self.client.publish_raster(path, "taken", "Taken", "raster", ["GeoTIFF", "hazardlookup"])
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("already exists", str(ctx.exception))
        fields = self.graph.last_upload["fields"]
        self.assertEqual([v for k, v in fields if k == "keywords"], ["GeoTIFF", "hazardlookup"])
        self.assertEqual(self.graph.last_upload["files"]["file"][1], b"II*\x00")

    def test_style_names_are_unique_across_workspaces(self):
        self.client.sign_in()
        self.graph.other_styles = {"roads", "roads-2"}        # another workspace has them
        self.graph.styles.add("roads-3")
        self.assertEqual(self.client.create_unique_style("roads", "<sld/>"), "roads-4")
        self.assertTrue(self.client.style_exists("roads"))
        self.assertFalse(self.client.style_exists("roads-5"))

    def test_unpublish(self):
        self.client.sign_in()
        self.graph.layers["old"] = "vector"
        self.client.unpublish("vector", "old")
        self.assertNotIn("old", self.graph.layers)


class SettingsTest(unittest.TestCase):
    def test_password_round_trip(self):
        settings.save_password("https://example.test", "analyst1", "secret")
        self.assertEqual(settings.load_password("https://example.test"), ("analyst1", "secret"))
        settings.forget_password("https://example.test")
        self.assertEqual(settings.load_password("https://example.test"), ("", ""))

    def test_password_not_in_plain_settings(self):
        from qgis.core import QgsSettings
        settings.save_password("https://example.test", "analyst1", "s3cr3t-value")
        s = QgsSettings()
        values = [str(s.value(k)) for k in s.allKeys() if k.startswith("geopublisher")]
        self.assertFalse(any("s3cr3t-value" in v for v in values))

    def test_api_token_round_trip(self):
        settings.save_api_token("https://example.test", "01JTOKEN")
        settings.remember_method("https://example.test", settings.API_TOKEN)
        self.assertEqual(settings.load_api_token("https://example.test"), "01JTOKEN")
        self.assertEqual(settings.method_for("https://example.test"), settings.API_TOKEN)
        settings.forget_api_token("https://example.test")
        self.assertEqual(settings.load_api_token("https://example.test"), "")
        settings.remember_method("https://example.test", settings.PASSWORD)

    def test_wms_token_sets_authorization_header(self):
        cfg_id = settings.save_wms_token("https://example.test", "01JTOKEN")
        self.assertEqual(settings.wms_authcfg("https://example.test"), cfg_id)
        request = QNetworkRequest(QUrl("https://example.test/graph/layers/wms"))
        result = QgsApplication.authManager().updateNetworkRequest(request, cfg_id)
        if isinstance(result, tuple):
            request = result[-1]
        self.assertEqual(bytes(request.rawHeader(b"Authorization")), b"01JTOKEN")


class StyleTest(unittest.TestCase):
    def test_vector_sld(self):
        layer = QgsVectorLayer("Polygon?crs=EPSG:4326&field=Kind:string", "areas", "memory")
        ok, sld = StyleExporter.layer_to_sld(layer)
        self.assertTrue(ok, sld)
        self.assertIn("PolygonSymbolizer", sld)
        self.assertNotIn("se:", sld)

    def test_qgis_markers_geoserver_lacks_are_replaced(self):
        from qgis.core import Qgis, QgsMarkerSymbol, QgsSimpleMarkerSymbolLayer, QgsSingleSymbolRenderer
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "airports", "memory")
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol(
            [QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.DiamondStar)])))
        self.assertIn("star_diamond", StyleExporter.layer_to_sld(layer)[1])
        ok, sld, replaced = StyleExporter.export(layer)
        self.assertTrue(ok, sld)
        self.assertEqual(replaced, [("star_diamond", "star")])
        self.assertNotIn("star_diamond", sld)
        self.assertEqual(sld_check.problems(sld), [])


    def _labelled(self, settings_fn=None):
        from qgis.core import QgsPalLayerSettings, QgsTextFormat, QgsVectorLayerSimpleLabeling
        layer = QgsVectorLayer("Point?crs=EPSG:3857&field=Name:string&field=pop:integer", "cities", "memory")
        settings = QgsPalLayerSettings()
        settings.fieldName, settings.enabled = "Name", True
        settings.setFormat(QgsTextFormat())
        if settings_fn:
            settings_fn(settings)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(settings))
        layer.setLabelsEnabled(True)
        return layer

    def test_labels_are_exported(self):
        """QGIS labels reach Graph's map: the renderer alone leaves them out."""
        ok, sld, _replaced = StyleExporter.export(self._labelled())
        self.assertTrue(ok, sld)
        self.assertIn("sld:TextSymbolizer", sld)
        self.assertIn("<ogc:PropertyName>name</ogc:PropertyName>", sld)     # lower case, as the PostGIS column
        self.assertIn("PointSymbolizer", sld)                                # the symbols are still there
        self.assertNotIn("se:", sld)
        self.assertEqual(sld_check.problems(sld), [])

    def test_label_scale_range(self):
        def scale(s):
            s.scaleVisibility, s.minimumScale, s.maximumScale = True, 500000, 1000
        sld = StyleExporter.export(self._labelled(scale))[1]
        label_rule = next(r for r in sld.split("<sld:Rule>") if "TextSymbolizer" in r)
        self.assertIn("<sld:MinScaleDenominator>1000</sld:MinScaleDenominator>", label_rule)
        self.assertIn("<sld:MaxScaleDenominator>500000</sld:MaxScaleDenominator>", label_rule)

    def test_label_halo_and_rules(self):
        from qgis.core import QgsPalLayerSettings, QgsRuleBasedLabeling, QgsTextBufferSettings
        def halo(s):
            fmt = s.format()
            buffer = QgsTextBufferSettings()
            buffer.setEnabled(True)
            fmt.setBuffer(buffer)
            s.setFormat(fmt)
        self.assertIn("sld:Halo", StyleExporter.export(self._labelled(halo))[1])
        layer = self._labelled()
        root = QgsRuleBasedLabeling.Rule(None)
        root.appendChild(QgsRuleBasedLabeling.Rule(QgsPalLayerSettings(layer.labeling().settings()), 1000, 250000,
                                                   '"pop" > 5000'))
        layer.setLabeling(QgsRuleBasedLabeling(root))
        sld = StyleExporter.export(layer)[1]
        self.assertIn("ogc:PropertyIsGreaterThan", sld)
        self.assertIn("<sld:MaxScaleDenominator>250000</sld:MaxScaleDenominator>", sld)

    def _scale_layer(self, zoomed_out=2500000, zoomed_in=1000):
        layer = self._labelled()
        layer.setScaleBasedVisibility(True)
        layer.setMinimumScale(zoomed_out)
        layer.setMaximumScale(zoomed_in)
        return layer

    def test_layer_scale_range_on_every_rule(self):
        """Layer Properties → Rendering → Scale dependent visibility: symbols and labels alike."""
        sld = StyleExporter.export(self._scale_layer())[1]
        rules = sld.split("<sld:Rule>")[1:]
        self.assertEqual(len(rules), 2)                                       # the symbols and the labels
        for rule in rules:
            self.assertIn("<sld:MinScaleDenominator>1000</sld:MinScaleDenominator>", rule)
            self.assertIn("<sld:MaxScaleDenominator>2500000</sld:MaxScaleDenominator>", rule)
            self.assertLess(rule.index("MaxScaleDenominator"), rule.index("Symbolizer"))   # before, as SLD wants
        self.assertEqual(sld_check.problems(sld), [])

    def test_layer_scale_range_keeps_the_rules_own(self):
        from qgis.core import QgsMarkerSymbol, QgsRuleBasedRenderer
        layer = self._scale_layer(zoomed_out=500000, zoomed_in=0)               # no zoomed-in limit
        layer.setLabelsEnabled(False)
        root = QgsRuleBasedRenderer.Rule(None)
        root.appendChild(QgsRuleBasedRenderer.Rule(QgsMarkerSymbol.createSimple({}), 2000, 1000000, '"pop" > 5'))
        root.appendChild(QgsRuleBasedRenderer.Rule(QgsMarkerSymbol.createSimple({}), 0, 0, '"pop" <= 5'))
        layer.setRenderer(QgsRuleBasedRenderer(root))
        sld = StyleExporter.export(layer)[1]
        first, second = sld.split("<sld:Rule>")[1:]
        self.assertIn("<sld:MinScaleDenominator>2000</sld:MinScaleDenominator>", first)       # the rule's own
        self.assertIn("<sld:MaxScaleDenominator>500000</sld:MaxScaleDenominator>", first)      # inside the layer's
        self.assertLess(first.index("ogc:Filter"), first.index("MinScaleDenominator"))         # after the Filter
        self.assertNotIn("MinScaleDenominator", second)
        self.assertIn("<sld:MaxScaleDenominator>500000</sld:MaxScaleDenominator>", second)

    def test_layer_scale_range_on_else_and_label_rules(self):
        from qgis.core import QgsMarkerSymbol, QgsPalLayerSettings, QgsRuleBasedLabeling, QgsRuleBasedRenderer
        layer = self._scale_layer(zoomed_out=500000, zoomed_in=1000)
        root = QgsRuleBasedRenderer.Rule(None)
        root.appendChild(QgsRuleBasedRenderer.Rule(QgsMarkerSymbol.createSimple({}), 0, 0, '"pop" > 5'))
        root.appendChild(QgsRuleBasedRenderer.Rule(QgsMarkerSymbol.createSimple({}), 0, 0, "", "", "", True))
        layer.setRenderer(QgsRuleBasedRenderer(root))
        settings = QgsPalLayerSettings()
        settings.fieldName = "name"
        labels = QgsRuleBasedLabeling.Rule(None)
        labels.appendChild(QgsRuleBasedLabeling.Rule(settings, 0, 100000))     # labels only past 1:100,000
        layer.setLabeling(QgsRuleBasedLabeling(labels))
        sld = StyleExporter.export(layer)[1]
        _, otherwise, label = sld.split("<sld:Rule>")[1:]
        self.assertLess(otherwise.index("ElseFilter"), otherwise.index("MinScaleDenominator"))
        self.assertIn("<sld:MaxScaleDenominator>500000</sld:MaxScaleDenominator>", otherwise)
        self.assertIn("TextSymbolizer", label)
        self.assertIn("<sld:MinScaleDenominator>1000</sld:MinScaleDenominator>", label)
        self.assertIn("<sld:MaxScaleDenominator>100000</sld:MaxScaleDenominator>", label)     # the labels' own
        self.assertEqual(sld_check.problems(sld), [])

    def test_no_layer_scale_range(self):
        layer = self._scale_layer()
        layer.setScaleBasedVisibility(False)                                   # set, but switched off
        self.assertNotIn("2500000", StyleExporter.export(layer)[1])

    def test_labels_switched_off(self):
        layer = self._labelled()
        layer.setLabelsEnabled(False)
        self.assertNotIn("TextSymbolizer", StyleExporter.export(layer)[1])


SLD = ('<StyledLayerDescriptor version="1.0.0" xmlns="http://www.opengis.net/sld" '
       'xmlns:sld="http://www.opengis.net/sld"><NamedLayer><Name>a</Name><UserStyle><FeatureTypeStyle>'
       "<sld:Rule><sld:PointSymbolizer><sld:Graphic><sld:Mark><sld:WellKnownName>{}</sld:WellKnownName>"
       "</sld:Mark></sld:Graphic></sld:PointSymbolizer></sld:Rule>"
       "</FeatureTypeStyle></UserStyle></NamedLayer></StyledLayerDescriptor>")


class SvgStyleTest(unittest.TestCase):
    def test_svg_symbols_export_with_xlink_and_are_refused(self):
        from qgis.core import (QgsMarkerSymbol, QgsPathResolver, QgsSingleSymbolRenderer,
                               QgsSvgMarkerSymbolLayer, QgsSymbolLayerUtils)
        svg = QgsSymbolLayerUtils.svgSymbolNameToPath("gpsicons/plane.svg", QgsPathResolver())
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "planes", "memory")
        layer.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol([QgsSvgMarkerSymbolLayer(svg)])))
        ok, sld, _replaced = StyleExporter.export(layer)
        self.assertTrue(ok, sld)
        self.assertIn('xmlns:xlink="http://www.w3.org/1999/xlink"', sld)     # GeoServer needs it declared
        self.assertEqual(sld_check.local_images(sld), ["plane.svg"])
        self.assertEqual(len(sld_check.problems(sld)), 1)
        self.assertIn("images on this computer (plane.svg)", sld_check.problems(sld)[0])


class SldCheckTest(unittest.TestCase):
    def test_images(self):
        graphic = ('<sld:PointSymbolizer><sld:Graphic><sld:ExternalGraphic><sld:OnlineResource '
                   'xlink:type="simple" xlink:href="{}"/><sld:Format>image/svg+xml</sld:Format>'
                   "</sld:ExternalGraphic></sld:Graphic></sld:PointSymbolizer>")
        body = SLD.format("circle").replace("<sld:Rule>", "<sld:Rule>" + graphic, 1)
        with_xlink = body.replace("<StyledLayerDescriptor ", '<StyledLayerDescriptor xmlns:xlink="http://www.w3.org/1999/xlink" ', 1)
        for href in ("marker.svg", "https://example.com/a.svg"):              # uploaded asset, URL
            self.assertEqual(sld_check.problems(with_xlink.format(href)), [], href)
        for href, name in (("/Users/me/icons/airport.svg?fill=%23ff0000", "airport.svg"),
                           ("gpsicons/plane.svg", "plane.svg"), ("file:///tmp/a.png", "a.png"),
                           ("C:\\icons\\b.svg", "b.svg"), ("base64:PHN2Zz4=", "embedded image")):
            self.assertEqual(sld_check.local_images(with_xlink.format(href)), [name], href)
        self.assertEqual(sld_check.problems(body.format("marker.svg")),
                         ['The SLD uses xlink: without declaring it; add '
                          'xmlns:xlink="http://www.w3.org/1999/xlink" to the StyledLayerDescriptor.'])
        self.assertEqual(sld_check.problems(sld_check.declare_xlink(body.format("marker.svg"))), [])


    def test_structure(self):
        self.assertEqual(sld_check.problems(""), ["The style body is empty."])
        self.assertEqual(sld_check.problems('{"version": 8}'), [sld_check.NOT_SLD])
        self.assertRegex(sld_check.problems("<StyledLayerDescriptor>")[0],
                         r"^The SLD isn't valid XML \(line 1, column \d+\): no element found\.$")
        self.assertEqual(sld_check.problems('<StyledLayerDescriptor version="1.0.0"/>'), [
            "The SLD needs a NamedLayer or UserLayer.", "The SLD needs a UserStyle.",
            "The SLD needs a FeatureTypeStyle.", "The SLD needs at least one Rule."])
        self.assertEqual(sld_check.problems("<sld/>")[0],
                         "The SLD needs a StyledLayerDescriptor element.")
        self.assertEqual(sld_check.problems(SLD.format("circle")), [])
        # As Graph's validator: element names in any case, version in any namespace.
        loose = ('<sld:styledLayerDescriptor xmlns:sld="http://www.opengis.net/sld" '
                 'xmlns:se="http://www.opengis.net/se" se:version="1.1.0"><sld:namedlayer><sld:userstyle>'
                 '<sld:featuretypestyle><sld:rule/></sld:featuretypestyle></sld:userstyle></sld:namedlayer>'
                 '</sld:styledLayerDescriptor>')
        self.assertEqual(sld_check.problems(loose), [])
        self.assertEqual(sld_check.check(SLD.format("star_diamond"))[0], [])        # a warning only
        self.assertEqual(len(sld_check.check(SLD.format("star_diamond"))[1]), 1)

    def test_markers(self):
        for name in ("star", "qgis://diamond", "shape://vertline", "ttf://Webdings#0x0064", " circle "):
            self.assertEqual(sld_check.problems(SLD.format(name)), [], name)
        self.assertEqual(sld_check.problems(SLD.format("star_diamond")),
                         ["The web map has no “star_diamond” marker; the closest it has is “star”."])
        self.assertEqual(sld_check.unsupported_marks(SLD.format("qgis://heart")), ["qgis://heart"])
        self.assertIn("Use one of: arrow, arrowhead", sld_check.problems(SLD.format("blob"))[0])

        body, replaced = sld_check.replace_marks(SLD.format("qgis://heart") + SLD.format("star_diamond"))
        self.assertEqual(replaced, [("qgis://heart", "circle"), ("star_diamond", "star")])
        self.assertIn("<sld:WellKnownName>circle</sld:WellKnownName>", body)
        self.assertEqual(sld_check.describe(replaced), "qgis://heart → circle, star_diamond → star")
        self.assertEqual(sld_check.replace_marks(SLD.format("blob")), (SLD.format("blob"), []))


if __name__ == "__main__":
    unittest.main()
