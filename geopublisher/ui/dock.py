"""The GeoPublisher panel, docked at the bottom of QGIS like Graph's GeoPublisher sheet:

  header   GeoPublisher, its subtitle and the account menu (user ▾)
  sidebar  Layers (count), Publish, Access, Styles (count)
  content  the selected tab, or the sign-in form while signed out
"""

from qgis.core import QgsApplication
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.client import GraphError
from . import brand, report
from .add_to_map import ask_for_token
from .session import session
from .signin_form import SignInForm
from .style import muted_label

TITLE = "GeoPublisher"
SUBTITLE = "Publish raster and vector layers, and manage styles, access, and availability."

# Graph's sheet header: white text on navy, in light and dark themes alike.
HEADER_BACKGROUND = "#0c1d3a"
HEADER_TEXT = "#ffffff"
HEADER_MUTED = "#c3cee0"

# Sidebar tabs, in Graph's order: key, label, QGIS theme icon.
TABS = (
    ("layers", "Layers", "/mIconLayerTree.svg"),
    ("publish", "Publish", "/mActionSharingExport.svg"),
    ("access", "Access", "/locked.svg"),
    ("styles", "Styles", "/propertyicons/symbology.svg"),
)
SIDEBAR_WIDTH = 180


class _TabItem(QWidget):
    """A sidebar entry: icon, label and a right-aligned count (Layers 12, Styles 13)."""

    def __init__(self, icon, text):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        mark = QLabel()
        mark.setPixmap(QgsApplication.getThemeIcon(icon).pixmap(16, 16))
        self.count = muted_label()
        self.count.setWordWrap(False)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(8)
        row.addWidget(mark)
        row.addWidget(QLabel(text), 1)
        row.addWidget(self.count)


class GeoPublisherDock(QgsDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__(TITLE, parent)
        self.iface = iface
        self.setObjectName("GeoPublisherDock")
        self.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self._pages = {}          # tab key -> the tab's widget, built once signed in
        self._items = {}          # tab key -> sidebar entry
        self._publish_next = None  # (layer,) to open in Publish once signed in

        self.signin = SignInForm()
        self.signin.signed_in.connect(self._signed_in)
        signin_page = QWidget()
        signin_row = QHBoxLayout(signin_page)
        signin_row.addStretch(1)
        signin_column = QVBoxLayout()
        signin_column.addStretch(1)
        signin_column.addWidget(self.signin)
        signin_column.addStretch(2)
        self.signin.setFixedWidth(440)
        signin_row.addLayout(signin_column)
        signin_row.addStretch(1)

        self.body = QStackedWidget()
        self.body.addWidget(signin_page)
        self.body.addWidget(self._build_workspace())

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_header())
        layout.addWidget(self.body, 1)
        self.setWidget(root)

        session().changed.connect(self._on_session_changed)
        session().layers_changed.connect(self._update_counts)
        session().styles_changed.connect(self._update_counts)
        self.visibilityChanged.connect(lambda _visible: self._update_refresh())
        self._on_session_changed()

    # ── header: GeoPublisher + account ──────────────────────────────────────

    def _build_header(self):
        header = QFrame()
        header.setObjectName("geopublisherHeader")
        header.setStyleSheet(
            f"QFrame#geopublisherHeader {{ background: {HEADER_BACKGROUND}; }}"
            f"QFrame#geopublisherHeader QLabel {{ color: {HEADER_TEXT}; }}"
            f"QFrame#geopublisherHeader QLabel#subtitle {{ color: {HEADER_MUTED}; }}"
            f"QFrame#geopublisherHeader QToolButton {{ color: {HEADER_TEXT}; border: none; padding: 2px 6px; }}"
            "QFrame#geopublisherHeader QToolButton::menu-indicator { image: none; width: 0px; }")
        mark = QLabel()
        mark.setPixmap(brand.graph_mark(22, HEADER_TEXT))
        title = QLabel(TITLE)
        font = title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        title.setFont(font)
        subtitle = QLabel(SUBTITLE)
        subtitle.setObjectName("subtitle")
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(title)
        titles.addWidget(subtitle)

        self.account = QToolButton()
        self.account.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.account.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.account_menu = QMenu(self)
        self.workspace_action = self.account_menu.addAction("")
        self.server_action = self.account_menu.addAction("")
        for info in (self.workspace_action, self.server_action):
            info.setEnabled(False)
        self.account_menu.addSeparator()
        self.account_menu.addAction("Switch server…", self._switch_server)
        # With an API token, the map uses the token; this one only when the map refuses the token.
        self.wms_token_action = self.account_menu.addAction("Change WMS token…", self._change_wms_token)
        self.account_menu.addSeparator()
        self.account_menu.addAction("Report an issue…", lambda: report.send(self, *report.build(session())))
        self.account_menu.addAction(f"About {brand.PRODUCT}…", self._about)
        self.account_menu.addSeparator()
        self.account_menu.addAction("Sign out", lambda: session().sign_out(forget=False))
        # Also removes the saved password or token and the map logins kept for API tokens.
        self.forget_action = self.account_menu.addAction("Sign out and forget", lambda: session().sign_out(forget=True))
        self.account.setMenu(self.account_menu)

        row = QHBoxLayout(header)
        row.setContentsMargins(14, 10, 10, 10)
        row.setSpacing(10)
        row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(titles, 1)
        row.addWidget(self.account, 0, Qt.AlignmentFlag.AlignTop)
        return header

    # ── sidebar + content ───────────────────────────────────────────────────

    def _build_workspace(self):
        self.sidebar = QListWidget()
        self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Graph's selected tab: light accent background with an accent border.
        accent = QColor(brand.accent())
        self.sidebar.setStyleSheet(
            "QListWidget { background: palette(window); padding: 6px; }"
            "QListWidget::item { border: 1px solid transparent; border-radius: 4px; margin-bottom: 2px; }"
            f"QListWidget::item:selected {{ border-color: {accent.name()};"
            f" background: rgba({accent.red()}, {accent.green()}, {accent.blue()}, 30); }}"
            "QListWidget::item:hover:!selected { background: palette(base); }")
        self.content = QStackedWidget()
        for key, text, icon in TABS:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setSizeHint(QSize(SIDEBAR_WIDTH - 12, 32))
            entry = _TabItem(icon, text)
            self.sidebar.addItem(item)
            self.sidebar.setItemWidget(item, entry)
            self._items[key] = entry
            holder = QWidget()
            QVBoxLayout(holder).setContentsMargins(12, 10, 12, 10)
            self.content.addWidget(holder)
        self.sidebar.currentRowChanged.connect(self._on_tab_changed)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFrameShadow(QFrame.Shadow.Sunken)
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.sidebar)
        row.addWidget(divider)
        row.addWidget(self.content, 1)
        return page

    def current_tab(self):
        row = self.sidebar.currentRow()
        return TABS[row][0] if row >= 0 else ""

    def show_tab(self, key):
        self.sidebar.setCurrentRow([k for k, _, _ in TABS].index(key))

    def _on_tab_changed(self, row):
        if row < 0:
            return
        self._ensure_page(TABS[row][0])
        self.content.setCurrentIndex(row)
        self._update_refresh()
        self._catch_up(TABS[row][0])

    @staticmethod
    def _catch_up(key):
        """Lists that change in Graph's web app too: read them again when a tab that shows them
        opens (the Layers tab refreshes itself while on screen)."""
        if not session().signed_in:
            return
        try:
            if key in ("publish", "styles"):
                session().refresh_styles()
            elif key == "access":
                session().refresh_layers()
        except GraphError:
            pass                # the tab shows what it has; the next switch tries again

    def _ensure_page(self, key):
        """Build a tab the first time it's shown after signing in."""
        if key in self._pages or not session().signed_in:
            return self._pages.get(key)
        page = self._make_page(key)
        holder = self.content.widget([k for k, _, _ in TABS].index(key))
        holder.layout().addWidget(page)
        self._pages[key] = page
        return page

    def _make_page(self, key):
        if key == "layers":
            from .layers_tab import LayersTab
            return LayersTab()
        if key == "publish":
            from .publish_tab import PublishTab
            page = PublishTab(self.iface)
            page.view_status.connect(self._view_status)
            scroll = QScrollArea()        # the dock can be short; the form scrolls instead of clipping
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(page)
            scroll.publish = page
            return scroll
        if key == "access":
            from .access_tab import AccessTab
            return AccessTab()
        from .styles_tab import StylesTab
        return StylesTab()

    def _view_status(self, name):
        self.show_tab("layers")
        self._pages["layers"].select(name)

    def publish_page(self):
        page = self._ensure_page("publish")
        return page.publish if page is not None else None

    def _clear_pages(self):
        """Signed out: drop the tabs, so the next account starts from fresh ones."""
        for key, page in self._pages.items():
            if key in ("layers", "access", "styles"):
                page.detach()
            elif key == "publish":
                page.publish.detach()
            page.setParent(None)
            page.deleteLater()
        self._pages = {}

    def _update_refresh(self):
        """The Layers tab refreshes only while it is on screen."""
        layers = self._pages.get("layers")
        if layers is not None:
            layers.set_active(self.isVisible() and self.current_tab() == "layers")

    def _update_counts(self):
        s = session()
        self._items["layers"].count.setText(str(len(s.layers)) if s.signed_in else "")
        self._items["styles"].count.setText(str(len(s.styles)) if s.signed_in else "")

    # ── session ─────────────────────────────────────────────────────────────

    def sign_in(self):
        """Use the saved password or token when there is one; otherwise the sign-in form is
        showing, with Graph's answer when the saved one was refused."""
        if session().signed_in or session().try_remembered_sign_in():
            return True
        if session().remembered_error:
            self.signin.show_error(session().remembered_error)
        return False

    def open_publish(self, layer=None):
        """Go to Publish with `layer` selected, right away or once signed in."""
        self._publish_next = (layer,)
        if self.sign_in() and self._publish_next is not None:
            self._show_publish()

    def _show_publish(self):
        (layer,), self._publish_next = self._publish_next, None
        self.show_tab("publish")
        publish = self.publish_page()
        if publish.stack.currentIndex() == 0:     # not while a publish is showing its progress
            publish.select_layer(layer or publish.layer.currentLayer())

    def _signed_in(self, warning):
        if warning:
            self.iface.messageBar().pushWarning(brand.PRODUCT, warning)

    def _on_session_changed(self):
        s = session()
        if s.signed_in:
            self.account.setText(f"{s.client.username}  ▾")
            self.account.setToolTip("Signed in with an API token" if s.client.uses_api_token
                                    else f"Signed in as {s.client.username}")
            self.workspace_action.setText(f"Workspace: {s.client.workspace}")
            self.server_action.setText(f"Server: {s.client.server_url.split('://', 1)[-1]}")
            self.account.show()
            self.body.setCurrentIndex(1)
            # As in Graph, Access is only offered to those who can change it.
            access = [k for k, _, _ in TABS].index("access")
            self.sidebar.item(access).setHidden(not s.client.can_manage_access)
            if self._publish_next is not None:
                self._show_publish()
            elif self.sidebar.currentRow() < 0 or self.sidebar.item(self.sidebar.currentRow()).isHidden():
                self.show_tab("layers")
            else:
                self._on_tab_changed(self.sidebar.currentRow())
        else:
            self.account.hide()
            self._clear_pages()
            self.signin.reset()
            self.body.setCurrentIndex(0)
        self._update_counts()

    def _switch_server(self):
        session().sign_out(forget=False)
        self.signin.server.setFocus()

    def _change_wms_token(self):
        if session().signed_in and ask_for_token(self, session().client.server_url):
            self.iface.messageBar().pushInfo(brand.PRODUCT, "WMS token saved.")

    def _about(self):
        from .about_dialog import AboutDialog
        AboutDialog(self).exec()

    def detach(self):
        """Stop following the session, before the dock is deleted."""
        self._clear_pages()
        session().changed.disconnect(self._on_session_changed)
        session().layers_changed.disconnect(self._update_counts)
        session().styles_changed.disconnect(self._update_counts)
