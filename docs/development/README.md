# Development guide

## Requirements

- QGIS **3.44+** (Qt5) and QGIS **4.x** (Qt6) installed: the plugin supports both, and changes
  are tested on both.
- No other dependencies: the plugin uses only what ships with QGIS (PyQGIS, GDAL/OGR).
- The server's code is **not** changed by plugin work. The plugin only uses the server's existing API; if
  a feature needs a server change, it's requested from the server's maintainers.

## Install a development copy

Link the package into your QGIS profile, then enable **GeoPublisher** in
**Plugins → Manage and Install Plugins**:

```bash
# QGIS 3
ln -s "$PWD/geopublisher" \
  ~/Library/Application\ Support/QGIS/QGIS3/profiles/default/python/plugins/geopublisher
# QGIS 4
ln -s "$PWD/geopublisher" \
  ~/Library/Application\ Support/QGIS/QGIS4/profiles/default/python/plugins/geopublisher
```

(Linux: `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/`; Windows:
`%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\`.)

To reload after a change, use the *Plugin Reloader* plugin. When you add a new module, restart
QGIS instead: Plugin Reloader can miss modules it hasn't seen before.

## Run the tests

The suite runs in a headless QGIS with a throw-away profile, password database and network
cache (a temporary folder, removed when the run ends, not your own QGIS profile or cache), against
`FakeGraph`, a local HTTP server that behaves like the server's API. No GeoPublisher server or network is
needed.

Run it with the Python that ships with each QGIS:

```bash
# macOS
/Applications/QGIS.app/Contents/MacOS/python tests/run.py              # QGIS 3.x (Qt5)
/Applications/QGIS-final-4_2_2.app/Contents/MacOS/python tests/run.py  # QGIS 4.x (Qt6)
```

The first line printed is the QGIS and Qt version under test. Run both before every commit.

Or in the official QGIS Docker images, as GitHub runs it (add `--platform linux/amd64` on Apple
silicon; the images are amd64 only):

```bash
docker run --rm -v "$PWD":/src -w /src qgis/qgis:3.44 python3 tests/run.py
docker run --rm -v "$PWD":/src -w /src qgis/qgis:4.2 python3 tests/run.py
```

### On GitHub

[`.github/workflows/tests.yml`](../../.github/workflows/tests.yml) runs the suite in those two
images for every pull request into `develop` or `main` and every push to them. Both must pass
before a pull request merges. When a new QGIS LTR or release comes out, update the image tags in
the workflow's matrix.

| File | Covers |
|---|---|
| `tests/test_core.py` | Rules, client over HTTP, settings, SLD export |
| `tests/test_publish.py` | Vector/raster preparation and the publish task end to end, Ready/map waiting |
| `tests/test_sources.py` | Cloud, GeoPackage and PostGIS rasters; files in the server's cloud storage |
| `tests/test_ui.py` | Publish tab (forms, EPSG, Commit Publish), Layers tab (status, filters, style, use cases, refresh), role editor |
| `tests/test_dock.py` | The dock: sign-in, counts, tabs, Access visibility, Access and Styles tabs |
| `tests/test_add_to_map.py` | WMS token and Add to map |
| `tests/test_report.py` | Problem reports and redaction |
| `tests/test_publish_progress.py` | Result at Ready, first checks, Stop, the publish log |
| `tests/test_raster_zoom.py` | The tile cache depth sent with raster uploads |
| `tests/test_sld_import.py` | SLD → QGIS style: which layers can take it, warnings, vector and raster round trips, Undo, Apply to QGIS Layer |
| `tests/test_plugin.py` | Loading and unloading the plugin |
| `tests/test_old_name.py` | Upgrading from 1.5: the old folder's settings are copied once at start, saved logins still sign in; a copy of the old plugin still installed is pointed out |
| `tests/test_ftl_trim.py` | Only the FTL code the plugin uses ships; nothing in the package runs programs |
| `tests/test_qgis_env.py` | The test QGIS keeps its network cache in the run's temporary profile |
| `tests/test_use_cases.py` | The use-case table, what is sent (GeoTIFF with the map popup, one PDF section, other keywords kept), its checks, the picker; the docs table agrees with it |
| `tests/test_sld_file.py` | Opening an SLD file: encodings, size, icons beside the file, the New Style form |
| `tests/test_form_rows.py` | Hidden form rows take no space (Publish tab, Map popup window) |
| `tests/test_neutral_wording.py` | Messages, metadata and docs say *the server* / *the web map*, not the web app's product name; no client names anywhere; the package's name up to 1.5 only in `settings.OLD_NAME` |
| `tests/test_xml_safe.py` | The safe XML reader: same tree, canonical text and stored hashes as `xml.etree`, XML attacks refused, no `xml.etree` in the package |
| `tests/fake_graph.py` | `FakeGraph` and `RangeFileServer` (an S3/Azure-like file server) |

When you add a server call, add its route to `FakeGraph`, following the server's real responses
(check the server repository's handlers for the exact JSON).

A test that makes a tab or a dock registers `self.addCleanup(close_widget, tab)` (from
`qgis_env`): it detaches the widget and deletes it, so it can't react to later tests' layers and
sessions. A leaked Publish tab follows the project's layers and asks the server about each one, which
makes later tests depend on the order they run in. Patch `time` in the module that uses it
(`mock.patch.object(session_module.time, "monotonic", …)`), not `time.monotonic` for everyone.

## QGIS 3 / QGIS 4 compatibility

- Import Qt only through `qgis.PyQt`, never `PyQt5`/`PyQt6`.
- Use scoped enums: `Qt.AlignmentFlag.AlignLeft`, `QMessageBox.StandardButton.Yes`,
  `Qgis.GeometryType.Point`.
- `exec()`, not `exec_()`.
- `QAction` moved from `QtWidgets` (Qt5) to `QtGui` (Qt6); see `plugin.py` for the import.
- Some QGIS methods return a bool in one version and a tuple in another (for example
  `QgsAuthManager.storeAuthenticationConfig`); handle both, as `core/settings.py` does.
- The dock is usually short: put tall content (the Publish form, Layer Status Details) in a
  `QScrollArea` instead of growing the panel.

## Conventions

- `core/` has no widgets; `ui/` has no server API knowledge beyond calling the client.
- Network calls on the main thread run inside `busy()` (wait cursor). Anything that can take
  long (publishing, the 10-second refresh) runs in a `QgsTask`.
- Everything a background task needs from a QGIS layer is captured on the main thread first
  (`PublishJob.from_layer`); tasks never touch layer objects.
- User-facing text follows the web app wording where one exists (statuses, *Use cases*,
  *Save Access*…).
- User-facing text names the plugin (GeoPublisher), *the server*, *the web map* or *your
  administrator*, never the web app's product name (`tests/test_neutral_wording.py` checks).
  A refusal says what to do in one sentence; the technical reason goes in `GraphError.detail`,
  which the problem report collects.
- Secrets live only in the QGIS password manager; settings store their IDs.
- Commit every new module: the release zip is `git archive` of what's committed, and
  `tools/qgis_repo_scan.py` blocks when the package imports a module the zip doesn't have.
- Commit messages: a short imperative subject (`Layers tab: …`, `Publish: …`) and a body that
  says why.

See also [Architecture](architecture.md) and [Releasing](releasing.md).
