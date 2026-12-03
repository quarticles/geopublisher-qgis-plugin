"""A tiny stand-in for Graph's API, served over real HTTP on localhost.

It implements just enough of /graph/api/v1/login and /graph/api/v1/geopublisher/* to
exercise the plugin end to end, including multipart uploads and import polling.
"""

import base64
import hashlib
import json
import re
import threading
import time
import uuid
from urllib.parse import unquote
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def make_jwt(exp, rights=()):
    """A token shaped like Graph's: its rights are {"rights": {"rights": [{"name": …}]}}."""
    def b64(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    claims = {"exp": exp, "rights": {"username": "analyst1", "rights": [{"name": r} for r in rights]}}
    return f"{b64({'alg': 'HS256'})}.{b64(claims)}.sig"


def parse_multipart(body, content_type):
    boundary = re.search(r"boundary=(.+)", content_type).group(1).encode()
    fields, files = [], {}
    for part in body.split(b"--" + boundary):
        if b"Content-Disposition" not in part:
            continue
        head, _, data = part.partition(b"\r\n\r\n")
        data = data[:-2] if data.endswith(b"\r\n") else data
        name = re.search(rb'name="([^"]+)"', head).group(1).decode()
        filename = re.search(rb'filename="([^"]+)"', head)
        if filename:
            files[name] = (filename.group(1).decode(), data)
        else:
            fields.append((name, data.decode()))
    return fields, files


def parse_multipart_files(body, content_type):
    """Every file part, in order: [(field name, file name, bytes)] (parse_multipart keeps one per field)."""
    boundary = re.search(r"boundary=(.+)", content_type).group(1).encode()
    out = []
    for part in body.split(b"--" + boundary):
        head, _, data = part.partition(b"\r\n\r\n")
        filename = re.search(rb'filename="([^"]+)"', head)
        if filename:
            data = data[:-2] if data.endswith(b"\r\n") else data
            out.append((re.search(rb'name="([^"]+)"', head).group(1).decode(), filename.group(1).decode(), data))
    return out


def asset_name(upload_name, content):
    """Graph's styleasset.StoredName: <base>-<sha256[:8]>.svg."""
    base = re.sub(r"[^a-z0-9_-]+", "_", upload_name.strip().lower().rsplit(".", 1)[0]).strip("_-")[:40].rstrip("_-")
    return (base or "icon") + "-" + hashlib.sha256(content).hexdigest()[:8] + ".svg"


def relative_hrefs(sld):
    """Graph's styleasset.RelativeHrefs: href values without a URI scheme, "./" removed. Like Graph,
    a ?query stays part of the name."""
    out = set()
    for value in re.findall(r"""href\s*=\s*["']([^"']*)["']""", sld):
        value = value.strip().removeprefix("./")
        if value and not value.startswith("#") and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value):
            out.add(value.replace("&amp;", "&"))
    return sorted(out)


class FakeGraph:
    def __init__(self):
        self.users = {"analyst1": "secret"}
        self.workspace = "GRAPHVECTOR"
        self.styles = {"polygon-blue"}
        self.other_styles = set()      # styles in other workspaces: not listed, but their names are taken
        self.style_bodies = {}         # style name -> SLD, for the ones created or saved here
        self.layers = {}
        self.imports = {}
        self.requests = []
        self.jwt_lifetime = 3600
        self.reject_next_token = False
        self.import_steps = ["Importing", "Imported", "Published"]
        self.status_errors = 0         # vector import status requests that fail (500) before answering
        # Import ids differ between fakes: a task left running by an earlier test may poll a later
        # fake that got the same port, and mustn't take its status errors.
        self.run_id = uuid.uuid4().hex[:6]
        self.azure_files = []          # [{"key", "size"}] in "Graph's Azure container"
        self.wms_token = "WMS-TOKEN"
        self.wms_layers = []           # qualified names the WMS token can see
        self.wms_titles = {}           # qualified name -> title
        self.wms_root_crs = ["EPSG:3857", "EPSG:4326"]   # on the top layer, inherited (as Graph does)
        self.layer_status = {}         # name -> Graph status object (default: ready), or None
        self.layer_enabled = {}        # name -> enabled flag (default: not sent)
        self.layer_style = {}          # name -> default style
        self.layer_keywords = {}       # name -> keywords (Coverage or FeatureType keywords)
        self.stores_ftl = True         # Graph task 3211: layers carry a map popup template ("ftl")
        self.stores_icons = True       # Graph task 3222: /style-assets and the href check on style saves
        self.style_assets = {}         # stored file name -> {"content", "ready", "managed"}
        self.assets_ready_after = 0    # GET /style-assets calls before a new icon is Ready
        self.asset_uploads = []        # [[upload names]] per POST /style-assets
        self.layer_ftl = {}            # name -> template
        self.broken_layers = set()     # names whose details and styles Graph fails to read (500)
        self.status_steps = {}         # name -> [status objects] returned one per GET /layers/{name}
        self.roles = []                # [{"id", "name"}] the caller manages (+ "isCallerRole" for its own)
        self.layer_access = {}         # "ws:name" -> set of role ids with access
        self.can_manage_access = True  # MANAGE_ROLES_SUBSET_LAYER_ACCESS
        # API tokens (Graph task-3253): token -> {"rights": {...}, "workspace": "..."}. Sent bare in
        # Authorization; GeoPublisher needs WRITE_PUBLISHING, the workspace comes from the token's roles.
        self.api_tokens = {}
        self.azure_requests = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _missing_icons(self, before, body):
        """Graph task 3222's check on a style save: a relative href it adds must be a Ready icon."""
        if not self.stores_icons:
            return ""
        old = set(relative_hrefs(before))
        added = [h for h in relative_hrefs(body) if h not in old]
        missing = [h for h in added if not self.style_assets.get(h, {}).get("ready")]
        return ("The style uses icon(s) not uploaded to this workspace: " + ", ".join(missing)) if missing else ""

    def _keep_ftl(self, name, ftl, keywords):
        """As Graph task 3211: a blank template is none; over 64 KiB is refused; a template adds the
        GeoTIFF use case. An older Graph ignores the field. False when refused."""
        if not self.stores_ftl or not ftl.strip():
            return True
        if len(ftl.encode("utf-8")) > 65536:
            return False
        self.layer_ftl[name] = ftl
        keywords = [k for k in keywords if k]
        self.layer_keywords[name] = keywords + ([] if "GeoTIFF" in keywords else ["GeoTIFF"])
        return True

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def access_status(self, layer_name):
        granted = self.layer_access.get(layer_name, set())
        return {"layer": layer_name,
                "with_access": [r for r in self.roles if r["id"] in granted],
                "without_access": [r for r in self.roles if r["id"] not in granted]}

    def _handler(self):
        graph = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, payload=None):
                body = json.dumps(payload if payload is not None else {}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self):
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _wms(self):
                if self.headers.get("Authorization") != graph.wms_token:
                    return self._send(401, {"message": "API key is missing or invalid."})
                layers = "".join(
                    f"<Layer queryable='1'><Name>{n}</Name><Title>{graph.wms_titles.get(n, n)}</Title><CRS>EPSG:3857</CRS>"
                    "<EX_GeographicBoundingBox><westBoundLongitude>20</westBoundLongitude>"
                    "<eastBoundLongitude>23</eastBoundLongitude><southBoundLatitude>45</southBoundLatitude>"
                    "<northBoundLatitude>46.5</northBoundLatitude></EX_GeographicBoundingBox>"
                    "<BoundingBox CRS='EPSG:3857' minx='2226389' miny='5621521' maxx='2560348' maxy='5864714'/>"
                    "</Layer>" for n in graph.wms_layers)
                body = (
                    "<?xml version='1.0' encoding='UTF-8'?>"
                    "<WMS_Capabilities version='1.3.0' xmlns='http://www.opengis.net/wms' "
                    "xmlns:xlink='http://www.w3.org/1999/xlink'><Service><Name>WMS</Name><Title>Graph</Title>"
                    "</Service><Capability><Request><GetCapabilities><Format>text/xml</Format></GetCapabilities>"
                    "<GetMap><Format>image/png</Format><DCPType><HTTP><Get><OnlineResource "
                    f"xlink:href='{graph.url}/graph/layers/wms/?'/></Get></HTTP></DCPType></GetMap>"
                    "</Request><Exception><Format>XML</Format></Exception>"
                    f"<Layer><Title>Graph</Title>{''.join(f'<CRS>{c}</CRS>' for c in graph.wms_root_crs)}"
                    f"{layers}</Layer></Capability></WMS_Capabilities>"
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/xml")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self):
                auth = self.headers.get("Authorization", "")
                if graph.reject_next_token:
                    graph.reject_next_token = False
                    return False
                return (auth.startswith("Bearer ") and auth.count(".") == 2) or auth in graph.api_tokens

            def _denied(self):
                """Answer as Graph does when the caller can't use GeoPublisher; True when it answered."""
                if not self.path.startswith("/graph/"):          # another address on the same host
                    self._send(404, {"message": "not found"})
                    return True
                if not self._authorized():
                    self._send(401, {"message": "Invalid claims"})
                    return True
                token = graph.api_tokens.get(self.headers.get("Authorization", ""))
                if token is None:
                    return False
                if "WRITE_PUBLISHING" not in token.get("rights", ()):
                    self._send(403, {"message": "Insufficient rights for this operation"})
                    return True
                if "layer-access" in self.path:
                    self._send(403, {"message": "layer access management is not available to API tokens"})
                    return True
                if not token.get("workspace", graph.workspace):
                    self._send(403, {"message": "geopublisher:workspace is not set on this user's claims"})
                    return True
                return False

            def do_GET(self):
                graph.requests.append(("GET", self.path))
                if self.path.startswith("/graph/layers/wms"):
                    return self._wms()
                if self._denied():
                    return
                if self.path == "/graph/api/v1/geopublisher/style-assets":
                    if graph.stores_icons not in (True, False):          # a status: Graph fails to answer
                        return self._send(graph.stores_icons, {"message": "error"})
                    if not graph.stores_icons:
                        return self._send(404, {"message": "not found"})
                    for asset in graph.style_assets.values():
                        asset["polls"] = asset.get("polls", 0) + 1
                        asset["ready"] = asset["ready"] or asset["polls"] >= graph.assets_ready_after
                    return self._send(200, [{"filename": n, "contentType": "image/svg+xml", "size": len(a["content"]),
                                             "ready": a["ready"], "managed": a["managed"], "usedBy": []}
                                            for n, a in sorted(graph.style_assets.items())])
                if self.path == "/graph/api/v1/geopublisher/styles/workspace":
                    return self._send(200, {"workspace": graph.workspace, "styles": sorted(graph.styles)})
                if self.path == "/graph/api/v1/geopublisher/layers":
                    layers = []
                    for n, t in graph.layers.items():
                        item = {"name": f"{graph.workspace}:{n}", "layer_type": t,
                                "status": graph.layer_status.get(n, {"kind": t, "name": n, "ready": True})}
                        if n in graph.layer_enabled:
                            item["enabled"] = graph.layer_enabled[n]
                        layers.append(item)
                    return self._send(200, {"layers": layers})
                m = re.match(r"/graph/api/v1/geopublisher/(?:layers|styles/layer)/([^/?]+)$", self.path)
                if m and m.group(1) in graph.broken_layers:
                    return self._send(500, {"message": "internal error"})
                m = re.match(r"/graph/api/v1/geopublisher/layers/([^/?]+)$", self.path)
                if m and m.group(1) in graph.layers:
                    n = m.group(1)
                    steps = graph.status_steps.get(n)
                    status = (steps.pop(0) if len(steps) > 1 else steps[0]) if steps else \
                        graph.layer_status.get(n, {"kind": graph.layers[n], "name": n, "ready": True})
                    resp = {"status": status, "layer_type": graph.layers[n],
                            "keywords": graph.layer_keywords.get(n, [])}
                    if graph.stores_ftl:
                        resp["ftl"] = graph.layer_ftl.get(n, "")
                    return self._send(200, resp)
                m = re.match(r"/graph/api/v1/geopublisher/layer-access\?layer_name=(.+)", self.path)
                if m:
                    if not graph.can_manage_access:
                        return self._send(403, {"message": "insufficient rights"})
                    return self._send(200, graph.access_status(unquote(m.group(1))))
                m = re.match(r"/graph/api/v1/geopublisher/styles/layer/(.+)", self.path)
                if m:
                    style = graph.layer_style.get(m.group(1), "")
                    return self._send(200, {"layer": m.group(1), "default_style": style,
                                            "styles": [style] if style else []})
                m = re.match(r"/graph/api/v1/geopublisher/styles/([^/?]+)$", self.path)
                if m:
                    name = unquote(m.group(1))
                    if name in graph.other_styles:
                        return self._send(200, {"name": name, "workspace": "OTHER", "format": "sld", "body": ""})
                    if name not in graph.styles:
                        return self._send(404, {"message": f"style {name} not found"})
                    body = graph.style_bodies.get(name, f"<StyledLayerDescriptor><Name>{name}</Name>"
                                                        "</StyledLayerDescriptor>")
                    return self._send(200, {"name": name, "workspace": graph.workspace, "format": "sld",
                                            "body": body})
                if self.path == "/graph/api/v1/geopublisher/raster/azure/files":
                    return self._send(200, {"files": graph.azure_files})
                m = re.match(r"/graph/api/v1/geopublisher/raster/azure/status\?import_id=(.+)", self.path)
                if m:
                    item = graph.imports[m.group(1)]
                    status = item["steps"].pop(0) if len(item["steps"]) > 1 else item["steps"][0]
                    if status == "Published":
                        graph.layers[item["name"]] = "raster"
                    return self._send(200, {"import_id": m.group(1), "status": status, "name": item["name"]})
                m = re.match(r"/graph/api/v1/geopublisher/vector/status\?import_id=(.+)", self.path)
                if m and graph.status_errors and m.group(1) in graph.imports:
                    graph.status_errors -= 1
                    return self._send(500, {"message": "temporarily unavailable"})
                if m:
                    item = graph.imports[m.group(1)]
                    status = item["steps"].pop(0) if len(item["steps"]) > 1 else item["steps"][0]
                    if status == "Published":
                        graph.layers[item["name"]] = "vector"
                    resp = {"import_id": m.group(1), "status": status, "name": item["name"]}
                    if status == "Failed":
                        resp["last_error"] = "ogr2ogr exited with code 1"
                    return self._send(200, resp)
                return self._send(404, {"message": "not found"})

            def do_POST(self):
                body = self._body()
                graph.requests.append(("POST", self.path))
                if self.path == "/graph/api/v1/login":
                    creds = json.loads(body)
                    if graph.users.get(creds.get("username")) != creds.get("password"):
                        return self._send(401, {"message": "Invalid credentials"})
                    rights = ["READ_PUBLISHING"] + (["MANAGE_ROLES_SUBSET_LAYER_ACCESS"]
                                                    if graph.can_manage_access else [])
                    return self._send(200, {"jwt": make_jwt(int(time.time()) + graph.jwt_lifetime, rights)})
                if self._denied():
                    return
                if self.path == "/graph/api/v1/geopublisher/style-assets":
                    if not graph.stores_icons:
                        return self._send(404, {"message": "not found"})
                    files = parse_multipart_files(body, self.headers["Content-Type"])
                    graph.asset_uploads.append([name for _, name, _ in files])
                    bad = [f"{name}: DOCTYPE and entity declarations are not allowed" for _, name, data in files
                           if b"<!DOCTYPE" in data] + [f"{name}: root element is not <svg>" for _, name, data in files
                                                       if b"<svg" not in data]
                    if not files or bad:
                        return self._send(400, {"message": "invalid request: " + ("; ".join(bad) or "at least one file is required")})
                    out, seen = [], set()
                    for _, name, data in files:
                        stored = asset_name(name, data)
                        if stored in seen:
                            continue
                        seen.add(stored)
                        asset = graph.style_assets.setdefault(
                            stored, {"content": data, "ready": graph.assets_ready_after == 0, "managed": "graph"})
                        out.append({"filename": stored, "href": stored, "contentType": "image/svg+xml",
                                    "size": len(data), "ready": asset["ready"]})
                    return self._send(201, out)
                if self.path == "/graph/api/v1/geopublisher/publish/style":
                    req = json.loads(body)
                    missing = graph._missing_icons("", req["params"]["body"])
                    if missing:
                        return self._send(400, {"message": missing})
                    if req["name"] in graph.styles | graph.other_styles:
                        return self._send(500, {"message": "style already exists"})
                    graph.styles.add(req["name"])
                    graph.style_bodies[req["name"]] = req["params"]["body"]
                    graph.last_style = req
                    return self._send(201, {"kind": "style", "name": req["name"]})
                if self.path == "/graph/api/v1/geopublisher/layer-access":
                    if not graph.can_manage_access:
                        return self._send(403, {"message": "insufficient rights"})
                    req = json.loads(body)
                    graph.last_access_request = req
                    graph.layer_access[req["layer_name"]] = set(req["role_ids"])
                    return self._send(200, graph.access_status(req["layer_name"]))
                if self.path == "/graph/api/v1/geopublisher/vector/azure":
                    req = json.loads(body)
                    graph.azure_requests.append(dict(req, path=self.path))
                    if req["key"] not in {f["key"] for f in graph.azure_files}:
                        return self._send(404, {"message": f"file {req['key']!r} not found in azure"})
                    if req["name"] in graph.layers:
                        return self._send(409, {"message": "layer already exists"})
                    import_id = f"imp-{graph.run_id}-{len(graph.imports) + 1}"
                    graph.imports[import_id] = {"name": req["name"], "steps": list(graph.import_steps)}
                    return self._send(202, {"status": "importing", "import_id": import_id,
                                            "name": req["name"], "workspace": graph.workspace})
                if self.path == "/graph/api/v1/geopublisher/raster/azure":
                    req = json.loads(body)
                    graph.azure_requests.append(req)
                    if req["key"] not in {f["key"] for f in graph.azure_files}:
                        return self._send(404, {"message": f"file {req['key']!r} not found in azure"})
                    if not graph._keep_ftl(req["name"], req.get("ftl", ""), req.get("keywords", "").split(",")):
                        return self._send(400, {"message": "invalid request: ftl exceeds 65536 bytes"})
                    import_id = f"az-{len(graph.imports) + 1}"
                    graph.imports[import_id] = {"name": req["name"],
                                                "steps": ["Converting", "Converted", "Published"]}
                    return self._send(202, {"status": "converting", "import_id": import_id, "name": req["name"]})
                if self.path in ("/graph/api/v1/geopublisher/vector", "/graph/api/v1/geopublisher/raster"):
                    fields, files = parse_multipart(body, self.headers["Content-Type"])
                    values = dict(fields)
                    graph.last_upload = {"path": self.path, "fields": fields, "files": files}
                    if values["name"] in graph.layers:
                        return self._send(409, {"message": "layer already exists"})
                    if self.path.endswith("/raster"):
                        keywords = [v for k, v in fields if k == "keywords"]
                        if not graph._keep_ftl(values["name"], values.get("ftl", ""), keywords):
                            return self._send(400, {"message": "invalid request: ftl exceeds 65536 bytes"})
                        graph.layers[values["name"]] = "raster"
                        graph.layer_style[values["name"]] = values.get("default_style", "")
                        return self._send(201, {"kind": "layer", "name": values["name"],
                                                "workspace": graph.workspace})
                    import_id = f"imp-{graph.run_id}-{len(graph.imports) + 1}"
                    graph.imports[import_id] = {"name": values["name"], "steps": list(graph.import_steps)}
                    return self._send(202, {"status": "importing", "import_id": import_id,
                                            "name": values["name"], "workspace": graph.workspace})
                return self._send(404, {"message": "not found"})

            def do_PUT(self):
                body = self._body()
                graph.requests.append(("PUT", self.path))
                if self._denied():
                    return
                m = re.match(r"/graph/api/v1/geopublisher/styles/([^/?]+)$", self.path)
                if m:
                    name, req = unquote(m.group(1)), json.loads(body)
                    if name not in graph.styles:
                        return self._send(404, {"message": f"style {name} not found"})
                    if not req.get("body", "").strip().startswith("<"):
                        return self._send(400, {"message": "invalid SLD body"})
                    missing = graph._missing_icons(graph.style_bodies.get(name, ""), req["body"])
                    if missing:
                        return self._send(400, {"message": missing})
                    graph.style_bodies[name] = req["body"]
                    return self._send(200, {"kind": "style", "name": name, "format": "sld", "updated": True})
                return self._send(404, {"message": "not found"})

            def do_PATCH(self):
                body = self._body()
                graph.requests.append(("PATCH", self.path))
                if self._denied():
                    return
                m = re.match(r"/graph/api/v1/geopublisher/(layers|vector)/([^/]+)/keywords", self.path)
                if m:
                    kind = "vector" if m.group(1) == "vector" else "raster"
                    if graph.layers.get(m.group(2)) != kind:
                        return self._send(404, {"message": f"{kind} layer {m.group(2)!r} not found"})
                    graph.layer_keywords[m.group(2)] = json.loads(body)["keywords"]
                    return self._send(200, {"name": m.group(2), "keywords": graph.layer_keywords[m.group(2)]})
                m = re.match(r"/graph/api/v1/geopublisher/layers/([^/]+)/ftl$", self.path)
                if m:                                             # Graph task 3211, as UpdateLayerFTL
                    name, ftl = m.group(1), json.loads(body).get("ftl") or ""
                    if not graph.stores_ftl or name not in graph.layers:
                        return self._send(404, {"message": "not found"})
                    if not ftl.strip():
                        return self._send(400, {"message": "invalid request: ftl is required"})
                    if len(ftl.encode("utf-8")) > 65536:
                        return self._send(400, {"message": "invalid request: ftl exceeds 65536 bytes"})
                    if "<#if" in ftl and "</#if>" not in ftl:
                        return self._send(400, {"message": "invalid request: invalid ftl at line 1: unclosed #if"})
                    if "selection:feature" in graph.layer_keywords.get(name, []):
                        return self._send(400, {"message": "invalid request: a layer with the selection:feature "
                                                           "keyword cannot have an ftl"})
                    graph._keep_ftl(name, ftl, graph.layer_keywords.get(name, []))
                    return self._send(200, {"name": name, "ftl": ftl, "keywords": graph.layer_keywords[name]})
                m = re.match(r"/graph/api/v1/geopublisher/(layers|vector)/([^/]+)/style", self.path)
                if m:
                    kind = "vector" if m.group(1) == "vector" else "raster"
                    if graph.layers.get(m.group(2)) != kind:
                        return self._send(404, {"message": f"{kind} layer {m.group(2)!r} not found"})
                    style = json.loads(body)["style"]
                    if style not in graph.styles:
                        return self._send(400, {"message": f"style {style!r} not found"})
                    graph.layer_style[m.group(2)] = style
                    return self._send(200, {"name": m.group(2), "default_style": style})
                return self._send(404, {"message": "not found"})

            def do_DELETE(self):
                graph.requests.append(("DELETE", self.path))
                if self._denied():
                    return
                m = re.match(r"/graph/api/v1/geopublisher/(vector|raster)/(.+)", self.path)
                if m and m.group(2) in graph.layers:
                    del graph.layers[m.group(2)]
                    return self._send(202, {"name": m.group(2), "status": "Deleting"})
                return self._send(404, {"message": "not found"})

        return Handler


class RangeFileServer:
    """Serves files from a folder with HTTP Range support, like S3/Azure/GCS do for GDAL."""

    def __init__(self, folder):
        self.folder = folder
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def _handler(self):
        folder = self.folder

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _file(self):
                import os
                path = os.path.join(folder, self.path.lstrip("/").split("?")[0])
                return path if os.path.isfile(path) else None

            def do_HEAD(self):
                import os
                path = self._file()
                if not path:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(os.path.getsize(path)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()

            def do_GET(self):
                path = self._file()
                if not path:
                    self.send_response(404)
                    self.end_headers()
                    return
                with open(path, "rb") as f:
                    data = f.read()
                m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
                if m:
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else len(data) - 1
                    chunk = data[start:end + 1]
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{start + len(chunk) - 1}/{len(data)}")
                else:
                    chunk = data
                    self.send_response(200)
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(chunk)

        return Handler
