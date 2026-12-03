"""Find a published layer in Graph's map service (/graph/layers/wms/), which accepts WMS tokens.

All workspaces share that one map service, and it lists GeoServer's layers as they are: a layer
published with GeoPublisher is in the publishing workspace, so it's served as
<workspace>:<name> (served_names). The service's GetCapabilities tells whether it's listed yet;
another workspace's layer with the same name is never taken for it.
"""

from dataclasses import dataclass, field

from qgis.core import QgsNetworkAccessManager
from qgis.PyQt.QtCore import QUrl

from . import xml_safe
from .http import qgis_transport

WMS_PATH = "/graph/layers/wms/"


@dataclass
class WmsLookup:
    layer_name: str = ""        # qualified name to request, e.g. "GRAPHVECTOR:timis-dem"
    problem: str = ""           # "token" | "missing" | "service" ("" when found)
    detail: str = ""
    layer_count: int = 0
    crs: tuple = ()             # the CRSs the service draws the layer in (its own and inherited)
    titles: dict = field(default_factory=dict)   # {short name: title} (read_titles)


@dataclass
class MapLogin:
    """One way to sign requests to Graph's map service: a password manager login (authcfg), which
    QGIS layers can keep to draw, or headers (an API token sent as is, nothing saved)."""
    authcfg: str = ""
    headers: dict = field(default_factory=dict)


def map_logins(client, saved_wms_authcfg=""):
    """The logins to try on Graph's map, in order. The one rule for Add to map, the check after
    publishing and the Layers tab's titles: signed in with an API token, the token itself (it sees
    the layers it published, with READ_GEOSERVER), then the WMS token saved for this server; signed
    in with a password, the saved WMS token (Graph's sign-in token can't read the map). [] when
    there is none."""
    logins = []
    if client is not None and client.uses_api_token:
        logins.append(MapLogin(headers={"Authorization": client.api_token}))
    if saved_wms_authcfg:
        logins.append(MapLogin(authcfg=saved_wms_authcfg))
    return logins


def first_accepted(logins, lookup):
    """(login, lookup(login)) for the first login the map doesn't refuse, trying them in order and
    moving on only when the map refuses one (problem "token": 401/403). Another problem (the layer
    isn't listed, the service is down) is the answer: another login wouldn't change it. The last
    login's answer when all are refused; (None, None) without logins."""
    login = result = None
    for login in logins:
        result = lookup(login)
        if result.problem != "token":
            break
    return login, result


def served_names(workspace, name):
    """The names Graph's map can serve the layer `name` published to `workspace` under, preferred
    first: <workspace>:<name>, or the bare name. The one rule for Add to map, the check after
    publishing, the Layers tab's titles and Unpublish's map layers: all workspaces share the map,
    so another workspace's layer with the same name is never this one."""
    return (f"{workspace}:{name}", name)


def wms_url(server):
    return server.rstrip("/") + WMS_PATH


def forget_capabilities(server):
    """Drop QGIS's cached copy of the map service's capabilities. QGIS's WMS provider reads them
    from its network cache, so a layer published after the last read isn't in them and the
    layer fails with "Cannot calculate extent"."""
    cache = QgsNetworkAccessManager.instance().cache()
    if cache is None:
        return
    for query in ("?SERVICE=WMS&REQUEST=GetCapabilities", "?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities"):
        cache.remove(QUrl(wms_url(server) + query))


def _tag(el):
    return el.tag.rsplit("}", 1)[-1]


def _layers(capabilities_xml):
    """[(name, title)] of every named layer in a capabilities document."""
    root = xml_safe.fromstring(capabilities_xml)
    out = []
    for el in root.iter():
        if _tag(el) != "Layer":
            continue
        fields = {_tag(child): (child.text or "").strip() for child in el}
        if fields.get("Name"):
            out.append((fields["Name"], fields.get("Title", "")))
    return out


def layer_crs(capabilities_xml, name):
    """The CRSs the service draws `name` in: its own <CRS> and those of the layers it sits in,
    which WMS 1.3.0 layers inherit (Graph lists EPSG:4326 and the rest once, on the top layer).
    () when the layer isn't there."""
    def find(el, inherited):
        if _tag(el) != "Layer":
            return None
        children = list(el)
        lists = inherited + ([(c.text or "").strip() for c in children if _tag(c) == "CRS"],)   # one per level
        if any(_tag(c) == "Name" and (c.text or "").strip() == name for c in children):
            return tuple(crs for level in lists for crs in level)
        for child in children:
            found = find(child, lists)
            if found is not None:
                return found
        return None

    for el in xml_safe.fromstring(capabilities_xml).iter():
        if _tag(el) == "Capability":
            for child in el:
                found = find(child, ())
                if found is not None:
                    return found
    return ()


def layer_names(capabilities_xml):
    return [name for name, _ in _layers(capabilities_xml)]


def read_titles(server, workspace, authcfg="", transport=qgis_transport, headers=None):
    """{short name: title} of `workspace`'s layers (served_names) from Graph's map service, as a
    WmsLookup: .titles, or .problem ("token" when the map refuses the login, "service" when it
    can't be read). Signed with a password manager login (authcfg) or with headers (an API token)."""
    url = wms_url(server) + "?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities"
    resp = transport("GET", url, dict(headers or {}), None, 60, authcfg=authcfg)
    if resp.status in (401, 403):
        return WmsLookup(problem="token", detail=resp.message())
    if resp.status != 200:
        return WmsLookup(problem="service", detail=resp.network_error or resp.message())
    try:
        layers = _layers(resp.body)
    except xml_safe.ParseError:
        return WmsLookup(problem="service", detail="The map service didn't answer with a WMS capabilities document.")
    titles = {}
    for listed, title in layers:
        short = listed.rsplit(":", 1)[-1]
        if title and listed in served_names(workspace, short):
            titles[short] = title
    return WmsLookup(layer_count=len(layers), titles=titles)


def match(names, name, workspace):
    """The listed name `name` published to `workspace` is served under (served_names); "" when it
    isn't listed, even if another workspace has a layer with that name."""
    return next((n for n in served_names(workspace, name) if n in names), "")


def find_layer(server, authcfg, name, workspace, transport=qgis_transport, headers=None):
    url = wms_url(server) + "?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities"
    resp = transport("GET", url, dict(headers or {}), None, 60, authcfg=authcfg)
    if resp.status in (401, 403):
        return WmsLookup(problem="token", detail=resp.message())
    if resp.status != 200:
        return WmsLookup(problem="service", detail=resp.network_error or resp.message())
    try:
        names = layer_names(resp.body)
    except xml_safe.ParseError:
        return WmsLookup(problem="service", detail="The map service didn't answer with a WMS capabilities document.")
    found = match(names, name, workspace)
    if not found:
        return WmsLookup(problem="missing", layer_count=len(names))
    return WmsLookup(layer_name=found, layer_count=len(names), crs=layer_crs(resp.body, found))
