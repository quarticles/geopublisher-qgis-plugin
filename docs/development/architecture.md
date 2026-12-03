# Architecture

## Code map

```
geopublisher/
  __init__.py            classFactory() for QGIS
  plugin.py              toolbar button, Plugins menu, layer right-click entry; opens the dock
  metadata.txt           plugin metadata (version, QGIS range, changelog)
  icons/                 GeoPublisher and Quarticle marks
  core/                  no widgets
    client.py            GraphClient: sign-in (JWT, re-login, rights, or an API token) and every GeoPublisher call
    http.py              QGIS networking (QgsBlockingNetworkRequest; PATCH via the network
                         manager) and multipart encoding; task_context: a publish's Stop and log
    rules.py             name/title rules and layer status, mirrored from the server; the use-case table
                         (UseCase: label, help, keyword, group) and its checks
    checks.py            pre-publish Checks; the server's GeoTIFF rules
    prepare.py           GeoPackage export, GeoTIFF conversion
    raster_source.py     where a raster's pixels come from and how to read them; Azure keys
    vector_source.py     whether a vector file can be imported from the server's cloud storage
    publisher.py         PublishJob + PublishTask (QgsTask): the publishing steps
    publish_log.py       PublishLog: a publish's timestamped, redacted log (also in QGIS's Log Messages)
    redact.py            removes tokens, passwords, signed URLs and keys from text
    sld_check.py         SLD checks before sending: the server's structure rules, GeoServer's markers
    sld_file.py          an SLD file from this computer: its encoding (Styles tab, Open File…)
    style_export.py      QGIS style → SLD (vector and raster)
    sld_import.py        SLD → QGIS style: which layers can take it, what QGIS can't read, apply + undo
    sld_raster.py        RasterSymbolizer → QGIS raster renderer (QGIS can't read raster SLDs)
    wms.py               the map service: capabilities, layer names and titles
    popup.py             a raster's map popup template (FTL), with process-data's generator
    ftl/                 process-data's FTL generator and text checks, trimmed (see below)
    settings.py          remembered servers and titles; secrets in QgsAuthManager; copies the
                         settings of versions up to 1.5 (OLD_NAME, another folder name) once
  ui/
    session.py           the signed-in session shared by the dock's tabs (one per QGIS)
    dock.py              GeoPublisherDock: header, account menu, sidebar, sign-in, tab pages
    signin_form.py       Sign in (shown in the dock while signed out)
    layers_tab.py        Layers: list, chips, 10-second refresh (LayersRefreshTask)
    layer_details.py     Layer Status pane: Details and Unpublish
    publish_tab.py       Publish: raster/vector forms, Checks, Commit Publish?, progress
    access_tab.py        Access: layer list + LayerAccess
    layer_access.py      the role editor (Without / With Access)
    styles_tab.py        Styles: Style Library, SLD editor, New Style (paste, Open File…, From QGIS layer),
                         Apply to QGIS Layer
    apply_style.py       Apply Style? (what an SLD brings to a QGIS layer)
    style_picker.py      Styles picker (a layer's default style)
    keyword_picker.py    Use-case picker (grouped by goal, one PDF section) and the Publish tab's Use cases field
    add_to_map.py        WMS token prompt and Add to map
    report.py            problem reports (email / clipboard), with the publish log and recent problems
    about_dialog.py, brand.py, style.py   About box, the panel's look, shared widgets and colours
tests/                   unittest suite + FakeGraph
```

## Main objects

- **`GraphClient`** (`core/client.py`) wraps the API. It's thread-safe: sign-in is guarded by
  a lock, so the publish task and the refresh task can share it with the UI. Errors are raised
  as `GraphError(message, status)` with a message that can be shown as is.
- **`Session`** (`ui/session.py`) holds the client, the layer list, the workspace's style
  names and the Azure listing, and emits `changed` (sign in/out), `layers_changed` and
  `styles_changed`. Tabs listen to it instead of to each other.
- **`GeoPublisherDock`** (`ui/dock.py`) builds each tab the first time it's shown after
  sign-in and drops them all at sign-out (each tab's `detach()` disconnects it from the
  session). It hides the Access tab when `GraphClient.can_manage_access` is false, starts the
  Layers tab's refresh only while that tab is visible, and turns Publish's `view_status`
  into a jump to the Layers tab.
- **`PublishJob` / `PublishTask`** (`core/publisher.py`): the job captures what's needed from
  the layer on the main thread; the task runs the steps and emits
  `step_changed(step, state, detail)` and `published(ready)` (the result, before the map
  check). `cancel()` (Stop) also cancels the request in progress through a `QgsFeedback`.

## Publishing flow

```
PublishTab._publish()                         fields checked, then "Commit Publish?"
  └─ PublishJob.from_layer(layer, …)          main thread: features source, SLD, raster info
  └─ PublishTask(client, job, wms_authcfg)    QGIS task manager thread, inside http.task_context
       prepare   prepare.export_vector (to the Target EPSG) / prepare_raster (EPSG:3857)
       style     client.create_unique_style(name, sld)       (or the chosen server style)
       upload    client.publish_vector / publish_raster      (or …_from_azure in place); raster zoom_stop
       import    poll vector_status / raster_azure_status    after 1, 2, 4 s, then every 5 s, ≤ 30 min
       ready     poll client.layer_detail(name)              after 1, 2, 4 s, then every 10 s, ≤ 10 min
                 → published(ready)                          PublishTab._on_published: result, Add to map
       map       wms.find_layer(…)                           ≤ 6 × 10 s, with a WMS token
  └─ PublishTab._on_finished(ok)              main thread: outcome, View Status, Add to map, remember title

Every step and every `GraphClient` call is written to the task's `PublishLog`; the Publish tab
shows it under **Log** and refreshes the step times every second.
```

## Threads

| Work | Thread |
|---|---|
| UI, short API calls (sign-in, style/use-case/access edits, style save/create) | Main thread, inside `busy()` |
| Publishing | `PublishTask` (QgsTask) |
| Layers tab 10-second refresh | `LayersRefreshTask` (hidden QgsTask); results applied on the main thread through `Session.set_layers` |

`QgsTask.finished()` runs on the main thread, so UI updates happen there.

## process-data's FTL code

`core/ftl/` holds the parts of process-data's `src/methods/ftl_templates.py` and
`ftl_validator.py` the plugin uses, and its `.ftl` assets. `tools/sync_process_data_ftl.sh
[process-data checkout] [ref]` brings them up to date: `tools/ftl_extract.py` copies the names in
its `TAKE` list, and whatever they use from the same module, line for line and in process-data's
order, and leaves the rest out. What's left out runs programs or downloads files (rendering with
GeoServer's engine through Java or Docker, `gdalinfo`, PyYAML), which a QGIS plugin can't do and
the plugin repository's security scan flags. `core/ftl/SOURCE` names the commit; never edit the
copies by hand. When the plugin starts using another name, add it to `TAKE` and sync.
`tests/test_ftl_trim.py` checks that nothing in the package imports `subprocess` or runs programs,
and, with a process-data checkout (`PROCESS_DATA`, default `~/quarticle/quarticle_git/process-data`),
that the copies are exactly what the script makes from that commit.

## Mirrored server rules

`core/rules.py` copies the rules the server enforces, with the source noted in its docstring: the
layer-name regex and length (`backend/geopublisher`), name/title suggestions (the web app's frontend),
what the web app does with each use-case keyword (`USE_CASES`; `docs/reference/use-cases.md`
has the same table, and `tests/test_use_cases.py` checks they agree), and the status rule
(`Failed=True` wins over `ready`). Keep them in
sync when the server changes.
