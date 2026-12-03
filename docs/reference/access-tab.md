# Access tab

The third tab of the [GeoPublisher panel](geopublisher-panel.md): which roles can see
each of your layers, as in the Access tab of the web app's GeoPublisher.

**Shown only** to accounts with `WRITE_PUBLISHING` or `MANAGE_ROLES_SUBSET_LAYER_ACCESS`, as
in the web app. The plugin reads your rights from the sign-in token; if a server's token doesn't
list them, the tab is shown and the server's answer decides.

## Layers (left)

- **Layers N**, with *Pick a layer to manage its access.* or, when searching,
  *Showing X of Y layers*.
- **Search layers by name**: matches anywhere in `workspace:name`, ignoring case.
- The layers, as `workspace:name`. Long names are shortened in the middle; hover for the full
  name.

The first layer is selected when the tab opens, so the editor is usable right away. With no
match: *No layers match "…".* and **Clear Search**. With no layers: *No published layers to
manage yet.*

## Layer Access (right)

For the selected layer (*No layer selected* otherwise):

| Part | |
|---|---|
| **ROLES · WITH / WITHOUT ACCESS** | **Search roles by name** filters both lists |
| **Without Access · click to grant** | Roles that can't see the layer. Click one to grant access |
| **With Access · click to revoke** | Roles that can. Click one to revoke access |
| **Save Access** | Enabled once something changed; nothing is sent to the server before. Then *Access saved at …* |

*No manageable roles for this layer.* when you manage none of the roles. Without
`MANAGE_ROLES_SUBSET_LAYER_ACCESS`, the editor says so instead.

Access changes take effect the next time each user logs in; active sessions are not
invalidated. See [Choose which roles can see a layer](../how-to/manage-layer-access.md).
