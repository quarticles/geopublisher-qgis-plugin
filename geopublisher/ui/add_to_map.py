"""Add a published layer to the QGIS map through the server's WMS (/graph/layers/wms/).

The WMS accepts API tokens, not the sign-in session, so the user pastes a
WMS token once; it is stored as an "API Header" config in the QGIS password manager. When the
user signed in with an API token, that token is tried first: with READ_GEOSERVER it sees the
layers it published. The order and the fallback are wms.map_logins / wms.first_accepted, shared
with the check after publishing and the Layers tab's titles.
"""

from qgis.core import QgsDataSourceUri, QgsProject, QgsProviderRegistry, QgsRasterLayer
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtWidgets import QInputDialog, QLineEdit, QMessageBox

from ..core import settings, wms
from ..core.client import note_problem
from .session import busy, session

WEB_MERCATOR = "EPSG:3857"
WGS84 = "EPSG:4326"


def map_crs(project_crs, offered):
    """The CRS to ask Graph's map for: EPSG:3857, which Graph caches its tiles in, except in an
    EPSG:4326 project when the layer is offered in it. QGIS can't redraw 3857 images in a 4326
    map that reaches the poles (Web Mercator stops at ±85°), so the layer stayed blank there;
    Graph draws 4326 itself."""
    return WGS84 if project_crs == WGS84 and WGS84 in offered else WEB_MERCATOR


def wms_uri(server, layer_name, authcfg, crs=WEB_MERCATOR):
    uri = QgsDataSourceUri()
    for key, value in (
        ("url", wms.wms_url(server)), ("layers", layer_name), ("styles", ""),
        ("crs", crs), ("format", "image/png"), ("dpiMode", "7"),
        ("IgnoreGetMapUrl", "1"), ("IgnoreGetFeatureInfoUrl", "1"),
    ):
        uri.setParam(key, value)
    uri.setAuthConfigId(authcfg)
    return bytes(uri.encodedUri()).decode("utf-8")


def map_layers_showing(server, workspace, name):
    """The project's layers that show the Graph layer `name` published to `workspace`: WMS layers
    on this server's map service (as Add to map adds them, or added by hand) whose only layer is
    one of the names Graph's map serves it under (wms.served_names). Another workspace's layer
    with the same name isn't one of them, nor are the layer the user published from and WMS
    layers that also show other layers."""
    def endpoint(url):
        url = QUrl(url)
        return (url.scheme().lower(), url.host().lower(), url.port(443 if url.scheme().lower() == "https" else 80),
                url.path().rstrip("/"))

    ours = endpoint(wms.wms_url(server))
    names = set(wms.served_names(workspace, name))
    found = []
    for layer in QgsProject.instance().mapLayers().values():
        if layer.providerType() != "wms":
            continue
        parts = QgsProviderRegistry.instance().decodeUri("wms", layer.source())
        layers = parts.get("layers")
        layers = [layers] if isinstance(layers, str) else list(layers or [])
        if len(layers) == 1 and layers[0] in names and endpoint(parts.get("url") or "") == ours:
            found.append(layer)
    return found


def ask_for_token(parent, server, rejected=False, api_token=False):
    text = ("The map service needs a WMS token. Paste the token you use for "
            f"{wms.wms_url(server)} (it is saved in the QGIS password manager).")
    if rejected:
        text = "The map service didn't accept the saved WMS token.\n\n" + text
    if api_token:
        note_problem("The map service refused the API token signed in with: it needs the READ_GEOSERVER right")
        text = ("The web map didn't accept your API token. Ask your administrator for help, "
                "or use a WMS token.\n\n" + text)
    token, ok = QInputDialog.getText(parent, "WMS token", text, QLineEdit.EchoMode.Password)
    token = token.strip()
    if not ok or not token:
        return ""
    try:
        return settings.save_wms_token(server, token)
    except RuntimeError as e:
        QMessageBox.warning(parent, "GeoPublisher", str(e))
        return ""


def add_to_map(parent, name, title=""):
    client = session().client
    if client is None:
        return False
    server = client.server_url

    def lookup(login):
        return wms.find_layer(server, login.authcfg, name, client.workspace, headers=login.headers)

    try:
        logins = session().map_logins()
    except RuntimeError as e:                   # the QGIS password manager is locked or unavailable
        return _warn(parent, str(e))
    if not logins:                              # signed in with a password, no WMS token saved yet
        authcfg = ask_for_token(parent, server)
        if not authcfg:
            return False
        logins = [wms.MapLogin(authcfg=authcfg)]
    with busy():
        login, found = wms.first_accepted(logins, lookup)
    if found.problem == "token":                # every login refused: ask for a WMS token
        authcfg = ask_for_token(parent, server, rejected=any(tried.authcfg for tried in logins),
                                api_token=client.uses_api_token)
        if not authcfg:
            return False
        login = wms.MapLogin(authcfg=authcfg)
        with busy():
            found = lookup(login)

    if found.problem == "token":
        return _warn(parent, f"The map service rejected the WMS token: {found.detail}")
    if found.problem == "service":
        return _warn(parent, f"Couldn't read the map service at {wms.wms_url(server)}.\n\n{found.detail}")
    if found.problem == "missing":
        note_problem(f"Add to map: {name} isn't among the {found.layer_count} layers the WMS token sees; "
                     "if it was published a while ago, the token's role has no access to it")
        return _warn(
            parent,
            f"“{name}” isn't on the web map yet (your WMS token sees {found.layer_count} layers).\n\n"
            "If you just published it, wait a few minutes and try again: the map service refreshes "
            "its list periodically. If it still doesn't appear, ask your administrator for help.")

    authcfg = login.authcfg
    if not authcfg:     # the API token, which the map took: QGIS layers need a password manager login
        try:
            authcfg = session().wms_authcfg()
        except RuntimeError as e:
            return _warn(parent, str(e))

    wms.forget_capabilities(server)          # QGIS would open it from capabilities read before it was published
    crs = map_crs(QgsProject.instance().crs().authid(), found.crs)
    layer = QgsRasterLayer(wms_uri(server, found.layer_name, authcfg, crs), title or name, "wms")
    if not layer.isValid():
        return _warn(parent, f"QGIS couldn't open “{found.layer_name}” from the map service:\n\n"
                             f"{layer.error().summary()}")
    QgsProject.instance().addMapLayer(layer)
    return True


def _warn(parent, text):
    QMessageBox.warning(parent, "GeoPublisher", text)
    return False
