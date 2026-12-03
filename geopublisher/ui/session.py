"""The signed-in Graph session shared by the dock and its dialogs (one per QGIS instance)."""

import time

from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication

from ..core import settings, wms
from ..core.client import GraphClient, GraphError
from ..core.publish_log import ignored

STORES_ICONS_RETRY_S = 60        # ask again whether Graph stores icons, after it didn't answer



def _now():
    """Monotonic seconds: a function of its own so tests can move this module's clock alone."""
    return time.monotonic()

class Session(QObject):
    changed = pyqtSignal()          # signed in / out
    layers_changed = pyqtSignal()   # layer list refreshed
    styles_changed = pyqtSignal()   # workspace style list refreshed

    def __init__(self):
        super().__init__()
        self.client = None
        self.layers = []
        self.layers_version = 0         # +1 each time the layer list is replaced
        self.styles = []                # the workspace's style names
        self.remembered_error = ""      # why the last sign-in with the saved password or token failed
        self._azure_files = None
        self._stores_icons = None        # whether this Graph stores SVG icons (task 3222), once asked
        self._remembered = False         # the API token signed in with is saved
        self._temporary_wms = {}         # (server, token) -> session-only map login (not remembered)
        self.map_titles = None           # {short name: title} from Graph's map, once read this sign-in
        settings.remove_temporary_wms_authcfgs_on_quit()   # once per QGIS run
        self._icons_failed_at = None     # when Graph last didn't answer that (monotonic seconds)

    @property
    def signed_in(self):
        return self.client is not None

    def label(self):
        if not self.client:
            return "Not signed in"
        return f"{self.client.username} · {self.client.workspace}"

    def sign_in(self, server, username, password, remember):
        client = GraphClient(server, username, password)

        def keep():
            if remember:
                settings.save_password(client.server_url, username, password)
            else:
                settings.forget_password(client.server_url)

        return self._start(client, username, settings.PASSWORD, keep, "password")

    def sign_in_with_token(self, server, api_token, remember):
        """Sign in with a Graph API token instead of a password."""
        client = GraphClient.with_api_token(server, api_token)
        if not client.api_token:
            raise GraphError("Paste your API token.")

        def keep():
            # A token that is no longer remembered (this one without Remember me, or an earlier one
            # replaced by this) loses its map login too: only the remembered token keeps one.
            if remember:
                settings.save_api_token(client.server_url, client.api_token)
                self._remembered = True
                settings.remove_remembered_token_wms_authcfgs(client.server_url, keep_token=client.api_token)
            else:
                settings.forget_api_token(client.server_url)
                settings.remove_remembered_token_wms_authcfgs(client.server_url)

        return self._start(client, settings.username_for(client.server_url), settings.API_TOKEN, keep, "API token")

    def _start(self, client, username, method, keep, what):
        try:
            settings.remove_orphaned_temporary_wms_authcfgs([client.server_url])   # left by a crash
        except Exception as e:            # the password manager can't be opened: not this sign-in's job
            ignored("Removing map logins left by a crash", e)
        with busy():
            info = client.sign_in()
            layers = client.layers()
        self._remembered = False
        self.client, self._azure_files, self._stores_icons = client, None, None
        self._replace_layers(layers, emit=False)
        self.map_titles = None
        self._icons_failed_at = None
        self.styles = info["styles"]
        settings.remember_server(client.server_url, username)
        settings.remember_method(client.server_url, method)
        warning = ""
        try:
            keep()
        except RuntimeError as e:
            warning = f"Signed in, but the {what} wasn't saved: {e}"
        self.changed.emit()
        self.layers_changed.emit()
        self.styles_changed.emit()
        return warning

    def try_remembered_sign_in(self):
        """Sign in silently with the saved password or API token, if there is one. Returns True on success."""
        server = settings.last_server()
        self.remembered_error = ""
        if not server:
            return False
        using_token = settings.method_for(server) == settings.API_TOKEN
        try:
            if using_token:
                token = settings.load_api_token(server)
                if not token:
                    return False
                self.sign_in_with_token(server, token, remember=True)
                return True
            username, password = settings.load_password(server)
            if not (username and password):
                return False
            self.sign_in(server, username, password, remember=True)
            return True
        except GraphError as e:
            saved = "API token" if using_token else "password"
            self.remembered_error = f"Couldn't sign you in with your saved {saved}: {e}"
            return False

    def sign_out(self, forget=False):
        self.drop_temporary_logins()
        if forget and self.client:
            settings.forget_password(self.client.server_url)
            settings.forget_api_token(self.client.server_url)
            settings.remove_token_wms_authcfgs(self.client.server_url)
        self._remembered = False
        self.client, self.styles, self._azure_files, self._stores_icons = None, [], None, None
        self._replace_layers([], emit=False)
        self.map_titles = None
        self._icons_failed_at = None
        self.changed.emit()
        self.layers_changed.emit()
        self.styles_changed.emit()

    def refresh_layers(self):
        if not self.client:
            return
        # Lists read in the background before now are older than what this read (or the change
        # that came before it: a publish, an unpublish) knows, even when this read fails.
        self.layers_version += 1
        with busy():
            layers = self.client.layers()
        self._replace_layers(layers)

    def refresh_styles(self):
        """Read the workspace's styles again; styles_changed only when the list changed."""
        if not self.client:
            return
        with busy():
            styles = self.client.workspace_info()["styles"]
        if styles != self.styles:
            self.styles = styles
            self.styles_changed.emit()

    def set_layers(self, client, layers, version):
        """Take a layer list read in the background, started when the list was at `version`."""
        if self.is_current(client, version):
            self._replace_layers(layers)

    def is_current(self, client, version):
        """Whether a background read started at `version` with `client` is still the newest: not
        when the user signed out or switched, or the list was read again since (Refresh, a publish,
        an unpublish), even if that read failed."""
        return client is self.client and version == self.layers_version

    def _replace_layers(self, layers, emit=True):
        """The one place the layer list changes: every change outdates the reads still running."""
        self.layers = layers
        self.layers_version += 1
        if emit:
            self.layers_changed.emit()

    def azure_files(self):
        """Graph's Azure container listing, fetched once per sign-in ([] when unavailable)."""
        if self.client is None:
            return []
        if self._azure_files is None:
            try:
                with busy():
                    self._azure_files = self.client.azure_files()
            except GraphError:
                return []
        return self._azure_files

    def wms_authcfg(self, create=True):
        """The password manager login for Graph's map service (WMS), which QGIS layers added from it
        keep. With an API token, the token itself, so the map sees what this session publishes: kept
        with the token when it's remembered (settings.token_wms_authcfg), else made for this QGIS
        session only and removed at sign-out or when QGIS quits. With a password, the saved WMS token,
        since Graph's sign-in token can't read the map. "" when there's none (create=False: only look,
        don't make one)."""
        if self.client is None:
            return ""
        server, token = self.client.server_url, self.client.api_token
        if not self.client.uses_api_token:
            return settings.wms_authcfg(server)
        if self._remembered:
            return settings.token_wms_authcfg(server, token, create)
        cfg_id = self._temporary_wms.get((server, token), "")
        if cfg_id and not settings.config_exists(cfg_id):
            # Removed meanwhile (Forget in another QGIS, or by hand): a layer added with it wouldn't draw.
            del self._temporary_wms[(server, token)]
            settings.remove_temporary_wms_authcfgs(server, [cfg_id])
            cfg_id = ""
        if not cfg_id and create:
            cfg_id = settings.temporary_token_wms_authcfg(server, token)
            self._temporary_wms[(server, token)] = cfg_id
        return cfg_id

    def map_logins(self):
        """The logins to try on Graph's map, in order (wms.map_logins): the API token, then the WMS
        token saved for this server. Read on the main thread: the password manager may ask for its
        master password. Raises RuntimeError when the password manager can't be read."""
        if self.client is None:
            return []
        return wms.map_logins(self.client, settings.wms_authcfg(self.client.server_url))

    def set_map_titles(self, client, titles):
        """Keep titles read from Graph's map in the background, unless the user signed out or
        switched meanwhile. True when they were kept."""
        if client is not self.client:
            return False
        self.map_titles = titles
        return True

    def drop_temporary_logins(self):
        """Remove the session-only map logins (an API token that isn't remembered)."""
        made, self._temporary_wms = self._temporary_wms, {}
        by_server = {}
        for (server, _), cfg_id in made.items():
            by_server.setdefault(server, []).append(cfg_id)
        for server, cfg_ids in by_server.items():
            try:
                settings.remove_temporary_wms_authcfgs(server, cfg_ids)
            except Exception as e:            # QGIS is quitting: nothing more to do
                ignored("Removing this session's map logins", e)

    def stores_icons(self):
        """Whether the signed-in Graph stores SVG icons for styles, asked once per sign-in; None when
        it can't be told (signed out, or Graph didn't answer). An unanswered question is asked again
        after STORES_ICONS_RETRY_S, not on every check: the Publish tab checks the style on every edit."""
        if self.client is None:
            return None
        if self._stores_icons is None:
            if (self._icons_failed_at is not None
                    and _now() - self._icons_failed_at < STORES_ICONS_RETRY_S):
                return None
            try:
                with busy():
                    self._stores_icons = self.client.stores_icons()
            except GraphError:
                self._icons_failed_at = _now()
                return None
            self._icons_failed_at = None
        return self._stores_icons

    def layer_names(self):
        return {layer["name"] for layer in self.layers}


class busy:
    """Wait cursor for short blocking calls."""

    def __enter__(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

    def __exit__(self, *exc):
        QApplication.restoreOverrideCursor()
        return False


SESSION = None


def session():
    global SESSION
    if SESSION is None:
        SESSION = Session()
    return SESSION
