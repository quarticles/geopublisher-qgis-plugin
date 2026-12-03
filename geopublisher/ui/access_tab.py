"""The dock's Access tab, as in Graph: the layer list with a search on the left, and the Layer
Access editor (which roles can see the layer) for the selected layer on the right."""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .layer_access import LayerAccess
from .session import session
from .style import muted_label

LIST_WIDTH = 360


def full_name(layer):
    workspace = layer.get("workspace")
    return f"{workspace}:{layer['name']}" if workspace else layer["name"]


class AccessTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._current = ""               # full name of the layer shown in the editor

        # ── left: Layers N, search, list ──
        self.heading = QLabel()
        self.heading.setStyleSheet("font-weight: 600;")
        self.summary = muted_label()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search layers by name")
        self.search.setToolTip("Search layers to manage access")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self._fill())
        self.list = QListWidget()
        self.list.setSpacing(2)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(lambda item, _previous: self._show(item))

        self.empty_text = muted_label()
        self.empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clear_button = QPushButton("Clear Search")
        self.clear_button.clicked.connect(self.search.clear)
        empty = QVBoxLayout()
        empty.addStretch(1)
        empty.addWidget(self.empty_text)
        empty.addWidget(self.clear_button, 0, Qt.AlignmentFlag.AlignCenter)
        empty.addStretch(1)
        empty_page = QWidget()
        empty_page.setLayout(empty)
        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self.list)
        self.list_stack.addWidget(empty_page)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(self.heading)
        left.addWidget(self.summary)
        left.addWidget(self.search)
        left.addWidget(self.list_stack, 1)
        left_widget = QWidget()
        left_widget.setLayout(left)
        left_widget.setFixedWidth(LIST_WIDTH)

        # ── right: Layer Access ──
        title = QLabel("Layer Access")
        title.setStyleSheet("font-weight: 600;")
        self.layer_label = muted_label()
        self.access = LayerAccess()
        placeholder = muted_label("No layer selected\n\nPick a layer from the list to manage which roles "
                                  "can access it.")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.editor_stack = QStackedWidget()
        self.editor_stack.addWidget(placeholder)
        self.editor_stack.addWidget(self.access)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(title)
        right.addWidget(self.layer_label)
        right.addWidget(self.editor_stack, 1)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFrameShadow(QFrame.Shadow.Sunken)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(left_widget)
        layout.addWidget(divider)
        layout.addLayout(right, 1)

        session().layers_changed.connect(self._fill)
        self._fill()

    def detach(self):
        """Stop following the session, before the tab is deleted."""
        session().layers_changed.disconnect(self._fill)

    def _layers(self):
        return sorted(session().layers, key=lambda layer: full_name(layer).lower())

    def _fill(self):
        """List the layers matching the search, keeping the selection; with nothing selected yet,
        select the first layer so the editor is usable right away (as Graph does)."""
        current = self.selected()
        layers = self._layers()
        term = self.search.text().strip().lower()
        shown = [layer for layer in layers if term in full_name(layer).lower()]

        self.heading.setText(f"Layers  {len(layers)}")
        self.summary.setText(f"Showing {len(shown)} of {len(layers)} layers" if term
                             else "Pick a layer to manage its access.")
        self.list.blockSignals(True)
        self.list.clear()
        for layer in shown:
            item = QListWidgetItem(full_name(layer))
            item.setData(Qt.ItemDataRole.UserRole, full_name(layer))
            item.setToolTip(full_name(layer))
            self.list.addItem(item)
            if full_name(layer) == current:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)

        if not layers:
            self.empty_text.setText("No published layers to manage yet.")
            self.clear_button.hide()
        elif not shown:
            self.empty_text.setText(f"No layers match “{self.search.text().strip()}”.")
            self.clear_button.show()
        self.list_stack.setCurrentIndex(0 if shown else 1)
        if self.list.currentItem() is None and shown and not current:
            self.list.setCurrentRow(0)                       # shows it
        elif self.list.currentItem() is None and current not in {full_name(layer) for layer in layers}:
            self._show(None)                                 # unpublished meanwhile

    def selected(self):
        """The full name (workspace:name) of the layer being edited, or ""."""
        return self._current

    def select(self, name):
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(Qt.ItemDataRole.UserRole).split(":")[-1] == name:
                self.list.setCurrentItem(item)
                return True
        return False

    def _show(self, item):
        if item is None:
            self._current = ""
            self.layer_label.setText("")
            self.editor_stack.setCurrentIndex(0)
            return
        name = self._current = item.data(Qt.ItemDataRole.UserRole)
        self.layer_label.setText(name)
        self.editor_stack.setCurrentIndex(1)
        self.access.load(name)
