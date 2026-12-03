# Limitations and why they exist

Most limits come from what the server's API offers today. The plugin uses that API as it is, so
these need changes on the server first.

| Limitation | Why | Workaround |
|---|---|---|
| Accounts that only sign in with Microsoft can't sign in | The plugin signs in with the server's username/password login; those accounts have no password | Use an account with a password, or an API token |
| Signed in with an API token, layer access can't be changed | The server only lets users manage layer access | Sign in with a username and password for the Access tab |
| A published layer's data can't be replaced | The server has no "overwrite" for layer data | Unpublish, then publish again. The style and use cases can be changed in place |
| Uploads from disk are limited in size | The file goes to the server in one request, so the server's upload limit applies | Put large files in the server's cloud storage and [publish in place](../how-to/publish-from-azure.md) |
| Only the server's cloud storage can be used in place | The server can only read cloud files from its own storage | Files elsewhere are copied |
| Vector layers' use cases show as none on the server versions before October 2026 | Those don't return keywords for vector layers | Update the server; saving use cases still works |
| A style made by a failed publish stays | The server has no way to delete a style | Publishing the same QGIS style again reuses it |
| Titles of layers published elsewhere may show as names | The server's layer list has no titles | Save a WMS token: titles are then read from the map service |
| No publish dates | The server doesn't record when a layer was published | n/a |
| No layer groups, abstracts, GetFeatureInfo templates, ImageMosaic or time series | Not supported by the web app's GeoPublisher yet | n/a |
| NetCDF and other raster formats (VRTs are supported) | Not converted yet | Convert to GeoTIFF first |
| Map and tile services (WMS, XYZ, ArcGIS) can't be published | They're pictures of data, not data | Publish the source data |
| Layer availability (served / not served) can't be toggled | The web app doesn't expose it either | n/a |
| A raster's map popup shows the pixel value, not its class label or unit | Since May 2026 the web map shows only the template's Type and pixel value; the label and the unit are in the template (batch feature info and PDF reports use them) | The Map popup preview shows what the web map shows; the server has to show the class again |
| Parts of an SLD aren't kept when it's applied to a QGIS layer | QGIS's SLD reader doesn't know GeoServer's markers (`shape://`, hatch names), functions or several styles; raster contrast settings, ShadedRelief and ImageOutline have no equivalent | *Apply Style?* lists them; adjust the style in QGIS afterwards |
