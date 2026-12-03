"""Up to version 1.5 the plugin's folder (its id in QGIS) had another name, settings.OLD_NAME. The
first start under the new name copies the old settings, so remembered servers and saved logins
carry over, and a copy of the old plugin still installed is pointed out."""

import unittest
from unittest import mock

from qgis_env import app

app()

from qgis import utils as qgis_utils  # noqa: E402
from qgis.core import QgsApplication, QgsAuthMethodConfig, QgsSettings  # noqa: E402

import geopublisher  # noqa: E402
from geopublisher.core import settings  # noqa: E402

SERVER = "https://old.example.test"
OLD = settings.OLD_NAME + "/v1/"
NEW = "geopublisher/v1/"
SERVER_KEY = "server/https_old.example.test/"


def _clear():
    s = QgsSettings()
    s.remove(settings.OLD_NAME)
    s.remove("geopublisher")


def _start(available=(), iface=None):
    """Load and start the plugin as QGIS does, with these other plugins installed; its iface."""
    if iface is None:
        iface = mock.MagicMock()
    iface.mainWindow.return_value = None
    with mock.patch.object(qgis_utils, "available_plugins", list(available)):
        plugin = geopublisher.classFactory(iface)
        plugin.initGui()
        plugin.unload()
    return iface


def _saved_login(username, password):
    cfg = QgsAuthMethodConfig("Basic")
    cfg.setName("old login")
    cfg.setUri(SERVER)
    cfg.setConfigMap({"username": username, "password": password})
    result = QgsApplication.authManager().storeAuthenticationConfig(cfg, True)
    return result[-1].id() if isinstance(result, tuple) else cfg.id()


class SettingsMigrationTest(unittest.TestCase):
    def setUp(self):
        _clear()
        self.addCleanup(_clear)

    def _old(self, key, value):
        QgsSettings().setValue(OLD + key, value)

    def test_remembered_sign_in_is_usable_after_start(self):
        cfg_id = _saved_login("analyst1", "secret")
        self._old("last_server", SERVER)
        self._old("servers", [SERVER])
        self._old(SERVER_KEY + "username", "analyst1")
        self._old(SERVER_KEY + "method", settings.PASSWORD)
        self._old(SERVER_KEY + "authcfg", cfg_id)

        _start()

        self.assertEqual(settings.last_server(), SERVER)
        self.assertIn(SERVER, settings.servers())
        self.assertEqual(settings.username_for(SERVER), "analyst1")
        self.assertEqual(settings.method_for(SERVER), settings.PASSWORD)
        self.assertEqual(settings.load_password(SERVER), ("analyst1", "secret"))
        self.assertEqual(QgsSettings().value(OLD + SERVER_KEY + "authcfg"), cfg_id)   # old keys stay
        self.assertEqual(QgsSettings().value(OLD + "last_server"), SERVER)

    def test_values_saved_under_the_new_name_are_kept(self):
        self._old("last_server", SERVER)
        self._old(SERVER_KEY + "username", "old-user")
        QgsSettings().setValue(NEW + SERVER_KEY + "username", "new-user")

        _start()

        self.assertEqual(settings.username_for(SERVER), "new-user")
        self.assertEqual(settings.last_server(), SERVER)

    def test_copied_only_once(self):
        self._old("last_server", SERVER)
        _start()
        QgsSettings().remove(NEW + "last_server")             # e.g. the user's later changes
        self._old("sld_folder", "/data/styles")

        _start()

        self.assertFalse(QgsSettings().contains(NEW + "last_server"))
        self.assertEqual(settings.sld_folder(), "")

    def test_the_old_plugins_session_only_logins_are_left_to_it(self):
        """They belong to the old plugin's run, which may still be going: the new plugin doesn't
        take them over, so it never removes them as left behind."""
        cfg_id = _saved_login("map", "session-token")
        self._old(SERVER_KEY + "temporary_wms_authcfgs", [f"{cfg_id}@999999@oldrun"])

        _start()

        self.assertFalse(QgsSettings().contains(NEW + SERVER_KEY + "temporary_wms_authcfgs"))
        self.assertIsNotNone(settings._load_config(cfg_id))
        QgsApplication.authManager().removeAuthenticationConfig(cfg_id)

    def test_nothing_to_copy(self):
        _start()
        self.assertEqual(settings.last_server(), "")                     # no server is assumed
        self.assertEqual([k for k in QgsSettings().allKeys() if k.startswith(settings.OLD_NAME + "/")], [])


class OldPluginTest(unittest.TestCase):
    def setUp(self):
        _clear()
        self.addCleanup(_clear)

    def _messages(self, iface):
        return [c.args for c in iface.messageBar().pushMessage.call_args_list]

    def test_old_plugin_installed_is_pointed_out(self):
        messages = self._messages(_start(available=[settings.OLD_NAME]))
        self.assertEqual(len(messages), 1, messages)
        title, text = messages[0][0], messages[0][1]
        self.assertEqual(title, "GeoPublisher")
        self.assertIn("Uninstall", text)
        self.assertIn(f"folder {settings.OLD_NAME}", text)
        self.assertIn("Manage and Install Plugins", text)

    def test_the_plugin_loads_even_if_the_message_fails(self):
        iface = mock.MagicMock()
        iface.messageBar().pushMessage.side_effect = RuntimeError("no message bar")
        _start(available=[settings.OLD_NAME], iface=iface)
        iface.addToolBarIcon.assert_called_once()

    def test_no_message_without_the_old_plugin(self):
        self.assertEqual(self._messages(_start(available=["geopublisher", "processing"])), [])


if __name__ == "__main__":
    unittest.main()
