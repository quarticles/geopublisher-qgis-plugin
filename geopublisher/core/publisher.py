"""Background publishing (QgsTask): prepare file → style → upload → wait until published →
wait until the layer is ready → (published: the result shows) → wait until Graph's map lists it.

Every step, request and answer goes to the task's PublishLog. Stop cancels the task and, through
its QgsFeedback, the network request in progress.

Everything read from the QGIS layer (features via QgsVectorLayerFeatureSource, the SLD)
is captured on the main thread in PublishJob.from_layer(), so the task never touches
the layer object itself.
"""

import math
import os
import tempfile
import time
from dataclasses import dataclass, field

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeedback,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsTask,
    QgsVectorLayerFeatureSource,
)
from qgis.PyQt.QtCore import pyqtSignal

from . import http, icons, prepare, raster_source, wms
from .client import GraphError, epsg_code
from .publish_log import PublishLog, duration
from .style_export import StyleExporter

FIRST_WAITS_S = (1, 2, 4)        # check soon after a step starts, then every POLL/READY interval
POLL_INTERVAL_S = 5
POLL_TIMEOUT_S = 30 * 60         # then stop waiting (Graph keeps importing) and say where to look
POLL_ERRORS_S = 5 * 60           # status requests failing this long in a row: stop waiting too
READY_INTERVAL_S = 10            # Graph's web app refreshes layer status every 10 s
READY_TIMEOUT_S = 10 * 60
MAP_ATTEMPTS = 6                 # …and checks its map service up to 6 times after Ready
MAX_ZOOM = 12                    # Graph's default deepest tile cache level for rasters
WEB_MERCATOR_ZOOM0_M = 156543.03392804097   # metres per pixel at zoom 0 (256-pixel tiles)

STEPS = ("prepare", "style", "upload", "import", "ready", "map")
STEP_LABELS = {
    "prepare": "Prepare data",
    "style": "Upload style",
    "upload": "Upload data",
    "import": "Publishing",
    "ready": "Layer ready",
    "map": "On the web map",
}


@dataclass
class PublishJob:
    kind: str                      # "vector" | "raster"
    name: str
    title: str
    keywords: list
    style_name: str = ""           # existing Graph style; empty = use the QGIS style
    sld: str = ""
    azure_key: str = ""            # file already in Graph's Azure container: Graph reads it there
    azure_input_layer: str = ""    # vector: the layer inside that file
    srs: str = "EPSG:3857"         # raster: the COG's CRS (only Azure files can use another one)
    target_srid: str = "3857"      # vector: the CRS Graph stores the layer in
    source_srid: str = ""          # vector: the data's CRS when it isn't the layer's own
    target_table: str = ""         # vector: PostGIS table (Graph uses <workspace>_<name> when empty)
    selected_only: bool = False    # vector: publish only the features selected when Publish was clicked
    ftl: str = ""                  # raster: the map popup template ("" for none)
    style_icons: icons.StyleIcons = field(default_factory=icons.StyleIcons)   # vector: the QGIS style's SVG icons
    zoom_stop: int = 0             # raster upload: the tile cache's deepest level (0 = Graph's default)
    raster: dict = field(default_factory=dict)
    vector: dict = field(default_factory=dict)

    def style_key(self):
        """What a style made from this job depends on: the SLD and its icons by content (an edited
        SVG file keeps its path, so the SLD's text alone doesn't change). None without a QGIS style."""
        if not self.sld:
            return None
        return self.sld, tuple(sorted(icon.stored_name for icon in self.style_icons.icons))

    @classmethod
    def from_layer(cls, layer, name, title, keywords, existing_style="", azure_key="", azure_input_layer="",
                   srs="EPSG:3857", target_srid="3857", source_srid="", target_table="", selected_only=False,
                   ftl=""):
        """Capture what the task needs. Must run on the main thread."""
        job = cls(kind="raster" if isinstance(layer, QgsRasterLayer) else "vector",
                  name=name, title=title, keywords=list(keywords), style_name=existing_style,
                  azure_key=azure_key, azure_input_layer=azure_input_layer, srs=srs or "EPSG:3857",
                  target_srid=epsg_code(target_srid) or "3857", source_srid=epsg_code(source_srid),
                  target_table=target_table.strip(),
                  selected_only=selected_only and not isinstance(layer, QgsRasterLayer),
                  ftl=ftl if isinstance(layer, QgsRasterLayer) else "")
        if not existing_style:
            ok, sld, _replaced = StyleExporter.export(layer)   # the Publish tab lists _replaced
            if not ok:
                raise GraphError(f"The QGIS style couldn't be converted to SLD: {sld}")
            job.sld = sld
            if job.kind == "vector":
                job.style_icons = icons.collect(sld)
                if job.style_icons.problems():
                    raise GraphError("The style's SVG icons can't be uploaded: " + "; ".join(job.style_icons.problems()))
        if job.kind == "raster":
            try:
                source = raster_source.resolve(layer)
            except raster_source.UnsupportedSource as e:
                raise GraphError(str(e))
            job.raster = {"source": source}
            if not azure_key:
                job.zoom_stop = zoom_for(layer)
            if source.reader == "qgis" and not azure_key:
                job.raster.update({
                    "provider": layer.dataProvider().clone(),
                    "extent": layer.extent(), "crs": layer.crs(),
                    "width": layer.width(), "height": layer.height(),
                })
        else:
            crs = layer.crs()
            if job.source_srid and crs.authid() != f"EPSG:{job.source_srid}":
                crs = QgsCoordinateReferenceSystem(f"EPSG:{job.source_srid}")   # the user says it's this
            ids = list(layer.selectedFeatureIds()) if job.selected_only else None   # later selections don't count
            if ids == []:
                raise GraphError("No features are selected.")
            job.vector = {
                "source": QgsVectorLayerFeatureSource(layer),
                "fields": layer.fields(),
                "crs": crs,
                "wkb_type": layer.wkbType(),
                "geometry_type": layer.geometryType(),
                "count": len(ids) if ids is not None else layer.featureCount(),
                "feature_ids": ids,
            }
        return job


def zoom_for(layer):
    """The tile cache's deepest useful level for a raster: the first Web Mercator zoom whose pixels
    are as small as the raster's own, at most MAX_ZOOM. Graph seeds the whole world down to this
    level, so a coarse raster (30 km pixels) needs 3 levels, not 12. 0 when it can't be told."""
    try:
        extent, crs = layer.extent(), layer.crs()
        center = extent.center()
        step = QgsPointXY(center.x() + layer.rasterUnitsPerPixelX(), center.y())
        to_mercator = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:3857"), QgsProject.instance())
        a, b = to_mercator.transform(center), to_mercator.transform(step)
        # Both the raster's pixel and a zoom level's pixel are measured in Web Mercator, which
        # stretches them alike at any latitude: compare them directly.
        metres = math.hypot(b.x() - a.x(), b.y() - a.y())
    except Exception:  # noqa: BLE001 - no zoom then: Graph's default applies
        return 0
    if not metres or not math.isfinite(metres) or metres <= 0:
        return 0
    return max(1, min(MAX_ZOOM, math.ceil(math.log2(WEB_MERCATOR_ZOOM0_M / metres))))


def _waits(interval):
    """Seconds to wait between status checks: soon at first (FIRST_WAITS_S), then `interval`."""
    for wait in FIRST_WAITS_S:
        yield min(wait, interval)
    while True:
        yield interval


def _refusal(message):
    """A GraphError for what Graph itself said went wrong (a Failed status): a real failure, also
    when Stop was clicked meanwhile."""
    error = GraphError(message)
    error.refused = True
    return error


def _refused(error):
    return getattr(error, "refused", False)


MAY_STILL_PUBLISH = "The server may still publish it: check the Layers tab before publishing it again."


GATEWAY_STATUSES = (502, 503, 504)    # what a proxy in front of the server answers when the server doesn't


def _answered(error):
    """The server itself answered the request, so it said what it did. No answer, or a proxy's
    502/503/504, leaves open whether the server got the whole request and goes on with it."""
    return bool(error.status) and error.status not in GATEWAY_STATUSES


class PublishTask(QgsTask):
    step_changed = pyqtSignal(str, str, str)   # step, state ("running"|"done"|"warning"|"failed"|"info"), detail
    published = pyqtSignal(bool)               # the layer is published (True: ready); the map check goes on

    def __init__(self, client, job, map_logins=None, summary=""):
        super().__init__(f"Publish {job.name} to the server", QgsTask.Flag.CanCancel)
        self.client = client
        self.job = job
        # The logins the map check tries, in order (wms.map_logins), read on the main thread:
        # session().map_logins(). None: the API token alone, when signed in with one.
        self.map_logins = list(map_logins) if map_logins is not None else wms.map_logins(client)
        self.log = PublishLog(f"Publishing {job.name}" + (f": {summary}" if summary else ""))
        self.error = ""
        self.stopped = False                 # Stop was clicked
        self.accepted = False                # Graph has the layer: stopping no longer undoes anything
        self.sent = False                    # the publish request reached Graph, whose answer may not have
        self.ready = False                   # the layer is served
        self.popup_dropped = False           # a map popup was sent but Graph didn't keep it
        self.icons_uploaded = []             # stored names of the style's icons on Graph
        self.on_map = False                  # Graph's map service lists it
        self.style_used = ""
        self.style_created = False           # this task created style_used from the QGIS style
        self._feedback = QgsFeedback()       # cancels the request in progress when Stop is clicked
        self._started = {}                   # step -> when it started (for its duration)

    def cancel(self):
        self.stopped = True
        self._feedback.cancel()
        super().cancel()

    def _cancelled(self):
        """Stop was clicked, or QGIS cancelled the task (isCanceled() alone misses a Stop clicked
        before the task manager started it)."""
        return self.stopped or self.isCanceled()

    def _next_step(self, step):
        """Start a step, unless Stop was clicked meanwhile."""
        if self._cancelled():
            raise prepare.Cancelled()
        self._step(step, "running")

    def _step(self, step, state, detail=""):
        """Report a step to the Publish tab and the log. The log says how long each step took."""
        label = STEP_LABELS[step]
        if state == "running" and step not in self._started:
            self._started[step] = time.monotonic()
            self.log.add(f"{label} started" + (f": {detail}" if detail else ""))
        elif state == "running":
            self.log.add(f"{label}: {detail}" if detail else f"{label}: running")
        else:
            took = time.monotonic() - self._started.get(step, time.monotonic())
            words = {"done": "done", "warning": "warning", "failed": "failed", "info": "skipped"}.get(state, state)
            self.log.add(f"{label} {words} in {duration(took)}" + (f": {detail}" if detail else ""),
                         "error" if state == "failed" else "warning" if state == "warning" else "info")
        self.step_changed.emit(step, state, detail)

    def run(self):
        with http.task_context(self._feedback, self.log):
            ok = self._publish_in_place() if self.job.azure_key else self._publish_upload()
        if ok and self.stopped:
            self.log.add(f"Stopped waiting after {duration(self.log.elapsed())}: {self.error}", "warning")
        else:
            self.log.add(("Published" if ok else "Not published") + f" in {duration(self.log.elapsed())}"
                         + ("" if ok else f": {self.error}"), "info" if ok else "error")
        return ok

    def _publish_upload(self):
        step = "prepare"
        try:
            with tempfile.TemporaryDirectory(prefix="graph_publish_") as tmp:
                self._next_step(step)
                upload_path = self._prepare(tmp)
                self._step(step, "done", self._size(upload_path))
                self.setProgress(20)

                step = "style"
                self._next_step(step)
                self.style_used = self._style()
                self._step(step, "done", self._style_detail())
                self.setProgress(30)

                step = "upload"
                if self._cancelled():
                    raise prepare.Cancelled()
                self._step(step, "running", self._size(upload_path))
                with http.watch_upload(self._mark_sent):
                    if self.job.kind == "vector":
                        # The GeoPackage is already in the target CRS, and says so itself.
                        import_id = self.client.publish_vector(
                            upload_path, self.job.name, self.job.title, self.style_used,
                            self.job.keywords, input_layer=self.job.name, target_srid=self.job.target_srid,
                            target_table=self.job.target_table)
                    else:
                        self.client.publish_raster(
                            upload_path, self.job.name, self.job.title, self.style_used, self.job.keywords,
                            ftl=self.job.ftl, zoom_stop=self.job.zoom_stop)
                self.accepted = True
                self._step(step, "done")
                self.setProgress(60)

            step = "import"
            self._step(step, "running")
            if self.job.kind == "vector" and not self._wait(self.client.vector_status, import_id):
                return self._published_after_all()     # accepted; still importing (see the step's warning)
            self._step(step, "done")
            self.setProgress(80)

            step = "ready"
            self._until_served()
            return True
        except prepare.Cancelled:
            self.error = self._stopped()
        except GraphError as e:
            self.error = self._error_message(e)
        except Exception as e:  # noqa: BLE001 - shown to the user, task must not crash QGIS
            self.error = f"{type(e).__name__}: {e}"
        return self._failed_or_carried_on(step)

    def _publish_in_place(self):
        """File already in Graph's Azure container. A raster: Graph converts it next to the
        original. A vector: Graph imports it from Azure. Nothing is downloaded or uploaded."""
        step = "prepare"
        try:
            self._started[step] = time.monotonic()
            self._step(step, "done", "not needed, the file stays in Azure")
            step = "style"
            self._next_step(step)
            self.style_used = self._style()
            self._step(step, "done", self._style_detail())
            self.setProgress(30)

            step = "upload"
            self._next_step(step)
            with http.watch_upload(self._mark_sent):
                if self.job.kind == "vector":
                    import_id = self.client.publish_vector_from_azure(
                        self.job.azure_key, self.job.name, self.job.title, self.style_used, self.job.keywords,
                        self.job.azure_input_layer, target_srid=self.job.target_srid,
                        source_srid=self.job.source_srid, target_table=self.job.target_table)
                    status = self.client.vector_status
                else:
                    import_id = self.client.publish_raster_from_azure(
                        self.job.azure_key, self.job.name, self.job.title, self.style_used, self.job.keywords,
                        srs=self.job.srs, ftl=self.job.ftl)
                    status = self.client.raster_azure_status
            self.accepted = True
            self._step(step, "done", "nothing uploaded")
            self.setProgress(50)

            step = "import"
            self._step(step, "running")
            if not self._wait(status, import_id):
                return self._published_after_all()     # accepted; still importing (see the step's warning)
            self._step(step, "done")
            self.setProgress(80)

            step = "ready"
            self._until_served()
            return True
        except prepare.Cancelled:
            self.error = self._stopped()
        except GraphError as e:
            self.error = self._error_message(e)
        except Exception as e:  # noqa: BLE001
            self.error = f"{type(e).__name__}: {e}"
        return self._failed_or_carried_on(step)

    def _error_message(self, error):
        """What a GraphError leaves the user with, and whether the server may have the layer anyway."""
        if _answered(error):
            self.sent = False                # the server answered: it said what it did
        if self.stopped and not _refused(error):
            return self._stopped()
        if self.sent and not self.accepted:
            return f"{error}\n\n{MAY_STILL_PUBLISH}"
        return str(error)

    def _mark_sent(self, url):
        if "/geopublisher/" in url:          # the publish request itself, not a sign-in made on the way
            self.sent = True

    @property
    def may_have_published(self):
        """Graph has the layer, or got the whole request before Stop cut its answer off."""
        return self.accepted or self.sent

    def _stopped(self):
        """After Stop: when the request had reached Graph but its answer hadn't come, ask Graph
        whether it has the layer (with a request Stop doesn't cancel), then say what happened."""
        if self.sent and not self.accepted:
            try:
                with http.task_context(None, self.log):
                    if any(layer.get("name") == self.job.name for layer in self.client.layers()):
                        self.accepted = True
            except GraphError as e:
                self.log.add(f"Couldn't check whether the server has the layer: {e}", "warning")
        return self.stopped_message()

    def stopped_message(self):
        if self.accepted:
            return "Stopped waiting. The server carries on publishing the layer; check the Layers tab."
        if self.sent:
            return f"Stopped after the server received the layer, before it answered. {MAY_STILL_PUBLISH}"
        return "Stopped. Nothing was published" + (
            f" (the style {self.style_used} was created and is reused next time)." if self.style_created else ".")

    def _failed_or_carried_on(self, step):
        """After an error or Stop. Stopped once Graph has the layer, nothing failed: Graph carries on
        publishing it, so the task ends as published (not ready), not as a failure."""
        if self.stopped and self.accepted and self.error == self.stopped_message():
            self._step(step, "warning", "stopped waiting; the server carries on, check the Layers tab")
            return self._published_after_all()
        self._step(step, "failed", self.error)
        return False

    def _published_after_all(self):
        """Graph has the layer but the wait stopped (too long, or the status couldn't be read)."""
        self.published.emit(False)
        return True

    def _prepare(self, tmp):
        if self.job.kind == "raster":
            r = self.job.raster
            out = os.path.join(tmp, self.job.name + ".tif")
            if r["source"].reader == "qgis":
                raw = prepare.export_raster_with_qgis(
                    r["provider"], r["extent"], r["crs"], r["width"], r["height"],
                    os.path.join(tmp, "export.tif"), self._cancelled)
                return prepare.prepare_raster(raw, out, is_cancelled=self._cancelled)
            raster_source.apply_credentials(r["source"])
            return prepare.prepare_raster(r["source"].gdal_path, out, r["source"].local_file, self._cancelled)
        v = self.job.vector
        return prepare.export_vector(
            v["source"], v["fields"], v["crs"], v["wkb_type"], v["geometry_type"], v["count"],
            os.path.join(tmp, self.job.name + ".gpkg"), self.job.name,
            is_cancelled=self._cancelled, progress=lambda p: self.setProgress(p * 0.2),
            target_crs=f"EPSG:{self.job.target_srid}", feature_ids=v["feature_ids"])

    def _style(self):
        if self.job.style_name:
            return self.job.style_name
        sld = self._with_icons(self.job.sld) if self.job.style_icons.icons else self.job.sld
        name = self.client.create_unique_style(self.job.name, sld)
        self.style_created = True
        return name

    def _style_detail(self):
        count = len(self.icons_uploaded)
        return self.style_used + (f" with {icons.count_text(count)}" if count else "")

    def _with_icons(self, sld):
        """Upload the style's SVG icons and return the SLD pointing at them."""
        self._step("style", "running", f"uploading {icons.count_text(len(self.job.style_icons.icons))}")
        sld, self.icons_uploaded = icons.upload(self.client, sld, self.job.style_icons, self._cancelled)
        return sld

    def _wait(self, get_status, import_id):
        """Poll the import until Graph says Published (True) or Failed (an error). As in Graph's web
        app a failed status request isn't a failed import: it's retried. Returns False when it
        stops waiting (too long, or the status can't be read); Graph carries on importing."""
        deadline = time.time() + POLL_TIMEOUT_S
        last, failing_since, waits = "", None, _waits(POLL_INTERVAL_S)
        while True:
            if self._cancelled():
                raise prepare.Cancelled()
            try:
                status = get_status(import_id)
            except GraphError as e:
                if self._cancelled():
                    raise
                failing_since = failing_since or time.time()
                if time.time() - failing_since >= POLL_ERRORS_S:
                    self._step("import", "warning", f"stopped waiting, the status can't be read ({e}); "
                                                    "check the Layers tab")
                    return False
                self._step("import", "running", f"status not available, retrying ({e})")
                last = ""
            else:
                failing_since = None
                state = status["status"].lower()
                if state != last:
                    self._step("import", "running", status["status"])
                    last = state
                if state == "published":
                    return True
                if state == "failed":
                    raise _refusal("The server could not import the layer: " + (status["error"] or "no details"))
            if time.time() >= deadline:
                self._step("import", "warning", "still importing after 30 minutes; check the Layers tab")
                return False
            time.sleep(next(waits))

    def _until_served(self):
        """Wait until the layer is ready (the result shows then: `published`), then for Graph's map
        service to list it. Only a Failed status is an error; running out of time leaves a warning."""
        self._step("ready", "running")
        deadline, last_error, last_reason, waits = time.time() + READY_TIMEOUT_S, "", "", _waits(READY_INTERVAL_S)
        while True:
            if self._cancelled():
                self._step("ready", "warning", "stopped waiting; check the Layers tab")
                self.published.emit(False)
                return
            try:
                detail = self.client.layer_detail(self.job.name)
            except GraphError as e:         # the new layer can take a moment to be listed
                detail, last_error = None, str(e)
            if detail and detail["status"] == "Failed":
                raise _refusal("The server couldn't set up the layer: " + (detail["reason"] or "no details"))
            if detail and detail["status"] == "Ready":
                break
            reason = (detail or {}).get("waiting", "")
            if reason and reason != last_reason:     # e.g. stuck on a missing dependency: say so
                self.log.add(f"The server says the layer is waiting: {reason}", "warning")
                self._step("ready", "running", "The server is still setting it up (details in the log)")
                last_reason = reason
            if time.time() >= deadline:
                self._step("ready", "warning", "still setting up after 10 minutes; check the Layers tab"
                           + (f" ({last_error})" if last_error else ""))
                self.published.emit(False)
                return
            time.sleep(next(waits))
        self.ready = True
        if self.job.ftl and not (detail["stores_ftl"] and detail["ftl"].strip()):
            self.popup_dropped = True        # an older Graph ignores the field without an error
            self._step("ready", "warning", "The server didn't store the map popup: this server "
                                           "doesn't support map popups yet")
        else:
            self._step("ready", "done")
        self.setProgress(90)
        self.published.emit(True)            # the result shows now; the map check carries on

        logins = list(self.map_logins)
        if not logins:
            self._started["map"] = time.monotonic()
            self._step("map", "info", "not checked, no WMS token saved")
            self.setProgress(100)
            return
        self._step("map", "running")
        waits = _waits(READY_INTERVAL_S)
        def lookup(login):
            return wms.find_layer(self.client.server_url, login.authcfg, self.job.name, self.client.workspace,
                                  headers=login.headers)

        for attempt in range(MAP_ATTEMPTS):
            if self._cancelled():
                self._step("map", "warning", "stopped waiting")
                break
            login, found = wms.first_accepted(logins, lookup)
            logins = logins[logins.index(login):]   # the map took this one: the next attempts use it
            if found.layer_name:
                self.on_map = True
                self._step("map", "done", found.layer_name)
                break
            if found.problem == "token":
                self._step("map", "warning", "The web map didn't accept the token")
                break
            if attempt < MAP_ATTEMPTS - 1:
                time.sleep(next(waits))
        else:
            self._step("map", "warning", "not on the web map yet; it appears after the next refresh")
        self.setProgress(100)

    @staticmethod
    def _size(path):
        size = os.path.getsize(path)
        return f"{size / 1048576:.1f} MB" if size >= 1048576 else f"{size / 1024:.0f} KB"
