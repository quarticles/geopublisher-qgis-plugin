# Choose which roles can see a layer

Decide which roles can see one of your layers, as in the Access tab of the web app.

**You need** the `MANAGE_ROLES_SUBSET_LAYER_ACCESS` right (or `WRITE_PUBLISHING`, as publishing
administrators have). Without either, the panel has no **Access** tab, as in the web app; ask your
administrator.

1. Open the **Access** tab of the GeoPublisher panel.
2. Pick the layer on the left (**Search layers by name** to find it). The first layer is
   selected when the tab opens.
3. On the right, roles are listed side by side:
   - **Without Access · click to grant**
   - **With Access · click to revoke**
4. Click a role to move it to the other list. Use **Search roles by name** to find one.
5. Click **Save Access**. It's enabled only when something changed; nothing is sent to the server
   before you click it.

The editor says *Access saved at …*.

## Good to know

- **Changes apply the next time each user logs in.** Active sessions keep the access they
  had.
- **You only see and change the roles you manage.** Your own roles are not listed. The server never
  changes roles outside the set you manage, even though saving sends the whole list.
- **Unsaved changes are kept** while you stay on the same layer, even when the list
  refreshes.
