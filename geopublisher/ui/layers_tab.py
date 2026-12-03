"""The dock's Layers tab: Graph's Published Layers list (search, status and availability chips,
status sort, Refresh) with the Layer Status pane next to it. Like Graph's web app, the list
refreshes every 10 s while the tab is on screen, in a hidden background task so QGIS never
waits on it."""

from qgis.core import QgsApplication, QgsProject, QgsTask
from qgis.PyQt.QtCore import QLocale, Qt, QTime, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import settings, wms
from ..core.client import GraphError
from ..core.rules import STATUSES
from .add_to_map import add_to_map, map_layers_showing
from .layer_details import LayerDetails
from .session import busy, session
from .style import (
    chip_style,
    color,
    dot_icon,
    error_label,
    muted_label,
    section_label,
    status_color,
)

HEARTBEAT_MS = 10_000          # Graph's web app refreshes its layer list every 10 s

COLUMNS = ("Title", "Name", "Type", "Status")
STATUS_COLUMN = COLUMNS.index("Status")

# Chip filters, as in Graph: one at a time, clicking the active chip clears it.
FILTERS = tuple(f"status:{s}" for s in STATUSES) + ("availability:Available", "availability:Unavailable")


def _available(layer):
    return layer.get("enabled") is not False


def _matches_filter(layer, key):
    facet, value = key.split(":", 1)
    if facet == "status":
        return layer["status"] == value
    return ("Available" if _available(layer) else "Unavailable") == value


class LayersRefreshTask(QgsTask):
    """Fetch the layer list off the main thread; hidden from QGIS's task list."""

    def __init__(self, client, version, on_done):
        super().__init__("Refresh layers", QgsTask.Flag.Hidden)
        self.client, self.version, self.on_done = client, version, on_done   # version: the list it replaces
        self.layers, self.error = None, ""

    def run(self):
        try:
            self.layers = self.client.layers()
            return True
        except GraphError as e:
            self.error = str(e)
            return False

    def finished(self, ok):
        self.on_done(self)


class MapTitlesTask(QgsTask):
    """Read the layers' titles from Graph's map service off the main thread (its GetCapabilities can
    take up to a minute), with the logins wms.map_logins gives, in order; hidden from QGIS's task
    list."""

    def __init__(self, client, logins, on_done):
        super().__init__("Read layer titles", QgsTask.Flag.Hidden)
        self.client, self.logins, self.on_done = client, logins, on_done
        self.titles = {}

    def run(self):
        client = self.client
        _, found = wms.first_accepted(self.logins, lambda login: wms.read_titles(
            client.server_url, client.workspace, login.authcfg, headers=login.headers))
        self.titles = found.titles if found is not None else {}
        return True

    def finished(self, ok):
        self.on_done(self)


class LayersTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._filter = None
        self._status_ascending = True     # Ready first
        self._rows = []                   # layer dicts in table order

        # ── header: heading + summary, search, refresh ──
        heading = QLabel("Published Layers")
        heading.setStyleSheet("font-weight: 600;")
        self.summary = muted_label()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(heading)
        titles.addWidget(self.summary)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search layers by name or title")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(240)
        self.search.textChanged.connect(lambda _text: self._fill())

        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self._refresh)
        self.updated = muted_label()
        self.updated.setAlignment(Qt.AlignmentFlag.AlignRight)
        refresh = QVBoxLayout()
        refresh.setSpacing(2)
        refresh.addWidget(self.refresh_button)
        refresh.addWidget(self.updated)

        header = QHBoxLayout()
        header.addLayout(titles, 1)
        header.addWidget(self.search, 0, Qt.AlignmentFlag.AlignTop)
        header.addLayout(refresh)

        # ── chips: Status (Ready / Pending / Failed / Unknown) | Availability ──
        self.chips = {}
        chips = QHBoxLayout()
        chips.setSpacing(6)
        chips.addWidget(section_label("Status"))
        for key in FILTERS:
            if key == "availability:Available":
                bar = QFrame()
                bar.setFrameShape(QFrame.Shape.VLine)
                chips.addSpacing(6)
                chips.addWidget(bar)
                chips.addSpacing(6)
                chips.addWidget(section_label("Availability"))
            chip = QToolButton()
            chip.setCheckable(True)
            chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            chip.setIcon(dot_icon(status_color(key.split(":", 1)[1])))
            chip.setStyleSheet(chip_style())
            chip.clicked.connect(lambda _checked, k=key: self._toggle_filter(k))
            self.chips[key] = chip
            chips.addWidget(chip)
        self.clear_filter_button = QToolButton()
        self.clear_filter_button.setText("✕ Clear Filter")
        self.clear_filter_button.setAutoRaise(True)
        self.clear_filter_button.clicked.connect(lambda: self._toggle_filter(None))
        chips.addWidget(self.clear_filter_button)
        chips.addStretch(1)
        self.chips_row = QWidget()
        self.chips_row.setLayout(chips)
        chips.setContentsMargins(0, 0, 0, 0)

        # ── list, or an empty state ──
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(COLUMNS)):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().sectionClicked.connect(self._header_clicked)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self._add_to_map())

        self.empty_text = muted_label()
        self.empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reset_button = QPushButton()
        self.reset_button.clicked.connect(self._reset_view)
        empty = QVBoxLayout()
        empty.addStretch(1)
        empty.addWidget(self.empty_text)
        empty.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignCenter)
        empty.addStretch(1)
        empty_page = QWidget()
        empty_page.setLayout(empty)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        self.stack.addWidget(empty_page)

        self.error = error_label()
        self._refresh_failed = False                # the error line shows a failed Refresh

        self.details = LayerDetails()
        self.details.setFixedWidth(340)
        self.details.unpublish_requested.connect(self._unpublish)

        self.add_button = QPushButton("Add to map")
        self.add_button.setToolTip("Add the selected layer to the QGIS map, from the map service")
        self.add_button.clicked.connect(self._add_to_map)
        footer = QHBoxLayout()
        footer.addWidget(self.error, 1)
        footer.addStretch(0)
        footer.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)

        catalogue = QVBoxLayout()
        catalogue.setContentsMargins(0, 0, 0, 0)
        catalogue.addLayout(header)
        catalogue.addWidget(self.chips_row)
        catalogue.addWidget(self.stack, 1)
        catalogue.addLayout(footer)
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFrameShadow(QFrame.Shadow.Sunken)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(catalogue, 1)
        layout.addWidget(divider)
        layout.addWidget(self.details)

        self._titles_task = None          # reading titles from Graph's map, in the background
        self._detached = False
        session().layers_changed.connect(self._layers_changed)
        self._layers_changed()

        self._heartbeat_task = None
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(HEARTBEAT_MS)
        self.heartbeat.timeout.connect(self._heartbeat)

    def detach(self):
        """Stop refreshing and following the session, before the tab is deleted."""
        self._detached = True
        self.heartbeat.stop()
        session().layers_changed.disconnect(self._layers_changed)

    def set_active(self, active):
        """Refresh every 10 s only while the tab is on screen, as Graph does while its panel is open.
        The titles from Graph's map are read the first time it's shown after signing in."""
        if active:
            self._load_titles()
        if active and not self.heartbeat.isActive():
            self.heartbeat.start()
        elif not active:
            self.heartbeat.stop()

    def _heartbeat(self):
        """Refresh in the background; skipped while the previous refresh is still running."""
        client = session().client
        if client is None or self._heartbeat_task is not None:
            return
        self._heartbeat_task = LayersRefreshTask(client, session().layers_version, self._heartbeat_done)
        self.updated.setText("Syncing…")
        self.updated.setToolTip("")
        QgsApplication.taskManager().addTask(self._heartbeat_task)

    def _heartbeat_done(self, task):
        try:
            self._heartbeat_task = None
            if not self.heartbeat.isActive():      # hidden or signed out meanwhile
                return
        except RuntimeError:                       # the tab was deleted meanwhile
            return
        if not session().is_current(task.client, task.version):
            self.updated.setText(self._updated)    # the list was read since: this answer is older
            self.updated.setToolTip(self._updated_tip)
            return
        if task.layers is None:
            now = QLocale().toString(QTime.currentTime(), "HH:mm:ss")
            self.updated.setText(f"Couldn't refresh at {now}")
            self.updated.setToolTip(task.error)
            return
        session().set_layers(task.client, task.layers, task.version)

    def _load_titles(self, again=False):
        """Read the titles from Graph's map service in the background: once per sign-in (kept in the
        session), and again on Refresh. Graph's layer list has none. Never on the main thread: the
        map service can take up to a minute to answer, or not answer at all."""
        client = session().client
        if client is None or self._titles_task is not None:
            return
        if session().map_titles is not None and not again:
            return
        try:
            logins = session().map_logins()
        except RuntimeError:                       # the password manager is locked: no titles
            logins = []
        if not logins:
            session().set_map_titles(client, {})
            return
        self._titles_task = MapTitlesTask(client, logins, self._titles_done)
        QgsApplication.taskManager().addTask(self._titles_task)

    def _titles_done(self, task):
        """The titles are kept for the sign-in they were read for, even when this tab went away
        meanwhile; the list is redrawn only while the tab is still in use."""
        self._titles_task = None
        if session().set_map_titles(task.client, task.titles) and not self._detached:
            try:
                self._fill()
            except RuntimeError:                   # the tab was deleted meanwhile
                pass

    @property
    def _wms_titles(self):
        return session().map_titles or {}

    def _titles(self):
        """Layer name -> title, from the map service or else remembered from publishing; read once
        per redraw (the remembered ones come from the settings)."""
        client = session().client
        remembered = settings.remembered_titles(client.server_url) if client else {}
        return {**remembered, **{name: title for name, title in self._wms_titles.items() if title}}

    def _title(self, name, titles=None):
        return (self._titles() if titles is None else titles).get(name) or name

    # ── list ────────────────────────────────────────────────────────────────

    def _layers_changed(self):
        if self._refresh_failed:                   # the list was read since
            self._refresh_failed = False
            self.error.hide()
        self._updated = "Updated " + QLocale().toString(QTime.currentTime(), "HH:mm:ss")
        self._updated_tip = "Refreshes every 10 seconds while this tab is open."
        self.updated.setText(self._updated)
        self.updated.setToolTip(self._updated_tip)
        self._fill()

    def _visible(self, titles):
        term = self.search.text().strip().lower()

        def title(layer):
            return self._title(layer["name"], titles).lower()
        layers = [layer for layer in session().layers
                  if not term or term in layer["name"].lower() or term in title(layer)]
        if self._filter:
            layers = [layer for layer in layers if _matches_filter(layer, self._filter)]
        rank = STATUSES.index if self._status_ascending else (lambda s: -STATUSES.index(s))
        return sorted(layers, key=lambda layer: (rank(layer["status"]), title(layer)))

    def _fill(self):
        selected = self._selected_layer()
        layers = session().layers
        titles = self._titles()
        self._rows = self._visible(titles)

        counts = {key: sum(_matches_filter(layer, key) for layer in layers) for key in FILTERS}
        for key, chip in self.chips.items():
            chip.setText(f"{key.split(':', 1)[1]}  {counts[key]}")
            chip.setChecked(key == self._filter)
            chip.setVisible(key != "status:Unknown" or counts[key] > 0)
        self.chips_row.setVisible(bool(layers))
        self.clear_filter_button.setVisible(self._filter is not None)
        self._update_summary(len(self._rows), len(layers))

        arrow = "↑" if self._status_ascending else "↓"
        header = QTableWidgetItem(f"Status {arrow}")
        header.setToolTip("Sort by status (Ready first)" if self._status_ascending
                          else "Sort by status (Failed first)")
        self.table.setHorizontalHeaderItem(STATUS_COLUMN, header)

        # Signals off while the rows are redrawn: the pane hears once, below, that the same layer
        # is still selected, not that it was unselected and selected again (which reads it again).
        blocked = self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(len(self._rows))
        for row, layer in enumerate(self._rows):
            self._fill_row(row, layer, titles)
            if selected and layer["name"] == selected["name"]:
                self.table.selectRow(row)
        self.table.blockSignals(blocked)

        if self._rows:
            self.stack.setCurrentIndex(0)
        else:
            self._show_empty_state(bool(layers))
            self.stack.setCurrentIndex(1)
        self._selection_changed()

    def _fill_row(self, row, layer, titles):
        name = layer["name"]
        availability = "Available" if _available(layer) else "Unavailable"
        title = QTableWidgetItem(self._title(name, titles))
        title.setData(Qt.ItemDataRole.UserRole, name)
        title.setIcon(dot_icon(status_color(availability)))
        title.setToolTip("Available — served" if availability == "Available" else "Unavailable — not served")
        self.table.setItem(row, 0, title)

        qualified = QTableWidgetItem(" · ".join(p for p in (layer.get("workspace"), name) if p))
        qualified.setForeground(QColor(status_color("Unknown")))
        self.table.setItem(row, 1, qualified)
        self.table.setItem(row, 2, QTableWidgetItem(layer["type"].capitalize()))

        status = QTableWidgetItem(layer["status"])
        status.setIcon(dot_icon(status_color(layer["status"])))
        status.setForeground(QColor(status_color(layer["status"])))
        if layer["status"] == "Failed":
            status.setToolTip(layer["reason"] or "The server gave no reason.")
        self.table.setItem(row, STATUS_COLUMN, status)

    def _update_summary(self, shown, total):
        if self.search.text().strip() or self._filter:
            text = f"Showing {shown} of {total} layers"
            if self._filter:
                text += " · " + self._filter.split(":", 1)[1]
        else:
            text = "Layers published to this workspace."
        self.summary.setText(text)

    def _show_empty_state(self, has_layers):
        term = self.search.text().strip()
        label = self._filter.split(":", 1)[1] if self._filter else ""
        if not has_layers:
            self.empty_text.setText("No published layers in this workspace yet.")
            self.reset_button.hide()
            return
        if term:
            self.empty_text.setText(f"No {label} layers match “{term}”." if label else f"No layers match “{term}”.")
        else:
            self.empty_text.setText(f"No {label} layers in this workspace.")
        self.reset_button.setText("Clear Search && Filter" if term and label     # && shows a plain "&"
                                  else "Clear Search" if term else "Clear Filter")
        self.reset_button.show()

    def _toggle_filter(self, key):
        self._filter = None if key == self._filter else key
        self._fill()

    def _reset_view(self):
        self._filter = None
        self.search.clear()     # refills
        self._fill()

    def _header_clicked(self, column):
        if column == STATUS_COLUMN:
            self._status_ascending = not self._status_ascending
            self._fill()

    # ── selection and actions ───────────────────────────────────────────────

    def _selected_layer(self):
        rows = self.table.selectionModel().selectedRows()
        return self._rows[rows[0].row()] if rows and self.stack.currentIndex() == 0 else None

    def _selected(self):
        layer = self._selected_layer()
        if layer is None:
            return None
        return layer["name"], layer["type"].lower(), self._title(layer["name"])

    def _selection_changed(self):
        layer = self._selected_layer()
        self.add_button.setEnabled(layer is not None and layer["status"] != "Failed")
        self.details.set_layer(layer)

    def select(self, name):
        """Select the layer called `name`, clearing the search and filter if they hide it."""
        if not any(layer["name"] == name for layer in self._rows):
            self._filter = None
            self.search.clear()
            self._fill()
        for row, layer in enumerate(self._rows):
            if layer["name"] == name:
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, 0))
                return True
        return False

    def _show_error(self, text, refresh=False):
        self._refresh_failed = refresh
        self.error.setStyleSheet(f"color: {color('error')};")
        self.error.setText(text)
        self.error.show()

    def _refresh(self):
        if self.heartbeat.isActive():
            self.heartbeat.start()                   # the next automatic refresh is 10 s from now
        self.error.hide()
        self.details.forget_styles()
        self._load_titles(again=True)
        try:
            session().refresh_layers()
        except GraphError as e:
            self._show_error(str(e), refresh=True)

    def _unpublish(self):
        selected = self._selected()
        if not selected:
            return
        name, kind, title = selected
        label = f"“{title}”" + (f" ({name})" if title != name else "")
        workspace = self._selected_layer().get("workspace") or session().client.workspace
        showing = map_layers_showing(session().client.server_url, workspace, name)
        text = (f"Remove {label} from the server?\n\nThe layer disappears from the map for everyone "
                "who can see it. This can't be undone.")
        if showing:
            text += "\n\nShown in this project by:\n" + "\n".join(f"• {layer.name()}" for layer in showing)
        box = QMessageBox(QMessageBox.Icon.Question, "Unpublish layer", text,
                          QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes, self)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        also = None
        if showing:                              # owned by the box, which Qt deletes after reading it
            also = QCheckBox(f"Also remove {len(showing)} layer{'s' if len(showing) > 1 else ''} "
                             "from this project", box, checked=True)
            box.setCheckBox(also)
        box.exec()
        box.deleteLater()
        if box.clickedButton() is not box.button(QMessageBox.StandardButton.Yes):
            return
        remove = [layer.id() for layer in showing] if also and also.isChecked() else []
        try:
            with busy():
                session().client.unpublish(kind, name)
        except GraphError as e:
            self._show_error(f"Could not unpublish {name}: {e}")
            return
        QgsProject.instance().removeMapLayers(remove)
        settings.remember_title(session().client.server_url, name, "")
        try:
            session().refresh_layers()
        except GraphError as e:                    # unpublished; the list clears on the next read
            self._show_error(f"Unpublished {name}, but the layer list couldn't be read: {e}", refresh=True)

    def _add_to_map(self):
        selected = self._selected()
        if selected and self._selected_layer()["status"] != "Failed":
            add_to_map(self, selected[0], selected[2])
