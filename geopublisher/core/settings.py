"""Remembered servers and credentials.

Plain settings (QgsSettings) keep only the server URL, the username, how the user signs in and
the ids of QgsAuthManager configs. Passwords and API and WMS tokens live in the QGIS password
manager.
"""

import hashlib
import json
import os
import sys
import uuid

from qgis.core import QgsApplication, QgsAuthMethodConfig, QgsSettings
from qgis.PyQt.QtCore import QCoreApplication

from .publish_log import ignored

_PREFIX = "geopublisher/v1/"
# The package folder up to version 1.5, which is also the plugin's id in QGIS: settings saved under
# it are copied once (migrate_from_old_name), and a copy of the old plugin still installed is
# pointed out at start. The only place the old name is written.
OLD_NAME = "graph_publisher"


def _settings():
    return QgsSettings()


def migrate_from_old_name():
    """Copy the settings saved under the old name (OLD_NAME), once: every key not already saved
    under the new name, so what was set since is kept. The old keys stay, for the old plugin while
    it's still installed. Saved logins stay where they are, in the QGIS password manager: the copied
    settings hold their ids. The session-only map logins stay the old plugin's: its run may still be
    going, and this plugin would remove them as left behind."""
    s = _settings()
    marker = _PREFIX + "migrated_from_old_name"
    if s.value(marker, False, type=bool):
        return
    old = OLD_NAME + "/v1/"
    for key in [k for k in s.allKeys() if k.startswith(old) and not k.endswith("/temporary_wms_authcfgs")]:
        new = _PREFIX + key[len(old):]
        if not s.contains(new):
            s.setValue(new, s.value(key))
    s.setValue(marker, True)


def last_server():
    """The server signed in to last; "" before the first sign-in (no server is assumed)."""
    return _settings().value(_PREFIX + "last_server", "", type=str) or ""


def servers():
    saved = _settings().value(_PREFIX + "servers", [], type=list) or []
    return [s for s in saved if s]


def _server_key(server, name):
    safe = server.replace("://", "_").replace("/", "_").replace(":", "_")
    return f"{_PREFIX}server/{safe}/{name}"


def remember_server(server, username):
    s = _settings()
    s.setValue(_PREFIX + "last_server", server)
    known = [x for x in servers() if x != server]
    s.setValue(_PREFIX + "servers", [server] + known)
    s.setValue(_server_key(server, "username"), username)


def username_for(server):
    return _settings().value(_server_key(server, "username"), "", type=str)


PASSWORD, API_TOKEN = "password", "token"


def remember_method(server, method):
    _settings().setValue(_server_key(server, "method"), method)


def method_for(server):
    """How the user last signed in to this server: PASSWORD or API_TOKEN. API_TOKEN for a server
    not used yet: it's the main way to sign in (one token also reads Graph's map).

    Versions up to 1.5 only signed in with a password and didn't store the method: a server with
    a saved password or a username from them is PASSWORD, so the saved password still signs in."""
    s = _settings()
    method = s.value(_server_key(server, "method"), "", type=str)
    if method in (PASSWORD, API_TOKEN):
        return method
    if s.value(_server_key(server, "authcfg"), "", type=str) or s.value(_server_key(server, "username"), "", type=str):
        return PASSWORD
    return API_TOKEN


# ── QgsAuthManager helpers ──────────────────────────────────────────────────

def _store_config(cfg):
    """storeAuthenticationConfig returns bool in some QGIS versions and (bool, cfg) in others."""
    result = QgsApplication.authManager().storeAuthenticationConfig(cfg, True)
    if isinstance(result, tuple):
        ok, stored = result[0], result[-1]
        return ok, (stored.id() if hasattr(stored, "id") else cfg.id())
    return bool(result), cfg.id()


def _load_config(cfg_id):
    if not cfg_id:
        return None
    cfg = QgsAuthMethodConfig()
    result = QgsApplication.authManager().loadAuthenticationConfig(cfg_id, cfg, True)
    if isinstance(result, tuple):
        ok, cfg = result[0], result[-1]
    else:
        ok = result
    return cfg if ok and cfg.isValid() else None


def _save(server, slot, method, name, values):
    cfg = _load_config(_settings().value(_server_key(server, slot), "", type=str))
    if cfg is None or cfg.method() != method:
        cfg = QgsAuthMethodConfig(method)
    cfg.setName(name)
    cfg.setUri(server)
    cfg.setConfigMap(values)
    ok, cfg_id = _store_config(cfg)
    if not ok or not cfg_id:
        raise RuntimeError("QGIS could not save to its password manager (is the master password set?).")
    _settings().setValue(_server_key(server, slot), cfg_id)
    return cfg_id


def save_password(server, username, password):
    _save(server, "authcfg", "Basic", f"GeoPublisher · {username} @ {server}",
          {"username": username, "password": password})


def load_password(server):
    cfg = _load_config(_settings().value(_server_key(server, "authcfg"), "", type=str))
    if cfg is None:
        return "", ""
    return cfg.config("username"), cfg.config("password")


def forget_password(server):
    cfg_id = _settings().value(_server_key(server, "authcfg"), "", type=str)
    if cfg_id:
        QgsApplication.authManager().removeAuthenticationConfig(cfg_id)
    _settings().remove(_server_key(server, "authcfg"))


def save_api_token(server, token):
    """The API token used to sign in, as an 'API Header' config (Graph wants it bare)."""
    return _save(server, "token_authcfg", "APIHeader", f"GeoPublisher API token @ {server}", {"Authorization": token})


def load_api_token(server):
    cfg = _load_config(_settings().value(_server_key(server, "token_authcfg"), "", type=str))
    return cfg.config("Authorization") if cfg is not None else ""


def forget_api_token(server):
    cfg_id = _settings().value(_server_key(server, "token_authcfg"), "", type=str)
    if cfg_id:
        QgsApplication.authManager().removeAuthenticationConfig(cfg_id)
    _settings().remove(_server_key(server, "token_authcfg"))


def save_wms_token(server, token):
    """Store the Graph WMS token as an 'API Header' config so WMS layers can use authcfg=<id>."""
    return _save(server, "wms_authcfg", "APIHeader", f"GeoPublisher WMS @ {server}", {"Authorization": token})


def _token_slot(token):
    return "wms_token_" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def token_wms_authcfg(server, token, create=True):
    """The login Graph's map service (WMS) uses in a session signed in with a remembered API token:
    the token itself, so the map sees the layers the token owns. One config per token, never the
    sign-in one and never the saved WMS token: QGIS layers keep the config they were added with, so
    updating a shared one would switch every earlier layer to the new token. Only the token's
    fingerprint is kept in the plain settings. "" when it doesn't exist and create is False."""
    slot = _token_slot(token)
    cfg_id = _settings().value(_server_key(server, slot), "", type=str)
    if _load_config(cfg_id) is not None or not create:
        return cfg_id if _load_config(cfg_id) is not None else ""
    return _save(server, slot, "APIHeader", f"GeoPublisher WMS (API token …{token[-4:]}) @ {server}",
                 {"Authorization": token})


def config_exists(cfg_id):
    """Whether the password manager still has this config."""
    return bool(cfg_id) and _load_config(cfg_id) is not None


def _temporary_key(server):
    return _server_key(server, "temporary_wms_authcfgs")


def _temporary_entries(server):
    """[(config id, QGIS process id or None, QGIS run id or None)] of the session-only map logins
    listed for this server. Each is listed as "id@pid@run"; "id@pid" and a bare id are from
    development builds."""
    out = []
    for entry in _settings().value(_temporary_key(server), [], type=list) or []:
        cfg_id, _, rest = str(entry or "").partition("@")
        pid, _, run = rest.partition("@")
        if cfg_id:
            out.append((cfg_id, int(pid) if pid.isdigit() else None, run or None))
    return out


def _set_temporary_entries(server, entries):
    if entries:
        _settings().setValue(_temporary_key(server),
                             ["@".join(str(part) for part in entry if part) if entry[1] else entry[0]
                              for entry in entries])
    else:
        _settings().remove(_temporary_key(server))


_RUN_PROPERTY = "geopublisher_run"
_run_fallback = []


def run_id():
    """An id for this run of QGIS: the same while QGIS runs, even when the plugin is reloaded (an
    update in the Plugin Manager), and new at each start, also where every run gets the same process
    id (Flatpak). Kept on the QGIS application object, which outlives the plugin's modules."""
    app = QCoreApplication.instance()
    if app is None:
        if not _run_fallback:
            _run_fallback.append(uuid.uuid4().hex[:12])
        return _run_fallback[0]
    run = app.property(_RUN_PROPERTY)
    if not run:
        run = uuid.uuid4().hex[:12]
        app.setProperty(_RUN_PROPERTY, run)
    return str(run)


def _left_behind(pid, run):
    """Whether a session-only login was left by a QGIS that's no longer running: not this run's, and
    its process is gone, or it's this process id from an earlier run (a crash, or Flatpak, where
    each run gets the same id). One made by another QGIS still running is kept: its layers use it."""
    if run == run_id():
        return False
    if pid is None or pid == os.getpid():
        return True
    return not _process_alive(pid)


def _process_alive(pid):
    """Whether a process with this id is running. Errs on the side of "alive": a login is only
    removed when its QGIS is certainly gone."""
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.GetLastError() == 5                     # access denied: it exists
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259                              # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)                                           # signal 0: only checks it exists
    except ProcessLookupError:
        return False
    except OSError:
        return True                                               # e.g. another user's process
    return True


def temporary_token_wms_authcfg(server, token):
    """A map service login for an API token that isn't remembered, for this QGIS session only: QGIS
    layers need a password manager config, so one is made and listed with this QGIS's process and
    run ids. It's removed at sign-out, when QGIS quits (not when the plugin is only reloaded: the
    project's layers keep it), with Forget (remove_token_wms_authcfgs), and, if QGIS crashed, at
    the next start or sign-in (remove_orphaned_temporary_wms_authcfgs)."""
    cfg = QgsAuthMethodConfig("APIHeader")
    cfg.setName(f"GeoPublisher WMS (this session only, API token …{token[-4:]}) @ {server}")
    cfg.setUri(server)
    cfg.setConfigMap({"Authorization": token})
    ok, cfg_id = _store_config(cfg)
    if not ok or not cfg_id:
        raise RuntimeError("QGIS could not save to its password manager (is the master password set?).")
    _set_temporary_entries(server, _temporary_entries(server) + [(cfg_id, os.getpid(), run_id())])
    return cfg_id


def remove_temporary_wms_authcfgs(server, cfg_ids):
    """Remove these session-only map logins (made by temporary_token_wms_authcfg)."""
    for cfg_id in cfg_ids:
        if cfg_id:
            QgsApplication.authManager().removeAuthenticationConfig(cfg_id)
    _set_temporary_entries(server, [e for e in _temporary_entries(server) if e[0] not in cfg_ids])


def remove_orphaned_temporary_wms_authcfgs(server_list=None):
    """Remove session-only map logins left by a QGIS that didn't quit cleanly (a crash): see
    _left_behind. Those of this run and of another QGIS still running are kept."""
    for server in server_list if server_list is not None else servers():
        gone = [c for c, pid, run in _temporary_entries(server) if _left_behind(pid, run)]
        if gone:
            remove_temporary_wms_authcfgs(server, gone)


def remove_run_temporary_wms_authcfgs():
    """Remove this run's session-only map logins, on every server: QGIS is quitting."""
    for server in servers():
        mine = [c for c, _, run in _temporary_entries(server) if run == run_id()]
        if mine:
            remove_temporary_wms_authcfgs(server, mine)


def remove_temporary_wms_authcfgs_on_quit():
    """Remove this run's session-only map logins when QGIS quits. Hooked once per run, so reloading
    the plugin (an update) doesn't hook it twice, and the logins outlive the reload: the project's
    Graph layers keep drawing until QGIS quits."""
    app = QCoreApplication.instance()
    if app is None or app.property(_RUN_PROPERTY + "_quit_hook"):
        return
    app.setProperty(_RUN_PROPERTY + "_quit_hook", True)
    app.aboutToQuit.connect(_on_quit)


def _on_quit():
    try:
        remove_run_temporary_wms_authcfgs()
    except Exception as e:                             # QGIS is quitting: nothing more to do
        ignored("Removing this session's map logins", e)


def remove_remembered_token_wms_authcfgs(server, keep_token=None):
    """Remove the map service logins kept for remembered API tokens on this server, except the one
    for keep_token: a token that is no longer remembered (signed in again without Remember me, or
    replaced by another token) doesn't stay in the password manager. Layers added with it stop
    drawing, as with a session-only login."""
    s = _settings()
    group = _server_key(server, "").rstrip("/")
    s.beginGroup(group)
    slots = [key for key in s.childKeys() if key.startswith("wms_token_")]
    s.endGroup()
    keep = _token_slot(keep_token) if keep_token else ""
    for slot in slots:
        if slot == keep:
            continue
        cfg_id = s.value(_server_key(server, slot), "", type=str)
        if cfg_id:
            QgsApplication.authManager().removeAuthenticationConfig(cfg_id)
        s.remove(_server_key(server, slot))


def remove_token_wms_authcfgs(server):
    """Remove the map service logins made for API tokens on this server: one per remembered token,
    this run's session-only ones, and those left by a QGIS that didn't quit cleanly. Another QGIS
    still running keeps its own session-only logins: its layers use them. The saved WMS token stays."""
    remove_remembered_token_wms_authcfgs(server)
    remove_temporary_wms_authcfgs(server, [c for c, pid, run in _temporary_entries(server)
                                           if run == run_id() or _left_behind(pid, run)])


def wms_authcfg(server):
    cfg_id = _settings().value(_server_key(server, "wms_authcfg"), "", type=str)
    return cfg_id if _load_config(cfg_id) is not None else ""


# ── titles of layers published from this plugin (Graph's layer list has none) ──

def _titles_key(server):
    return _server_key(server, "titles")


def remembered_titles(server):
    try:
        return json.loads(_settings().value(_titles_key(server), "{}", type=str) or "{}")
    except ValueError:
        return {}


def remember_title(server, name, title):
    titles = remembered_titles(server)
    if title:
        titles[name] = title
    else:
        titles.pop(name, None)
    _settings().setValue(_titles_key(server), json.dumps(titles))


# ── the folder SLD files were last opened from (Styles tab, Open File…) ──

def sld_folder():
    return _settings().value(_PREFIX + "sld_folder", "", type=str) or ""


def remember_sld_folder(folder):
    _settings().setValue(_PREFIX + "sld_folder", folder)
