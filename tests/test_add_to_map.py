"""Add to map: the layer name comes from Graph's WMS capabilities, read with the WMS token."""

import os
import unittest
from unittest import mock

from qgis_env import app

app()

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsDataSourceUri,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
)

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import settings, wms  # noqa: E402
from geopublisher.core.client import recent_problems  # noqa: E402
from geopublisher.ui import add_to_map as atm  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402


class MatchTest(unittest.TestCase):
    def test_match(self):
        """Only the publishing workspace's name (or the bare name): Graph's map serves a published
        layer as <workspace>:<name>, and another workspace's same-name layer isn't it."""
        names = ["GRAPHVECTOR:roads", "GRAPHRASTER:timis-dem", "OTHER:timis-dem", "plain"]
        self.assertEqual(wms.match(names, "timis-dem", "GRAPHRASTER"), "GRAPHRASTER:timis-dem")
        self.assertEqual(wms.match(names, "timis-dem", "OTHER"), "OTHER:timis-dem")
        self.assertEqual(wms.match(names, "timis-dem", "GRAPHVECTOR"), "")
        self.assertEqual(wms.match(names, "roads", "OTHER"), "")
        self.assertEqual(wms.match(names, "plain", "GRAPHVECTOR"), "plain")
        self.assertEqual(wms.match(names + ["GRAPHVECTOR:plain"], "plain", "GRAPHVECTOR"), "GRAPHVECTOR:plain")
        self.assertEqual(wms.match(names, "missing", "GRAPHVECTOR"), "")

    def test_layer_crs_includes_inherited(self):
        """WMS 1.3.0 layers inherit their parents' CRSs: Graph lists EPSG:4326 only on the top layer."""
        xml = ("<WMS_Capabilities xmlns='http://www.opengis.net/wms'><Capability>"
               "<Layer><CRS>EPSG:3857</CRS><CRS>EPSG:4326</CRS>"
               "<Layer><Name>ws:countries</Name><CRS>CRS:84</CRS></Layer>"
               "<Layer><Name>group</Name><Layer><Name>ws:rivers</Name></Layer></Layer>"
               "</Layer></Capability></WMS_Capabilities>")
        self.assertEqual(wms.layer_crs(xml, "ws:countries"), ("EPSG:3857", "EPSG:4326", "CRS:84"))
        self.assertEqual(wms.layer_crs(xml, "ws:rivers"), ("EPSG:3857", "EPSG:4326"))
        self.assertEqual(wms.layer_crs(xml, "missing"), ())

    def test_map_crs(self):
        offered = ("EPSG:3857", "EPSG:4326")
        self.assertEqual(atm.map_crs("EPSG:4326", offered), "EPSG:4326")        # Graph draws it in 4326
        self.assertEqual(atm.map_crs("EPSG:3857", offered), "EPSG:3857")        # as before: Graph's tile cache
        self.assertEqual(atm.map_crs("EPSG:3844", offered), "EPSG:3857")        # other projects: as before
        self.assertEqual(atm.map_crs("EPSG:4326", ("EPSG:3857",)), "EPSG:3857")  # not offered: as before


class MapLoginsTest(unittest.TestCase):
    """The one rule for which login reads Graph's map: Add to map, the check after publishing and
    the Layers tab's titles all use it."""

    class Client:
        def __init__(self, token=""):
            self.api_token, self.uses_api_token = token, bool(token)

    def test_order(self):
        self.assertEqual(wms.map_logins(self.Client("01J"), "cfg1"),
                         [wms.MapLogin(headers={"Authorization": "01J"}), wms.MapLogin(authcfg="cfg1")])
        self.assertEqual(wms.map_logins(self.Client("01J")), [wms.MapLogin(headers={"Authorization": "01J"})])
        self.assertEqual(wms.map_logins(self.Client(), "cfg1"), [wms.MapLogin(authcfg="cfg1")])
        self.assertEqual(wms.map_logins(self.Client()), [])
        self.assertEqual(wms.map_logins(None), [])

    def test_moves_on_only_when_refused(self):
        a, b = wms.MapLogin(authcfg="a"), wms.MapLogin(authcfg="b")
        answers = {"a": wms.WmsLookup(problem="token"), "b": wms.WmsLookup(layer_name="ws:x")}
        self.assertEqual(wms.first_accepted([a, b], lambda l: answers[l.authcfg]), (b, answers["b"]))
        for other in ("missing", "service", ""):                    # not a refusal: that's the answer
            answers["a"] = wms.WmsLookup(problem=other)
            self.assertEqual(wms.first_accepted([a, b], lambda l: answers[l.authcfg]), (a, answers["a"]))
        answers = {"a": wms.WmsLookup(problem="token"), "b": wms.WmsLookup(problem="token")}
        self.assertEqual(wms.first_accepted([a, b], lambda l: answers[l.authcfg]), (b, answers["b"]))
        self.assertEqual(wms.first_accepted([], lambda l: None), (None, None))


def authcfg_of(layer):
    """The QGIS password manager login a WMS layer was added with."""
    uri = QgsDataSourceUri()
    uri.setEncodedUri(layer.source())
    return uri.authConfigId()


class AddToMapTest(unittest.TestCase):
    def setUp(self):
        self.graph = FakeGraph()
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.server = session_module.session().client.server_url
        self.project_crs = QgsProject.instance().crs()

    def tearDown(self):
        QgsProject.instance().removeAllMapLayers()
        QgsProject.instance().setCrs(self.project_crs)
        self.graph.close()

    def _added_crs(self, project_crs):
        QgsProject.instance().removeAllMapLayers()
        QgsProject.instance().setCrs(QgsCoordinateReferenceSystem(project_crs))
        self.assertTrue(atm.add_to_map(None, "countries", project_crs))
        uri = QgsDataSourceUri()
        uri.setEncodedUri(QgsProject.instance().mapLayersByName(project_crs)[0].source())
        return uri.param("crs")

    def test_crs_follows_a_4326_project(self):
        self.graph.wms_layers = ["GRAPHVECTOR:countries"]
        settings.save_wms_token(self.server, "WMS-TOKEN")
        self.assertEqual(self._added_crs("EPSG:4326"), "EPSG:4326")
        self.assertEqual(self._added_crs("EPSG:3857"), "EPSG:3857")
        self.graph.wms_root_crs = ["EPSG:3857"]                       # the service doesn't offer 4326
        self.assertEqual(self._added_crs("EPSG:4326"), "EPSG:3857")

    def test_uses_name_from_capabilities(self):
        # Published into GRAPHVECTOR: the map service lists it as GRAPHVECTOR:timis-dem.
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        settings.save_wms_token(self.server, "WMS-TOKEN")
        self.assertTrue(atm.add_to_map(None, "timis-dem", "Timiș DEM"))
        layers = QgsProject.instance().mapLayersByName("Timiș DEM")
        self.assertEqual(len(layers), 1)
        uri = QgsDataSourceUri()
        uri.setEncodedUri(layers[0].source())
        self.assertEqual(uri.param("layers"), "GRAPHVECTOR:timis-dem")
        self.assertTrue(uri.param("url").endswith("/graph/layers/wms/"))

    def test_layer_published_after_an_earlier_add_to_map(self):
        # QGIS caches the capabilities; a layer added since then must still open.
        self.graph.wms_layers = ["GRAPHVECTOR:roads"]
        settings.save_wms_token(self.server, "WMS-TOKEN")
        self.assertTrue(atm.add_to_map(None, "roads"))
        self.graph.wms_layers = ["GRAPHVECTOR:roads", "GRAPHVECTOR:rivers"]
        with mock.patch.object(atm.QMessageBox, "warning") as warn:
            self.assertTrue(atm.add_to_map(None, "rivers"))
        warn.assert_not_called()

    def test_rejected_token_asks_again(self):
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        settings.save_wms_token(self.server, "OLD-TOKEN")
        with mock.patch.object(atm.QInputDialog, "getText", return_value=("WMS-TOKEN", True)) as ask:
            self.assertTrue(atm.add_to_map(None, "timis-dem"))
        self.assertIn("didn't accept", ask.call_args[0][2])

    def test_api_token_session_uses_its_token(self):
        """Signed in with an API token, the map uses that token, even with another WMS token saved
        (the layers belong to the token). The saved WMS token stays as it was."""
        self.graph.api_tokens = {t: {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}} for t in ("01JTOKEN", "01JOTHER")}
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        saved = settings.save_wms_token(self.server, "SOMEONE-ELSES-WMS-TOKEN")
        self.graph.wms_token = "01JTOKEN"                            # the map only accepts the session's token
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        with mock.patch.object(atm.QInputDialog, "getText") as ask:
            self.assertTrue(atm.add_to_map(None, "timis-dem"))
        ask.assert_not_called()
        first = QgsProject.instance().mapLayersByName("timis-dem")[0]
        self.assertTrue(authcfg_of(first))
        self.assertNotEqual(authcfg_of(first), saved)
        self.assertEqual(settings.wms_authcfg(self.server), saved)
        self.assertEqual(settings._load_config(saved).config("Authorization"), "SOMEONE-ELSES-WMS-TOKEN")

        self.graph.wms_token = "01JOTHER"                            # another token: its own login
        session_module.session().sign_in_with_token(self.graph.url, "01JOTHER", remember=False)
        self.assertTrue(atm.add_to_map(None, "timis-dem", "second"))
        second = QgsProject.instance().mapLayersByName("second")[0]
        self.assertNotEqual(authcfg_of(second), authcfg_of(first))
        first_cfg = settings._load_config(authcfg_of(first))
        self.assertEqual(first_cfg.config("Authorization"), "01JTOKEN")   # the earlier layer keeps its token
        self.assertEqual(session_module.session().wms_authcfg(create=False),
                         authcfg_of(second))

    def _config_ids(self):
        from qgis.core import QgsApplication
        return set(QgsApplication.authManager().configIds())

    def test_api_token_not_remembered_saves_nothing_until_add_to_map(self):
        """Not remembered: the map check and the titles read the map with the token itself, so
        nothing goes into the password manager; Add to map makes a login for this session only,
        and signing out removes it."""
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}}
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_token = "01JTOKEN"
        before = self._config_ids()
        s = session_module.session()
        s.sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        logins = s.map_logins()
        self.assertEqual([(m.authcfg, m.headers) for m in logins], [("", {"Authorization": "01JTOKEN"})])
        found = wms.find_layer(self.server, logins[0].authcfg, "timis-dem", "GRAPHVECTOR", headers=logins[0].headers)
        self.assertEqual(found.layer_name, "GRAPHVECTOR:timis-dem")
        titles = wms.read_titles(self.server, "GRAPHVECTOR", logins[0].authcfg, headers=logins[0].headers).titles
        self.assertEqual(titles, {"timis-dem": "GRAPHVECTOR:timis-dem"})
        self.assertEqual(s.wms_authcfg(create=False), "")
        self.assertEqual(self._config_ids(), before)                 # nothing saved yet

        self.assertTrue(atm.add_to_map(None, "timis-dem"))
        added = authcfg_of(QgsProject.instance().mapLayersByName("timis-dem")[0])
        self.assertEqual(self._config_ids(), before | {added})
        self.assertIn("this session only", settings._load_config(added).name())
        self.assertEqual(settings.token_wms_authcfg(self.server, "01JTOKEN", create=False), "")  # not kept

        s.sign_out()
        self.assertEqual(self._config_ids(), before)                 # removed at sign-out

    def _signed_in_with_a_layer(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}}
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_token = "01JTOKEN"
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        self.assertTrue(atm.add_to_map(None, "timis-dem"))
        return authcfg_of(QgsProject.instance().mapLayersByName("timis-dem")[0])

    def test_quitting_removes_session_only_logins(self):
        """Every session-only login this QGIS run made goes when it quits, on every server."""
        added = self._signed_in_with_a_layer()
        self.assertIn(added, self._config_ids())
        settings._on_quit()                                          # what aboutToQuit runs
        self.assertNotIn(added, self._config_ids())
        self.assertEqual(settings._temporary_entries(self.server), [])

    def test_the_quit_hook_is_connected_once_per_run(self):
        """Each plugin load and each Session ask for it; QGIS's quit runs it once."""
        class App:
            def __init__(self):
                self.props, self.aboutToQuit = {}, mock.MagicMock()

            def property(self, name):
                return self.props.get(name)

            def setProperty(self, name, value):
                self.props[name] = value
        fake = App()
        with mock.patch.object(settings, "QCoreApplication") as qca:
            qca.instance.return_value = fake
            for _ in range(3):
                settings.remove_temporary_wms_authcfgs_on_quit()
        fake.aboutToQuit.connect.assert_called_once_with(settings._on_quit)

    def test_reloading_the_plugin_keeps_session_only_logins(self):
        """An update in the Plugin Manager unloads and loads the plugin while QGIS runs on: the
        project's Graph layers keep their session-only login, which goes when QGIS quits."""
        import geopublisher
        before = self._config_ids()
        iface = mock.MagicMock()
        iface.mainWindow.return_value = None
        plugin = geopublisher.classFactory(iface)
        plugin.initGui()
        added = self._signed_in_with_a_layer()
        plugin.unload()
        self.assertIn(added, self._config_ids())                     # the layer still draws
        again = geopublisher.classFactory(iface)
        again.initGui()                                              # the updated plugin starts
        self.assertIn(added, self._config_ids())                     # same QGIS run: not left behind
        again.unload()
        settings._on_quit()
        self.assertEqual(self._config_ids(), before)

    def test_a_crashed_qgis_leaves_no_session_only_login(self):
        """A login left by a QGIS that's gone (it crashed) is removed at the next start or sign-in,
        also when the new run has the same process id (Flatpak gives every run the same one); this
        run's and those of a QGIS still running (a second window) are kept."""
        import subprocess
        import sys
        ended = subprocess.Popen([sys.executable, "-c", "pass"])
        ended.wait()                                                 # a process id that's gone
        made = {name: settings.temporary_token_wms_authcfg(self.server, name)
                for name in ("01JDEADQGIS", "01JLIVEQGIS", "01JDEVBUILD", "01JSAMEPID", "01JTHISRUN")}
        settings._set_temporary_entries(self.server, [
            (made["01JDEADQGIS"], ended.pid, "earlierrun"),
            (made["01JLIVEQGIS"], os.getppid(), "otherqgis"),        # the test runner's parent: alive
            (made["01JDEVBUILD"], None, None),
            (made["01JSAMEPID"], os.getpid(), "earlierrun"),         # Flatpak: same pid, earlier run
            (made["01JTHISRUN"], os.getpid(), settings.run_id()),
        ])
        session_module.SESSION = None
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}}
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        ids = self._config_ids()
        for gone in ("01JDEADQGIS", "01JDEVBUILD", "01JSAMEPID"):
            self.assertNotIn(made[gone], ids, gone)
        for kept in ("01JLIVEQGIS", "01JTHISRUN"):
            self.assertIn(made[kept], ids, kept)
        self.assertEqual(sorted(c for c, _, _ in settings._temporary_entries(self.server)),
                         sorted([made["01JLIVEQGIS"], made["01JTHISRUN"]]))
        settings.remove_temporary_wms_authcfgs(self.server, [made["01JLIVEQGIS"], made["01JTHISRUN"]])

    def test_forget_keeps_another_running_qgis_logins(self):
        """Sign out and forget in one QGIS doesn't break the layers of another QGIS still running."""
        other = settings.temporary_token_wms_authcfg(self.server, "01JOTHERWIN")
        settings._set_temporary_entries(self.server, [(other, os.getppid(), "otherqgis")])
        added = self._signed_in_with_a_layer()
        session_module.session().sign_out(forget=True)
        ids = self._config_ids()
        self.assertNotIn(added, ids)
        self.assertIn(other, ids)
        settings.remove_temporary_wms_authcfgs(self.server, [other])

    def test_a_login_removed_elsewhere_is_made_again(self):
        """A session-only login removed outside this session (by hand, or an older version's Forget
        in another QGIS) is made again for the next layer, which would otherwise not draw."""
        first = self._signed_in_with_a_layer()
        QgsApplication.authManager().removeAuthenticationConfig(first)
        second = session_module.session().wms_authcfg()             # what the next Add to map uses
        self.assertNotEqual(second, first)
        self.assertTrue(settings.config_exists(second))
        self.assertNotIn(first, [c for c, _, _ in settings._temporary_entries(self.server)])
        session_module.session().sign_out()

    def test_a_token_no_longer_remembered_loses_its_map_login(self):
        """Signing in again without Remember me, or with another token, removes the map login kept
        for the earlier remembered token; the remembered token keeps its own."""
        self.graph.api_tokens = {t: {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}
                                 for t in ("01JTOKEN", "01JOTHER")}
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_token = "01JTOKEN"
        s = session_module.session()
        s.sign_in_with_token(self.graph.url, "01JTOKEN", remember=True)
        self.assertTrue(atm.add_to_map(None, "timis-dem"))
        first = settings.token_wms_authcfg(self.server, "01JTOKEN", create=False)
        self.assertTrue(first)
        s.sign_in_with_token(self.graph.url, "01JTOKEN", remember=True)       # remembered again: kept
        self.assertEqual(settings.token_wms_authcfg(self.server, "01JTOKEN", create=False), first)

        s.sign_in_with_token(self.graph.url, "01JOTHER", remember=True)       # another token
        self.assertEqual(settings.token_wms_authcfg(self.server, "01JTOKEN", create=False), "")
        self.assertNotIn(first, self._config_ids())
        self.graph.wms_token = "01JOTHER"
        self.assertTrue(atm.add_to_map(None, "timis-dem"))
        other = settings.token_wms_authcfg(self.server, "01JOTHER", create=False)
        self.assertTrue(other)

        s.sign_in_with_token(self.graph.url, "01JOTHER", remember=False)      # no longer remembered
        self.assertEqual(settings.token_wms_authcfg(self.server, "01JOTHER", create=False), "")
        self.assertNotIn(other, self._config_ids())

    def test_forget_removes_every_token_login(self):
        """Forget removes the map logins made for API tokens, also ones left by earlier versions,
        and keeps the WMS token saved for password sign-ins."""
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING", "READ_GEOSERVER"}}}
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        self.graph.wms_token = "01JTOKEN"
        saved = settings.save_wms_token(self.server, "WMS-TOKEN")
        stale = settings.token_wms_authcfg(self.server, "01JOLDER")  # as 1.6 development builds left them
        s = session_module.session()
        s.sign_in_with_token(self.graph.url, "01JTOKEN", remember=True)
        self.assertTrue(atm.add_to_map(None, "timis-dem"))
        kept = settings.token_wms_authcfg(self.server, "01JTOKEN", create=False)
        self.assertTrue(kept)                                        # remembered: kept with the token
        self.assertEqual(authcfg_of(QgsProject.instance().mapLayersByName("timis-dem")[0]), kept)
        s.sign_out()
        self.assertTrue(settings._load_config(kept))                 # a plain sign-out keeps it
        s.sign_in_with_token(self.graph.url, "01JTOKEN", remember=True)
        s.sign_out(forget=True)
        ids = self._config_ids()
        self.assertNotIn(kept, ids)
        self.assertNotIn(stale, ids)
        self.assertIn(saved, ids)
        self.assertEqual(settings.token_wms_authcfg(self.server, "01JTOKEN", create=False), "")

    def test_api_token_without_map_rights_asks_for_a_wms_token(self):
        """The map refuses the API token (no READ_GEOSERVER): the plugin asks for a WMS token, saves
        it, and the layer is added with it."""
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        self.graph.wms_token = "WMS-TOKEN"                           # the map refuses the API token
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        with mock.patch.object(atm.QInputDialog, "getText", return_value=("WMS-TOKEN", True)) as ask:
            self.assertTrue(atm.add_to_map(None, "timis-dem"))
        self.assertIn("Ask your administrator for help", ask.call_args[0][2])
        self.assertNotIn("READ_GEOSERVER", ask.call_args[0][2])
        self.assertIn("READ_GEOSERVER", recent_problems()[-1])      # for the problem report
        added = authcfg_of(QgsProject.instance().mapLayersByName("timis-dem")[0])
        self.assertEqual(added, settings.wms_authcfg(self.server))   # saved for next time

    def test_api_token_without_map_rights_uses_the_saved_wms_token(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        self.graph.wms_token = "WMS-TOKEN"
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        saved = settings.save_wms_token(self.server, "WMS-TOKEN")    # e.g. saved with version 1.5
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        with mock.patch.object(atm.QInputDialog, "getText") as ask:
            self.assertTrue(atm.add_to_map(None, "timis-dem"))
        ask.assert_not_called()
        self.assertEqual(authcfg_of(QgsProject.instance().mapLayersByName("timis-dem")[0]), saved)

    def test_a_refused_api_token_gets_no_password_manager_login(self):
        """The map is asked with the API token itself first: a token it refuses isn't saved in the
        password manager on the way to the saved WMS token, remembered or not."""
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        self.graph.wms_token = "WMS-TOKEN"
        self.graph.wms_layers = ["GRAPHVECTOR:timis-dem"]
        settings.save_wms_token(self.server, "WMS-TOKEN")
        s = session_module.session()
        for remember in (False, True):
            s.sign_in_with_token(self.graph.url, "01JTOKEN", remember=remember)
            before = self._config_ids()
            self.assertTrue(atm.add_to_map(None, "timis-dem"))
            self.assertEqual(self._config_ids(), before)
            self.assertEqual(s.wms_authcfg(create=False), "")

    def test_api_token_and_wms_token_both_refused(self):
        self.graph.api_tokens = {"01JTOKEN": {"rights": {"WRITE_PUBLISHING"}}}
        self.graph.wms_token = "WMS-TOKEN"
        settings.save_wms_token(self.server, "OLD-TOKEN")
        session_module.session().sign_in_with_token(self.graph.url, "01JTOKEN", remember=False)
        with mock.patch.object(atm.QInputDialog, "getText", return_value=("", False)) as ask:
            self.assertFalse(atm.add_to_map(None, "timis-dem"))      # cancelled: nothing added
        self.assertIn("didn't accept the saved WMS token", ask.call_args[0][2])
        with mock.patch.object(atm.QInputDialog, "getText", return_value=("STILL-WRONG", True)), \
                mock.patch.object(atm.QMessageBox, "warning") as warn:
            self.assertFalse(atm.add_to_map(None, "timis-dem"))
        self.assertIn("rejected the WMS token", warn.call_args[0][2])

    def test_missing_layer_says_so(self):
        self.graph.wms_layers = ["GRAPHVECTOR:roads"]
        settings.save_wms_token(self.server, "WMS-TOKEN")
        with mock.patch.object(atm.QMessageBox, "warning") as warn:
            self.assertFalse(atm.add_to_map(None, "timis-dem"))
        self.assertIn("isn't on the web map yet (your WMS token sees 1 layers)", warn.call_args[0][2])
        self.assertIn("token's role has no access", recent_problems()[-1])

    def test_another_workspaces_layer_with_the_same_name_isnt_added(self):
        """All workspaces share Graph's one map service, and a layer published with GeoPublisher is
        served only as <publishing workspace>:<name>. Not listed yet (just published), another
        workspace's layer with the same name isn't added in its place."""
        self.graph.wms_layers = ["OTHER:timis-dem", "GRAPHVECTOR:roads"]
        settings.save_wms_token(self.server, "WMS-TOKEN")
        with mock.patch.object(atm.QMessageBox, "warning") as warn:
            self.assertFalse(atm.add_to_map(None, "timis-dem"))
        self.assertEqual(QgsProject.instance().mapLayersByName("timis-dem"), [])
        self.assertIn("“timis-dem” isn't on the web map yet", warn.call_args[0][2])


class MapLayersShowingTest(unittest.TestCase):
    """The QGIS layers that show a Graph layer: WMS layers on this Graph server's map service whose
    one layer is the published name, bare or prefixed with the publishing workspace (Graph's map
    serves a published layer as <workspace>:<name>). Another workspace's layer with the same name
    isn't one of them."""

    def setUp(self):
        self.graph = FakeGraph()
        self.other = FakeGraph()                                  # another Graph server
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.server = session_module.session().client.server_url
        self.graph.wms_layers = self.other.wms_layers = ["MYWS:timis-dem", "OTHER:timis-dem", "MYWS:roads"]
        self.authcfg = settings.save_wms_token(self.server, "WMS-TOKEN")
        self.other.wms_token = "WMS-TOKEN"

    def tearDown(self):
        QgsProject.instance().removeAllMapLayers()
        self.graph.close()
        self.other.close()

    def _add(self, title, source, provider="wms"):
        layer = (QgsRasterLayer if provider == "wms" else QgsVectorLayer)(source, title, provider)
        QgsProject.instance().addMapLayer(layer)
        return layer

    def _by_hand(self, title, url, *layers):
        return self._add(title, f"authcfg={self.authcfg}&crs=EPSG:3857&format=image/png&"
                         + "".join(f"layers={n}&styles=&" for n in layers) + f"url={url}")

    def test_finds_layers_on_this_servers_map_service(self):
        added = self._add("Timiș DEM", atm.wms_uri(self.server, "MYWS:timis-dem", self.authcfg))
        by_hand = self._by_hand("DEM by hand", wms.wms_url(self.server).rstrip("/") + "?SERVICE=WMS", "timis-dem")
        self._add("roads", atm.wms_uri(self.server, "MYWS:roads", self.authcfg))
        self._by_hand("both", wms.wms_url(self.server), "MYWS:timis-dem", "MYWS:roads")
        self._add("other server", atm.wms_uri(self.other.url, "MYWS:timis-dem", self.authcfg))
        self._add("other workspace", atm.wms_uri(self.server, "OTHER:timis-dem", self.authcfg))
        self._add("timis-dem", "Point?crs=EPSG:4326", "memory")   # a local layer with the same name
        found = atm.map_layers_showing(self.server, "MYWS", "timis-dem")
        self.assertEqual(sorted(layer.id() for layer in found), sorted([added.id(), by_hand.id()]))

    def test_none(self):
        self._add("roads", atm.wms_uri(self.server, "MYWS:roads", self.authcfg))
        self._add("other workspace", atm.wms_uri(self.server, "OTHER:timis-dem", self.authcfg))
        self.assertEqual(atm.map_layers_showing(self.server, "MYWS", "timis-dem"), [])


if __name__ == "__main__":
    unittest.main()
