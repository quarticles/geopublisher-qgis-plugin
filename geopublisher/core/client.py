"""Graph API client: sign-in session plus the GeoPublisher endpoints the plugin uses.

Two ways to sign in:
- username and password: POST /login gives a JWT, sent as "Authorization: Bearer <jwt>";
- a Graph API token, sent bare ("Authorization: <token>"). GeoPublisher accepts one when the
  token has WRITE_PUBLISHING; its workspace is the geopublisher:workspace property of its roles,
  and the layers it publishes belong to the token. Layer access is for users only (403).

Only existing Graph endpoints are called (graph code is not modified):
  POST /graph/api/v1/login                        -> {"jwt": "..."}
  GET  /graph/api/v1/geopublisher/styles/workspace -> {"workspace", "styles"}
  GET  /graph/api/v1/geopublisher/layers           -> {"layers": [...]}
  GET  /graph/api/v1/geopublisher/layers/{name}     -> {"status", "enabled", "keywords"}  (no keywords for vectors)
  GET  /graph/api/v1/geopublisher/styles/layer/{name} -> {"layer", "default_style", "styles"}
  PATCH /graph/api/v1/geopublisher/{layers|vector}/{name}/style    -> 200  ({"style"}; raster|vector)
  PATCH /graph/api/v1/geopublisher/{layers|vector}/{name}/keywords -> 200  ({"keywords": [...]})
  POST /graph/api/v1/geopublisher/publish/style    -> 201
  POST /graph/api/v1/geopublisher/vector           -> 202 {"import_id", ...}
  GET  /graph/api/v1/geopublisher/vector/status    -> {"status", "last_error", ...}
  POST /graph/api/v1/geopublisher/raster           -> 201 {"kind", "name", "workspace"}
  GET  /graph/api/v1/geopublisher/raster/azure/files  -> {"files": [{"key", "size"}]}
  POST /graph/api/v1/geopublisher/raster/azure        -> 202 {"import_id", ...}  (file stays in Azure)
  POST /graph/api/v1/geopublisher/vector/azure        -> 202 {"import_id", ...}  (imported from Azure)
  GET  /graph/api/v1/geopublisher/raster/azure/status -> {"status", "last_error", ...}
  GET  /graph/api/v1/geopublisher/layer-access?layer_name=ws:name -> {"with_access", "without_access"}
  POST /graph/api/v1/geopublisher/layer-access    -> 200  ({"layer_name", "role_ids"}; replaces the set)
  DELETE /graph/api/v1/geopublisher/{vector|raster}/{name}
"""

import base64
import collections
import json
import os
import threading
import time
from urllib.parse import quote

from .http import current_log, encode_multipart, qgis_transport
from .publish_log import duration
from .rules import layer_status, short_name, waiting_reason


ASK_ADMIN = "Ask your administrator for help."
REFUSED_API_KEY = "This API token isn't valid. Check it, or ask your administrator for help."
REFUSED_LOGIN = "Wrong username or password. Check them, or ask your administrator for help."
WRONG_ADDRESS = ("No GeoPublisher server answered at this address. "
                 "Use the address you open the web app with.")
NOT_ALLOWED = "You aren't allowed to do this. " + ASK_ADMIN
SESSION_ENDED = "The server ended the session. Sign in again."

# The technical reasons behind recent errors (status, the server's answer, which right is
# missing): the user sees a short message, a problem report carries these for support.
_problems = collections.deque(maxlen=5)


def note_problem(detail):
    """Keep a technical reason for the next problem report (repeats of the last one are skipped)."""
    line = f"{time.strftime('%H:%M:%S')} {detail}"
    if detail and not (_problems and _problems[-1].split(" ", 1)[1] == detail):
        _problems.append(line)


def recent_problems():
    return list(_problems)


class GraphError(Exception):
    """An error with a message that can be shown to the user as is. `detail` is the technical
    reason (the call, its status, the server's answer), kept for problem reports."""

    def __init__(self, message, status=0, detail=""):
        super().__init__(message)
        self.status = status
        self.detail = detail
        note_problem(detail)


def normalize_server_url(url):
    """Accept what users paste from the browser: 'geopublisher.example.com/graph/' or
    'https://geopublisher.example.com/graph/ui/map?x=1' -> 'https://geopublisher.example.com'."""
    url = (url or "").strip().split("#", 1)[0].split("?", 1)[0].rstrip("/")
    if url and "://" not in url:
        url = "https://" + url
    if not url:
        return url
    scheme, _, rest = url.partition("://")
    host, _, path = rest.partition("/")
    path = ("/" + path + "/").split("/graph/", 1)[0].strip("/")    # Graph lives under /graph
    return f"{scheme}://{host}" + (f"/{path}" if path else "")


def epsg_code(text):
    """ "EPSG:4326", "epsg:4326" or "4326" → "4326"; "" for anything else."""
    code = (text or "").strip()
    if code.upper().startswith("EPSG:"):
        code = code[5:].strip()
    return code if code.isdigit() else ""


def jwt_claims(token):
    """The JWT's payload as a dict ({} when it cannot be read). Not verified: only Graph checks it."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        return claims if isinstance(claims, dict) else {}
    except (IndexError, ValueError, TypeError):
        return {}


def jwt_expiry(token):
    """Return the JWT 'exp' claim (epoch seconds) or 0 when it cannot be read."""
    try:
        return int(jwt_claims(token).get("exp", 0))
    except (ValueError, TypeError):
        return 0


def jwt_rights(token):
    """The right names in Graph's JWT ({"rights": {"rights": [{"name": …}]}}), or None when the
    token doesn't list them."""
    rights = (jwt_claims(token).get("rights") or {})
    names = rights.get("rights") if isinstance(rights, dict) else None
    if not isinstance(names, list):
        return None
    return {r.get("name") for r in names if isinstance(r, dict) and r.get("name")}


# Graph's web app shows the Access tab to publishing admins and to role-subset managers.
ACCESS_RIGHTS = {"WRITE_PUBLISHING", "MANAGE_ROLES_SUBSET_LAYER_ACCESS"}

API_ACCOUNT_LABEL = "API token"

# The calls that publish a layer: a 403 "insufficient rights" there means no right to publish.
PUBLISH_PATHS = {"/geopublisher/vector", "/geopublisher/raster", "/geopublisher/vector/azure",
                 "/geopublisher/raster/azure", "/geopublisher/publish/style"}


def clean_api_token(text):
    """What users paste: the token, possibly with "Bearer " or quotes around it. Graph treats any
    Authorization header containing "Bearer" as a JWT, so that prefix must go."""
    token = (text or "").strip().strip("\"'").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


class GraphClient:
    LOGIN_MARGIN_S = 120

    def __init__(self, server_url, username, password, transport=qgis_transport, api_token=None):
        self.server_url = normalize_server_url(server_url)
        self.api_token = clean_api_token(api_token)
        self.username = API_ACCOUNT_LABEL if self.api_token else username
        self._password = password
        self._transport = transport
        self._jwt = ""
        self._jwt_exp = 0
        self._lock = threading.Lock()
        self.workspace = ""
        self.rights = None               # right names from the session token; None = not listed

    @classmethod
    def with_api_token(cls, server_url, api_token, transport=qgis_transport):
        return cls(server_url, "", "", transport, api_token=api_token)

    @property
    def uses_api_token(self):
        return bool(self.api_token)

    @property
    def can_manage_access(self):
        """Whether to offer the Access tab. Graph refuses it to API tokens. When the session
        token doesn't list rights, offer it and let Graph say no."""
        if self.uses_api_token:
            return False
        return self.rights is None or bool(self.rights & ACCESS_RIGHTS)

    @property
    def api(self):
        return self.server_url + "/graph/api/v1"

    # ── session ─────────────────────────────────────────────────────────────

    def sign_in(self):
        """Log in and read the publishing workspace. Raises GraphError with a clear message."""
        if not self.uses_api_token:
            with self._lock:
                self._login()
        try:
            info = self.workspace_info()
        except GraphError as e:
            if e.status == 404:
                raise GraphError(WRONG_ADDRESS, e.status, e.detail) from None
            if e.status == 403:
                raise self._refused(e) from None
            raise
        self.workspace = info.get("workspace") or ""
        if not self.workspace:
            raise GraphError(f"{self._who} can't publish yet: it has no workspace. {ASK_ADMIN}", 0,
                             "GET /geopublisher/styles/workspace → 200 with no workspace "
                             "(the user's publishing workspace isn't set)")
        return info

    @property
    def _who(self):
        return "This API token" if self.uses_api_token else "This account"

    def _refused(self, error):
        """Signing in was refused (403): a short message, and the reason in the detail."""
        reason = error.detail.split(": ", 1)[-1].lower()      # the server's answer
        if "workspace" in reason:
            where = "on one of the token's roles" if self.uses_api_token else "for the user"
            return GraphError(f"{self._who} can't publish yet: it has no workspace. {ASK_ADMIN}", error.status,
                              f"{error.detail} (set geopublisher:workspace {where})")
        if "insufficient rights" in reason or "not allowed" in reason:
            return GraphError(f"{self._who} can't publish layers. {ASK_ADMIN}", error.status,
                              f"{error.detail} (GeoPublisher needs the WRITE_PUBLISHING right)")
        return error

    def _login(self):
        body = json.dumps({"username": self.username, "password": self._password}).encode("utf-8")
        resp = self._transport(
            "POST", self.api + "/login", {"Content-Type": "application/json"}, body, 30
        )
        detail = f"POST /login → {resp.status or 'no answer'}: {resp.message()}"
        if resp.status == 0:
            raise GraphError(f"Cannot reach {self.server_url}: {resp.network_error}", 0, detail)
        if resp.status in (400, 401, 403):
            raise GraphError(REFUSED_LOGIN, resp.status,
                             detail + " (or the account is disabled or expired)")
        if resp.status in (404, 405):
            raise GraphError(WRONG_ADDRESS, resp.status, detail)
        if resp.status != 200:
            raise GraphError(f"Sign-in failed: {resp.message()}", resp.status, detail)
        token = (resp.json() or {}).get("jwt")
        if not token:
            raise GraphError("Sign-in failed: the server didn't start a session.", resp.status,
                             "POST /login → 200 without a jwt")
        self._jwt = token
        self._jwt_exp = jwt_expiry(token) or int(time.time()) + 3600
        self.rights = jwt_rights(token)

    def _token(self):
        if self.uses_api_token:
            return self.api_token
        with self._lock:
            if not self._jwt or time.time() > self._jwt_exp - self.LOGIN_MARGIN_S:
                self._login()
            return self._jwt

    def _call(self, method, path, headers=None, body=None, timeout_s=60, expected=(200,)):
        """Authorized call; signs in again once when the session was rejected."""
        for attempt in (1, 2):
            token = self._token()
            all_headers = {"Authorization": token if self.uses_api_token else "Bearer " + token}
            all_headers.update(headers or {})
            started = time.monotonic()
            resp = self._transport(method, self.api + path, all_headers, body, timeout_s)
            self._log_call(method, path, body, resp, time.monotonic() - started, expected)
            if resp.status == 401 and attempt == 1 and not self.uses_api_token:
                with self._lock:
                    self._jwt = ""
                continue
            break
        if resp.status in expected:
            return resp
        detail = f"{method} {path.split('?', 1)[0]} → {resp.status or 'no answer'}: {resp.message()}"
        if resp.status == 401 and self.uses_api_token:
            detail += (" (the token may be wrong, disabled or deleted, or only allowed from other IP "
                       "addresses or websites; QGIS sends no website. Or the server doesn't accept "
                       "API tokens for GeoPublisher yet.)")
        raise GraphError(self._describe(method, path, resp), resp.status, detail)

    @staticmethod
    def _log_call(method, path, body, resp, seconds, expected):
        """One line in the publish log (when this thread has one): never the headers, which hold the
        token or session."""
        log = current_log()
        if log is None:
            return
        size = f", sent {_size(len(body))}" if body and len(body) > 1024 else ""
        answer = str(resp.status) if resp.status else f"no answer ({resp.network_error})"
        line = f"{method} {path.split('?', 1)[0]} → {answer} in {duration(seconds)}{size}"
        if resp.status not in expected:
            line += f": {resp.message()}"
        log.add(line, "info" if resp.status in expected else "warning")

    def _describe(self, method, path, resp):
        """The message for a failed call: short and plain; the technical detail goes with it."""
        if resp.status == 0:
            if self.uses_api_token:
                return f"Cannot reach {self.server_url}: {resp.network_error}"
            return f"Network error: {resp.network_error}"
        if resp.status == 401 and self.uses_api_token:
            return REFUSED_API_KEY
        if resp.status == 401:
            return SESSION_ENDED
        if resp.status == 403:
            publishing = method == "POST" and path.split("?", 1)[0].rstrip("/") in PUBLISH_PATHS
            if publishing and "insufficient rights" in resp.message().lower():
                return f"{self._who} can't publish layers. {ASK_ADMIN}"
            return NOT_ALLOWED
        if resp.status == 409:
            return f"A layer with this name already exists: {resp.message()}"
        if resp.status == 413:
            return "The file is too large for the server. Try a smaller file."
        return resp.message()

    # ── lookups ─────────────────────────────────────────────────────────────

    def workspace_info(self):
        data = self._call("GET", "/geopublisher/styles/workspace").json()
        if not isinstance(data, dict):
            raise GraphError(WRONG_ADDRESS, 0, "GET /geopublisher/styles/workspace → 200, but not "
                             f"the JSON GeoPublisher answers with, from {self.server_url}")
        return {"workspace": data.get("workspace") or "", "styles": sorted(data.get("styles") or [])}

    def layers(self):
        """The caller's published layers as dicts: name (short), workspace, type, ready, enabled,
        status (Ready/Pending/Failed/Unknown) and reason (why it failed, when Graph says)."""
        data = self._call("GET", "/geopublisher/layers").json() or {}
        out = []
        for item in data.get("layers") or []:
            status = item.get("status") or {}
            full_name = item.get("name") or status.get("name") or ""
            label, reason = layer_status(item.get("status"))
            out.append({
                "name": short_name(full_name),
                "workspace": full_name.split(":", 1)[0] if ":" in full_name else "",
                "type": item.get("layer_type") or status.get("kind") or "",
                "ready": bool(status.get("ready")),
                "enabled": item.get("enabled"),
                "status": label,
                "reason": reason,
            })
        return out

    def layer_styles(self, name):
        """{"default": style name, "styles": [style names]} configured on a published layer."""
        data = self._call("GET", "/geopublisher/styles/layer/" + quote(short_name(name))).json() or {}
        default = data.get("default_style") or ""
        styles = list(data.get("styles") or [])
        if default and default not in styles:
            styles.insert(0, default)
        return {"default": default, "styles": styles}

    def layer_detail(self, name):
        """One published layer: status (Ready/Pending/Failed/Unknown), reason, enabled, keywords
        (the Coverage's for a raster, the FeatureType's for a vector) and its map popup template.
        "stores_ftl" says whether this Graph stores templates at all: from Graph task 3211 on, the
        answer always has "ftl", "" for a layer without one."""
        data = self._call("GET", "/geopublisher/layers/" + quote(short_name(name))).json() or {}
        label, reason = layer_status(data.get("status"))
        return {"status": label, "reason": reason, "waiting": waiting_reason(data.get("status")),
                "enabled": data.get("enabled"),
                "keywords": list(data.get("keywords") or []),
                "ftl": data.get("ftl") or "", "stores_ftl": "ftl" in data}

    def layer_keywords(self, name):
        return self.layer_detail(name)["keywords"]

    def layer_access(self, full_name):
        """Roles the caller manages, split by access to the layer: {"with": [...], "without": [...]},
        each role {"id", "name"} sorted by name. Needs MANAGE_ROLES_SUBSET_LAYER_ACCESS (else 403)."""
        data = self._call("GET", "/geopublisher/layer-access?layer_name=" + quote(full_name)).json() or {}
        return self._access(data)

    @staticmethod
    def _access(data):
        """Like Graph's web app: the caller's own roles are left out and each role is listed once."""
        seen, out = set(), {"with": [], "without": []}
        for side, key in (("with", "with_access"), ("without", "without_access")):
            for role in data.get(key) or []:
                if role.get("isCallerRole") or role.get("id") in seen:
                    continue
                seen.add(role.get("id"))
                out[side].append({"id": role.get("id"), "name": role.get("name") or str(role.get("id"))})
            out[side].sort(key=lambda r: r["name"].lower())
        return out

    # ── changing a published layer ──────────────────────────────────────────

    def set_layer_access(self, full_name, role_ids):
        """Give exactly these roles access, among the roles the caller manages. Returns the new split."""
        body = json.dumps({"layer_name": full_name, "role_ids": list(role_ids)}).encode("utf-8")
        resp = self._call("POST", "/geopublisher/layer-access", {"Content-Type": "application/json"}, body)
        return self._access(resp.json() or {})

    @staticmethod
    def _layer_path(kind, name, what):
        base = "/geopublisher/vector/" if kind == "vector" else "/geopublisher/layers/"
        return base + quote(short_name(name)) + "/" + what

    def set_layer_style(self, kind, name, style):
        """Make `style` (an existing workspace style) the layer's default style."""
        self._call("PATCH", self._layer_path(kind, name, "style"), {"Content-Type": "application/json"},
                   json.dumps({"style": style}).encode("utf-8"))

    def set_layer_keywords(self, kind, name, keywords):
        """Replace the layer's keywords."""
        self._call("PATCH", self._layer_path(kind, name, "keywords"), {"Content-Type": "application/json"},
                   json.dumps({"keywords": list(keywords)}).encode("utf-8"))

    def set_layer_ftl(self, name, ftl):
        """Replace the layer's map popup template (Graph task 3211). Graph checks it (not blank, at
        most 64 KiB, valid FreeMarker, no selection:feature use case) and adds the GeoTIFF use case.
        Returns {"ftl", "keywords"} as Graph saved them. There is no way to remove a template."""
        resp = self._call("PATCH", "/geopublisher/layers/" + quote(short_name(name)) + "/ftl",
                          {"Content-Type": "application/json"}, json.dumps({"ftl": ftl}).encode("utf-8"))
        data = resp.json() or {}
        return {"ftl": data.get("ftl") or ftl, "keywords": list(data.get("keywords") or [])}

    # ── publishing ──────────────────────────────────────────────────────────

    def style(self, name):
        """A workspace style: {"name", "workspace", "format", "body"}."""
        data = self._call("GET", "/geopublisher/styles/" + quote(name, safe="")).json() or {}
        return {"name": data.get("name") or name, "workspace": data.get("workspace") or "",
                "format": data.get("format") or "", "body": data.get("body") or ""}

    def update_style(self, name, body, style_format=""):
        """Replace a style's body (Graph keeps its format unless told otherwise)."""
        request = {"body": body}
        if style_format:
            request["format"] = style_format
        self._call("PUT", "/geopublisher/styles/" + quote(name, safe=""), {"Content-Type": "application/json"},
                   json.dumps(request).encode("utf-8"))

    def create_style(self, name, sld):
        body = json.dumps({"name": name, "params": {"body": sld, "format": "sld"}}).encode("utf-8")
        self._call("POST", "/geopublisher/publish/style", {"Content-Type": "application/json"},
                   body, expected=(200, 201))

    # ── workspace icons (style assets, Graph task 3222) ─────────────────────

    def style_assets(self):
        """The workspace's icons: [{"filename", "contentType", "size", "ready", "managed", "usedBy"}].
        A Graph without icons answers 404 (GraphError with status 404)."""
        return list(self._call("GET", "/geopublisher/style-assets").json() or [])

    def stores_icons(self):
        """Whether this Graph stores SVG icons for styles."""
        try:
            self.style_assets()
        except GraphError as e:
            if e.status in (404, 405):
                return False
            raise
        return True

    def upload_style_assets(self, files):
        """Upload SVG icons [(name, bytes)], all or nothing. Returns Graph's
        [{"filename", "href", "contentType", "size", "ready"}], in the order sent (a file sent twice
        is listed once); "ready": False means GeoServer doesn't have it yet."""
        body, ctype = encode_multipart([], [("file", name, data, "image/svg+xml") for name, data in files])
        return list(self._call("POST", "/geopublisher/style-assets", {"Content-Type": ctype}, body,
                               timeout_s=120, expected=(200, 201)).json() or [])

    def style_exists(self, name):
        """True when any workspace has a style with this name: Graph's style names are unique
        across workspaces, though the Style Library only lists the caller's."""
        try:
            self.style(name)
        except GraphError as e:
            if e.status == 404:
                return False
            raise
        return True

    def create_unique_style(self, base_name, sld):
        """Upload an SLD under `base_name`, or `base_name-2`, -3… if taken. Returns the name used."""
        existing = set(self.workspace_info()["styles"])
        name, n = base_name, 2
        while name in existing or self.style_exists(name):
            name, n = f"{base_name}-{n}", n + 1
        self.create_style(name, sld)
        return name

    @staticmethod
    def _vector_options(input_layer, target_srid, source_srid, target_table):
        """The vector form's optional fields, as the web sends them: only when set. EPSG codes are
        bare numbers; Graph uses 3857 and <workspace>_<name> when they're left out."""
        options = {"input_layer": input_layer, "target_srid": epsg_code(target_srid) or "3857",
                   "source_srid": epsg_code(source_srid), "target_table": target_table.strip()}
        return [(k, v) for k, v in options.items() if v]

    def publish_vector(self, gpkg_path, name, title, style, keywords, input_layer="",
                       target_srid="", source_srid="", target_table=""):
        fields = [("name", name), ("title", title), ("default_style", style),
                  ("keywords", ",".join(keywords))]
        fields += self._vector_options(input_layer, target_srid, source_srid, target_table)
        body, ctype = self._file_body(fields, gpkg_path, "application/geopackage+sqlite3")
        resp = self._call("POST", "/geopublisher/vector", {"Content-Type": ctype}, body,
                          timeout_s=600, expected=(200, 201, 202))
        import_id = (resp.json() or {}).get("import_id")
        if not import_id:
            raise GraphError("The server accepted the upload but returned no import id.")
        return import_id

    def vector_status(self, import_id):
        data = self._call("GET", "/geopublisher/vector/status?import_id=" + quote(import_id)).json() or {}
        return {"status": str(data.get("status") or data.get("state") or ""),
                "error": data.get("last_error") or ""}

    def publish_raster(self, tif_path, name, title, style, keywords, ftl="", zoom_stop=0):
        """Graph only accepts EPSG:3857 GeoTIFFs here (its validator), so the SRS is always that.
        ftl: the map popup template; Graph adds the GeoTIFF use case with it.
        zoom_stop: the tile cache's deepest level (Graph seeds the world down to it); 0 = Graph's default."""
        fields = [("name", name), ("title", title), ("srs", "EPSG:3857"), ("default_style", style)]
        fields += [("keywords", k) for k in keywords]
        if ftl.strip():
            fields.append(("ftl", ftl))
        if zoom_stop:
            fields += [("zoom_start", "0"), ("zoom_stop", str(zoom_stop))]
        body, ctype = self._file_body(fields, tif_path, "image/tiff")
        self._call("POST", "/geopublisher/raster", {"Content-Type": ctype}, body,
                   timeout_s=900, expected=(200, 201))

    # ── rasters that stay in Graph's Azure storage (no upload) ──────────────

    def azure_files(self):
        """Blobs in Graph's own Azure container: [{"key", "size"}]. Empty when Azure isn't set up."""
        try:
            data = self._call("GET", "/geopublisher/raster/azure/files").json() or {}
        except GraphError as e:
            if e.status in (404, 500, 501, 503):
                return []
            raise
        return [{"key": f.get("key") or "", "size": f.get("size")} for f in data.get("files") or []]

    def publish_vector_from_azure(self, key, name, title, style, keywords, input_layer="",
                                  target_srid="", source_srid="", target_table=""):
        """Import a .gpkg/.zip/.geojson that is already in Graph's Azure container; returns the import id."""
        request = {"key": key, "name": name, "title": title, "default_style": style,
                   "keywords": ",".join(keywords)}
        request.update(self._vector_options(input_layer, target_srid, source_srid, target_table))
        resp = self._call("POST", "/geopublisher/vector/azure", {"Content-Type": "application/json"},
                          json.dumps(request).encode("utf-8"), expected=(200, 201, 202))
        import_id = (resp.json() or {}).get("import_id")
        if not import_id:
            raise GraphError("The server accepted the request but returned no import id.")
        return import_id

    def publish_raster_from_azure(self, key, name, title, style, keywords, srs="", ftl=""):
        """Graph converts the file to a COG in `srs` (EPSG:3857 when empty)."""
        request = {"key": key, "name": name, "title": title, "default_style": style,
                   "target_srid": epsg_code(srs) or "3857", "keywords": ",".join(keywords)}
        if ftl.strip():
            request["ftl"] = ftl
        body = json.dumps(request).encode("utf-8")
        resp = self._call("POST", "/geopublisher/raster/azure", {"Content-Type": "application/json"},
                          body, expected=(200, 201, 202))
        import_id = (resp.json() or {}).get("import_id")
        if not import_id:
            raise GraphError("The server accepted the request but returned no import id.")
        return import_id

    def raster_azure_status(self, import_id):
        data = self._call("GET", "/geopublisher/raster/azure/status?import_id=" + quote(import_id)).json() or {}
        return {"status": str(data.get("status") or ""), "error": data.get("last_error") or ""}

    def unpublish(self, kind, name):
        kind = "raster" if kind.lower().startswith(("raster", "coverage")) else "vector"
        self._call("DELETE", f"/geopublisher/{kind}/{quote(name)}", expected=(200, 202, 204))

    @staticmethod
    def _file_body(fields, path, content_type):
        with open(path, "rb") as f:
            data = f.read()
        return encode_multipart(fields, [("file", os.path.basename(path), data, content_type)])


def _size(count):
    return f"{count / 1048576:.1f} MB" if count >= 1048576 else f"{count / 1024:.0f} KB"
