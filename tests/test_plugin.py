"""The plugin loads, adds one toolbar button and two menu entries, opens the dock and unloads."""

import unittest
from unittest import mock

from qgis_env import app

app()

import geopublisher  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402


class PluginTest(unittest.TestCase):
    def test_load_open_unload(self):
        session_module.SESSION = None
        iface = mock.MagicMock()
        iface.activeLayer.return_value = None
        iface.mainWindow.return_value = None
        plugin = geopublisher.classFactory(iface)
        plugin.initGui()
        self.assertEqual(iface.addToolBarIcon.call_count, 1)
        self.assertEqual(iface.addPluginToMenu.call_count, 2)  # Publish + About

        with mock.patch.object(session_module.Session, "try_remembered_sign_in", return_value=False):
            plugin.open()
        iface.addDockWidget.assert_called_once()
        self.assertTrue(plugin.dock.isVisible())
        self.assertIs(plugin.dock.body.currentWidget(), plugin.dock.body.widget(0))   # sign-in form

        plugin.unload()
        self.assertIsNone(plugin.dock)
        iface.removeDockWidget.assert_called_once()
        iface.removeToolBarIcon.assert_called_once()


if __name__ == "__main__":
    unittest.main()
