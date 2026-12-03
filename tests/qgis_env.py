"""Start one headless QGIS for all tests, with a throw-away profile, auth database and network
cache, removed when the run ends."""

import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# A QGIS Python started outside the QGIS app doesn't know where its PROJ/GDAL data is.
# On macOS bundles that is Contents/Resources/qgis/{proj,gdal} next to Contents/MacOS/python.
_RESOURCES = os.path.join(os.path.dirname(os.path.dirname(sys.executable)), "Resources", "qgis")
for _var, _sub in (("PROJ_DATA", "proj"), ("PROJ_LIB", "proj"), ("GDAL_DATA", "gdal")):
    if os.path.isdir(os.path.join(_RESOURCES, _sub)):
        os.environ.setdefault(_var, os.path.join(_RESOURCES, _sub))
PROFILE = tempfile.mkdtemp(prefix="geopublisher_tests_")
NETWORK_CACHE = os.path.join(PROFILE, "network-cache")
os.environ["QGIS_AUTH_DB_DIR_PATH"] = PROFILE
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = PROFILE


def remove_profile():
    shutil.rmtree(PROFILE, ignore_errors=True)


atexit.register(remove_profile)

from qgis.core import QgsApplication, QgsNetworkAccessManager, QgsSettings  # noqa: E402

_APP = None


def app():
    global _APP
    if _APP is None:
        _APP = QgsApplication([], True)
        _APP.initQgis()
        # QGIS's network disk cache defaults to the user's cache folder (~/Library/Caches/QGIS,
        # ~/.cache/QGIS), shared by every run. Point it at the profile: worker threads read the
        # setting when they make their network manager, the main thread's is set up again here.
        QgsSettings().setValue("cache/directory", NETWORK_CACHE)
        QgsNetworkAccessManager.instance().setupDefaultProxyAndCache()
        manager = QgsApplication.authManager()
        if hasattr(manager, "ensureInitialized"):
            manager.ensureInitialized()
        manager.setMasterPassword("tests-master-password", True)
    return _APP


def close_widget(widget):
    """Detach and delete a tab or dock made by a test, so it can't react to later tests' project
    layers or sessions (a leaked Publish tab follows the project and asks Graph about each layer)."""
    from qgis.PyQt.QtCore import QCoreApplication, QEvent
    from qgis.PyQt import sip
    if sip.isdeleted(widget):
        return
    detach = getattr(widget, "detach", None)
    if detach is not None:
        detach()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
