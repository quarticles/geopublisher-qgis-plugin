from qgis.core import Qgis, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtCore import Qt

try:  # Qt6 (QGIS 4) moved QAction to QtGui; Qt5 has it in QtWidgets.
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

MENU = "&GeoPublisher"


class GeoPublisherPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.dock = None
        self.action = None
        self.layer_action = None
        self.about_action = None

    def initGui(self):
        from .core import settings
        from .ui import brand

        try:
            settings.migrate_from_old_name()                     # settings saved by versions up to 1.5
            settings.remove_orphaned_temporary_wms_authcfgs()   # session-only logins left by a crash
            settings.remove_temporary_wms_authcfgs_on_quit()    # this run's, when QGIS quits
            self._point_out_old_plugin()
        except Exception as e:                                   # never stop QGIS from loading the plugin
            from .core.publish_log import ignored
            ignored("Tidying up saved settings at start", e)

        icon = brand.graph_icon()
        self.action = QAction(icon, "Publish with GeoPublisher…", self.iface.mainWindow())
        self.action.setToolTip("Publish this layer with GeoPublisher")
        self.action.triggered.connect(lambda: self.open(self.iface.activeLayer()))
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(MENU, self.action)
        self.about_action = QAction(f"About {brand.PRODUCT}…", self.iface.mainWindow())
        self.about_action.triggered.connect(self._about)
        self.iface.addPluginToMenu(MENU, self.about_action)

        self.layer_action = QAction(icon, "Publish with GeoPublisher…", self.iface.mainWindow())
        self.layer_action.triggered.connect(lambda: self.open(self.iface.activeLayer()))
        self.iface.layerTreeView().contextMenuAboutToShow.connect(self._add_layer_menu)

    def _point_out_old_plugin(self):
        """Versions up to 1.5 install in another folder, so QGIS keeps them as a separate plugin
        next to this one: ask the user, once per start, to uninstall that copy."""
        from qgis import utils
        from .core import settings

        old = settings.OLD_NAME
        if old not in utils.available_plugins:                   # every installed plugin
            return
        self.iface.messageBar().pushMessage(
            "GeoPublisher",
            f"An older copy of GeoPublisher is still installed (folder {old}). Uninstall it in "
            "Plugins → Manage and Install Plugins: select the GeoPublisher with the older version "
            "and click Uninstall Plugin. Your settings and saved logins are kept.",
            Qgis.MessageLevel.Warning, 0)

    def unload(self):
        # Session-only map logins stay until QGIS quits: an update reloads the plugin, and the
        # project's Graph layers keep using them.
        self.iface.layerTreeView().contextMenuAboutToShow.disconnect(self._add_layer_menu)
        self.iface.removeToolBarIcon(self.action)
        self.iface.removePluginMenu(MENU, self.action)
        self.iface.removePluginMenu(MENU, self.about_action)
        if self.dock is not None:
            self.dock.detach()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None

    def _add_layer_menu(self, menu):
        layer = self.iface.activeLayer()
        if isinstance(layer, QgsRasterLayer) or (isinstance(layer, QgsVectorLayer) and layer.isSpatial()):
            menu.addSeparator()
            menu.addAction(self.layer_action)

    def _about(self):
        from .ui.about_dialog import AboutDialog
        AboutDialog(self.iface.mainWindow()).exec()

    def open(self, layer=None):
        """Show the GeoPublisher dock (at the bottom, the first time) on its Publish tab."""
        from .ui.dock import GeoPublisherDock

        if self.dock is None:
            self.dock = GeoPublisherDock(self.iface, self.iface.mainWindow())
            self.iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.dock)
        self.dock.show()
        self.dock.raise_()
        self.dock.open_publish(layer)
