# GeoPublisher by Quarticle

A QGIS plugin to publish vector layers and rasters to Quarticle's cloud-based location intelligence platform.
Made by [Quarticle](https://quarticle.ch).

The plugin signs in with your account and uses the server's GeoPublisher API: the server imports the
data, sets the layer up on its map and records you as the owner, exactly as if you had
published from the web app.

- **Publish** any vector layer or GeoTIFF/COG/GeoPackage raster, from disk, the cloud or
  PostGIS. The plugin prepares it the way the server expects and uploads your QGIS style.
- **Publish in place** files that are already in the server's cloud storage, with no upload.
- **Manage** your layers like in the web app: status, styles, use cases, access, unpublish.
- **Edit and create styles** in your workspace's style library.
- **Add** published layers back to the QGIS map.

Everything is in one **GeoPublisher** panel docked at the bottom of QGIS, with the same four
tabs as the web app's GeoPublisher: Layers, Publish, Access and Styles.

You need an account or API token with publishing rights on the platform. To get one,
ask your organisation's administrator or write to [contact@quarticle.ch](mailto:contact@quarticle.ch).

Works with **QGIS 3.44 or later, including QGIS 4** (Qt5 and Qt6).

Get it from the official QGIS plugin repository:
[plugins.qgis.org/plugins/geopublisher](https://plugins.qgis.org/plugins/geopublisher/).

## Quick start

1. Install the plugin from QGIS: **Plugins → Manage and Install Plugins…**, search for
   **GeoPublisher** and click **Install Plugin**. While the plugin is experimental, first tick
   **Show also experimental plugins** under **Settings** in that window. Or download
   `geopublisher-<version>.zip` from the [latest release](https://github.com/quarticles/geopublisher-qgis-plugin/releases/latest)
   and use **Install from ZIP** ([details](docs/getting-started.md#1-install-the-plugin); from 1.5
   or earlier, uninstall the old copy once: [Upgrading from 1.5](docs/getting-started.md#upgrading-from-15)).
2. Select a layer and click **Publish with GeoPublisher…** on the toolbar. The GeoPublisher panel opens.
3. Sign in with your account (server, for example `https://geopublisher.example.com`, username,
   password).
4. Check the name, title and Checks, click **Publish**, then **Commit Publish**.

The [getting started tutorial](docs/getting-started.md) walks through it.

## Documentation

All documentation is in [`docs/`](docs/README.md):

- [Getting started](docs/getting-started.md)
- How-to guides: [vector](docs/how-to/publish-a-vector-layer.md),
  [raster](docs/how-to/publish-a-raster.md), [from Azure](docs/how-to/publish-from-azure.md),
  [manage layers](docs/how-to/manage-published-layers.md),
  [access](docs/how-to/manage-layer-access.md), [styles](docs/how-to/manage-styles.md),
  [add to map](docs/how-to/add-a-layer-to-the-map.md),
  [report a problem](docs/how-to/report-a-problem.md)
- Reference: [GeoPublisher panel](docs/reference/geopublisher-panel.md),
  [Layers](docs/reference/layers-tab.md), [Publish](docs/reference/publish-tab.md),
  [Access](docs/reference/access-tab.md), [Styles](docs/reference/styles-tab.md),
  [rules](docs/reference/rules.md),
  [data formats](docs/reference/data-formats.md), [server API](docs/reference/server-api.md),
  [settings and security](docs/reference/settings-and-security.md)
- [How publishing works](docs/explanation/how-publishing-works.md) and
  [limitations](docs/explanation/limitations.md)
- [Troubleshooting](docs/troubleshooting.md)

## Development

See the [development guide](docs/development/README.md), [architecture](docs/development/architecture.md),
[releasing](docs/development/releasing.md) (including the
[plugins.qgis.org checks](docs/development/releasing.md#6-publish-to-pluginsqgisorg)) and
[CONTRIBUTING.md](CONTRIBUTING.md). Changes are
listed in the [changelog](CHANGELOG.md).

## Support

Use **Report an issue** in the plugin, or write to contact@quarticle.ch.

## License

GeoPublisher is free software: you can redistribute it and/or modify it under the terms of the
GNU General Public License as published by the Free Software Foundation, either version 2 of the
License, or (at your option) any later version. See [LICENSE](LICENSE).
