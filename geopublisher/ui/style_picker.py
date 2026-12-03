"""Graph's style picker: search the workspace styles, current one first, or take a QGIS layer's style."""

from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from .style import MARKS, muted_label


class StylePickerDialog(QDialog):
    """After exec(): `chosen` is a workspace style name, or `qgis_layer` a project layer whose
    style should be uploaded to Graph."""

    def __init__(self, styles, current, kind, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Styles")
        self.resize(380, 440)
        self.styles = list(styles)
        self.current = current
        self.chosen = current
        self.qgis_layer = None

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search styles by name")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self._fill())
        self.list = QListWidget()
        self.list.itemClicked.connect(self._pick)
        self.list.itemDoubleClicked.connect(lambda item: self._pick(item) or self._apply())
        self.empty = muted_label()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.from_qgis = QPushButton("From a QGIS layer…")
        layer_class = QgsVectorLayer if kind == "vector" else QgsRasterLayer
        menu = QMenu(self.from_qgis)
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, layer_class):
                menu.addAction(layer.name(), lambda lyr=layer: self._use_qgis_layer(lyr))
        self.from_qgis.setMenu(menu)
        self.from_qgis.setEnabled(not menu.isEmpty())
        self.from_qgis.setToolTip(
            f"Upload the style of a {kind} layer in this project to the server and use it."
            if not menu.isEmpty() else f"Add a {kind} layer to the project to use its QGIS style.")

        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.apply_button = QPushButton("Apply Style")
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self._apply)
        buttons = QHBoxLayout()
        buttons.addWidget(self.from_qgis)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.apply_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.empty)
        layout.addLayout(buttons)
        self._fill()

    def _fill(self):
        term = self.search.text().strip().lower()
        matches = [s for s in self.styles if term in s.lower()]
        selected = [s for s in matches if s == self.chosen]
        others = sorted((s for s in matches if s != self.chosen), key=str.lower)
        self.list.clear()
        for name in selected:
            self._add(f"{MARKS['ok']}  {name}", name)
        if others:
            header = QListWidgetItem("Not selected" if selected else "Available styles")
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(header)
        for name in others:
            self._add(f"    {name}", name)
        self.empty.setText(f"No styles match “{self.search.text().strip()}”." if not matches else "")
        self.empty.setVisible(not matches)
        self.apply_button.setEnabled(bool(self.chosen))

    def _add(self, text, name):
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, name)
        self.list.addItem(item)

    def _pick(self, item):
        name = item.data(Qt.ItemDataRole.UserRole)
        if name:
            self.chosen = name
            self._fill()

    def _apply(self):
        if self.chosen:
            self.accept()

    def _use_qgis_layer(self, layer):
        self.qgis_layer = layer
        self.accept()
