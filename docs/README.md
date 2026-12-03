# GeoPublisher documentation

GeoPublisher is a QGIS plugin that publishes vector layers and rasters to
Quarticle's cloud-based location intelligence platform. It signs in with your account and uses the server's
GeoPublisher API, so a layer published from QGIS is the same as one published from the web app.
Like the web app's GeoPublisher, it's one panel (docked at the bottom of QGIS) with four tabs:
Layers, Publish, Access and Styles.

The documentation is split by what you need right now:

| You want to… | Read |
|---|---|
| **Learn**: install the plugin and publish your first layer | [Getting started](getting-started.md) |
| **Do a task**: publish, change a style, share a layer, add it to the map | [How-to guides](#how-to-guides) |
| **Look something up**: every field, rule, status and endpoint | [Reference](#reference) |
| **Understand** how publishing works and why | [Explanation](#explanation) |
| **Fix a problem** | [Troubleshooting](troubleshooting.md) |
| **Work on the plugin** | [Development](#development) |

## How-to guides

- [Publish a vector layer](how-to/publish-a-vector-layer.md)
- [Publish a raster](how-to/publish-a-raster.md)
- [Publish a file that's already in the server's cloud storage](how-to/publish-from-azure.md)
- [Manage your published layers](how-to/manage-published-layers.md): status, style, use cases, unpublish
- [Choose which roles can see a layer](how-to/manage-layer-access.md)
- [Manage your workspace's styles](how-to/manage-styles.md): edit, create from SLD or a QGIS layer
- [Apply an SLD to a QGIS layer](how-to/apply-an-sld-to-a-layer.md): a server style or a pasted one
- [Add a published layer to the QGIS map](how-to/add-a-layer-to-the-map.md)
- [Report a problem](how-to/report-a-problem.md)

## Reference

- [GeoPublisher panel](reference/geopublisher-panel.md): opening it, sign-in, header, sidebar
- [Layers tab](reference/layers-tab.md): list, filters, refresh, Layer Status pane
- [Publish tab](reference/publish-tab.md): raster and vector forms, Checks, publishing steps
- [Access tab](reference/access-tab.md): layers and role access
- [Styles tab](reference/styles-tab.md): style library, editor, New Style, Apply to QGIS Layer
- [Use cases](reference/use-cases.md): what each one does on the server, and its keyword
- [Naming rules](reference/rules.md)
- [Supported data and what the server receives](reference/data-formats.md)
- [Server API calls](reference/server-api.md)
- [Settings, credentials and privacy](reference/settings-and-security.md)

## Explanation

- [How publishing works](explanation/how-publishing-works.md)
- [Limitations and why they exist](explanation/limitations.md)

## Development

- [Development guide](development/README.md): setup, tests, QGIS 3/4 compatibility
- [Architecture](development/architecture.md)
- [Releasing](development/releasing.md)

See also the [changelog](../CHANGELOG.md).
