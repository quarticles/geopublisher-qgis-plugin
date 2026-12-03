"""The raster form's Map popup: the field in the Options column (a summary and Edit…) and its window.

The window follows Graph's forms: the choice as chips at the top (like Raster/Vector), the settings
on the left, a preview of Graph's popup on the right, the FTL in a collapsible section below,
Checks, then Cancel and the main action at the bottom right."""

from dataclasses import replace

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import popup, rules
from ..core.ftl.ftl_templates import FtlRefused
from .brand import accent
from .code_editor import CodeEditor
from .style import chip_style, line, lines, muted_label, section_label, set_row_visible

MODES = ((popup.NONE, "None"), (popup.GENERATE, "Generate"), (popup.CUSTOM, "Paste or load"))
# Graph's map popup: white text on its dark navy card.
POPUP_STYLE = ("QFrame#popup { background: #0b1d4f; border-radius: 10px; }"
               "QFrame#popup QLabel { color: white; background: transparent; }")
FTL_ROOM = 260               # extra height for the code when the FTL section opens
SCREEN_MARGIN = 16


def template_text(settings, classes, title, info):
    """(text, problems) for the settings: the generated or pasted template, and why there's none."""
    if settings.mode == popup.CUSTOM:
        return settings.text, []
    if settings.mode != popup.GENERATE:
        return "", []
    try:
        text, warnings = popup.generate(settings, classes, title, info)
    except (FtlRefused, ValueError) as e:
        return "", [("error", f"Popup template: {e}")]
    return text, [("warning", f"Popup template: {w}") for w in warnings]


class PopupPreview(QFrame):
    """What Graph's map shows when the layer is clicked: the title, then Type and Value (the pixel
    value: Graph's map leaves out the template's class)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("popup")
        self.setStyleSheet(POPUP_STYLE)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-size: 15px;")
        self.type_value = QLabel()
        self.value = QLabel()
        for label in (self.type_value, self.value):
            label.setWordWrap(True)
        self._wrapped = (self.title, self.type_value, self.value)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel("Type"), 0, 0)
        grid.addWidget(self.type_value, 0, 1)
        grid.addWidget(QLabel("Value"), 1, 0)
        grid.addWidget(self.value, 1, 1)
        grid.setColumnStretch(1, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(14)
        layout.addWidget(self.title)
        layout.addLayout(grid)

    def show_values(self, title, type_name, value):
        self.title.setText(title)
        self.type_value.setText(type_name)
        self.value.setText(value)
        self._hold_heights()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._hold_heights()

    def _hold_heights(self):
        """A word-wrapped label asks for less height than it needs at its width, and the rows then
        overlap when the window is small: hold each at the height its text takes now."""
        for label in self._wrapped:
            width = label.width() if label.width() > 20 else 240
            label.setMinimumHeight(label.heightForWidth(width))


class PopupTemplateDialog(QDialog):
    """After exec(): `settings` holds the choice."""

    def __init__(self, settings, classes, title, info, keywords, parent=None, graph_error="", published=None):
        """graph_error: why Graph refused this template last time ("invalid ftl at line 4, …").
        published: (layer name, the template Graph has now, "" for none) to edit a published
        layer's popup: no None (Graph can't remove one), and Review Changes… instead of Apply."""
        super().__init__(parent)
        self.setWindowTitle(f"Map Popup — {published[0]}" if published else "Map Popup")
        self._graph_error = graph_error
        self.resize(760, 420)
        self.settings = replace(settings)
        self._classes, self._title, self._info, self._keywords = classes, title, info, keywords

        intro = muted_label("What the web map shows when someone clicks the layer. Generate it from the "
                            "layer's style, or paste your own GetFeatureInfo template.")
        self.graph_note = muted_label()
        if published:
            current = published[1]
            have = (f"The template the server has now: {len(current.splitlines())} lines, "
                    f"{len(current.encode('utf-8')) / 1024:.1f} KB." if current.strip()
                    else "The layer has no map popup yet; the web map shows its default popup.")
            self.graph_note.setText(have + " The server can't remove a popup, only replace it. Nothing changes on the server "
                                           "until you review the changes and click Replace on the server.")
        if not published:
            self.graph_note.hide()

        self.mode_buttons = {}
        modes = QButtonGroup(self)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(4)
        for mode, text in MODES:
            button = QToolButton()
            button.setText(text)
            button.setCheckable(True)
            button.setStyleSheet(chip_style())
            button.clicked.connect(lambda _checked, m=mode: self._set_mode(m))
            modes.addButton(button)
            self.mode_buttons[mode] = button
            mode_row.addWidget(button)
            if published and mode == popup.NONE:
                button.hide()
        mode_row.addStretch(1)

        # Settings (left)
        self.kind = QComboBox()
        for kind, label in popup.KIND_LABELS.items():
            self.kind.addItem(label, kind)
        self.kind.currentIndexChanged.connect(self._changed)
        self.kind_hint = muted_label()
        self.type_name = QLineEdit(self.settings.type_name)
        self.type_name.setPlaceholderText("e.g. Return Period")
        self.type_name.textChanged.connect(self._changed)
        self.unit = QLineEdit(self.settings.unit)
        self.unit.setPlaceholderText("e.g. m")
        self.unit.textChanged.connect(self._changed)
        self.decimals = QSpinBox()
        self.decimals.setRange(0, max(6, self.settings.decimals))     # more only when Graph's template has more
        self.decimals.setValue(self.settings.decimals)
        self.decimals.valueChanged.connect(self._changed)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("Shows", self.kind)
        form.addRow("", self.kind_hint)
        form.addRow("Type *", self.type_name)
        form.addRow("Unit", self.unit)
        form.addRow("Decimals", self.decimals)
        self._form = form
        self.settings_box = QWidget()
        self.settings_box.setLayout(form)
        form.setContentsMargins(0, 0, 0, 0)

        # Preview (right)
        self.preview = PopupPreview()
        self.example = QComboBox()
        self.example.currentIndexChanged.connect(self._render_preview)
        example_row = QHBoxLayout()
        example_row.addWidget(QLabel("Example"))
        example_row.addWidget(self.example, 1)
        preview_box = QVBoxLayout()
        preview_box.setContentsMargins(0, 0, 0, 0)
        preview_box.addWidget(section_label("Preview"))
        preview_box.addWidget(self.preview)
        self.hidden_note = muted_label()              # what the template has that Graph's map doesn't show
        self.hidden_note.setTextFormat(Qt.TextFormat.PlainText)
        self.hidden_note.hide()
        preview_box.addWidget(self.hidden_note)
        preview_box.addLayout(example_row)
        preview_box.addStretch(1)
        self.preview_panel = QWidget()
        self.preview_panel.setLayout(preview_box)

        columns = QGridLayout()
        columns.setHorizontalSpacing(24)
        columns.setColumnStretch(0, 1)
        columns.setColumnStretch(1, 1)
        columns.addWidget(self.settings_box, 0, 0, Qt.AlignmentFlag.AlignTop)
        columns.addWidget(self.preview_panel, 0, 1, Qt.AlignmentFlag.AlignTop)

        # FTL (full width, collapsible)
        self.ftl_toggle = QToolButton()
        self.ftl_toggle.setText("FTL")
        self.ftl_toggle.setCheckable(True)
        self.ftl_toggle.setAutoRaise(True)
        self.ftl_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.ftl_toggle.setStyleSheet("QToolButton { border: none; font-weight: 600; }")
        self.ftl_toggle.toggled.connect(self._show_ftl)
        self.load_button = QPushButton("Load .ftl File…")
        self.load_button.clicked.connect(self._load)
        self.copy_button = QToolButton()
        self.copy_button.setIcon(QgsApplication.getThemeIcon("/mActionEditCopy.svg"))
        self.copy_button.setAutoRaise(True)
        self.copy_button.setToolTip("Copy FTL")
        self.copy_button.clicked.connect(self._copy)
        ftl_row = QHBoxLayout()
        ftl_row.addWidget(self.ftl_toggle)
        ftl_row.addStretch(1)
        ftl_row.addWidget(self.load_button)
        ftl_row.addWidget(self.copy_button)
        self.editor = CodeEditor("Paste a GetFeatureInfo FTL template")   # line numbers, indentation kept
        self.editor.setMinimumHeight(140)
        self.editor.textChanged.connect(self._edited)

        self.checks_label = QLabel()
        self.checks_label.setWordWrap(True)
        self.checks_label.setTextFormat(Qt.TextFormat.RichText)
        checks_row = QHBoxLayout()
        checks_row.addWidget(section_label("Checks"), 0, Qt.AlignmentFlag.AlignTop)
        checks_row.addWidget(self.checks_label, 1)

        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.apply_button = QPushButton("Review Changes…" if published else "Apply Template")
        if published:
            self.apply_button.setStyleSheet(
                f"QPushButton:enabled {{ background: {accent()}; color: white; border: none; border-radius: 4px;"
                " padding: 5px 16px; font-weight: 600; }")
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.apply_button)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.graph_note)
        layout.addLayout(mode_row)
        layout.addLayout(columns)
        layout.addLayout(ftl_row)
        layout.addWidget(self.editor, 1)
        layout.addLayout(checks_row)
        layout.addLayout(buttons)

        self.kind.blockSignals(True)
        self.kind.setCurrentIndex(max(self.kind.findData(self.settings.kind or classes.kind), 0))
        self.kind.blockSignals(False)
        self.example.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.example.setMinimumContentsLength(12)          # a long label doesn't widen the window
        self._set_mode(self.settings.mode)

    # ── size ────────────────────────────────────────────────────────────────

    def showEvent(self, event):
        super().showEvent(event)
        if self._graph_error and self.settings.mode != popup.NONE:
            self.ftl_toggle.setChecked(True)               # show where Graph says it's wrong
            self.editor.show_error_line(self._graph_error)
        self._fit()

    def _fit(self, shrink=False):
        """Size the window to its content whenever that changes (a mode, the FTL section, longer
        Checks): never smaller than what it shows, so nothing overlaps; with the FTL open, room
        for the code; and always inside the screen, so Checks and the buttons stay visible."""
        self.layout().activate()
        hint = self.sizeHint()
        screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        frame = self.frameGeometry().height() - self.geometry().height() if self.isVisible() else 0
        tallest = screen.height() - frame - 2 * SCREEN_MARGIN
        wanted = hint.height() + (FTL_ROOM if not self.editor.isHidden() else 0)
        height = wanted if shrink or not self.isVisible() else max(self.height(), wanted)
        self.resize(max(self.width(), hint.width()), min(height, tallest))
        if self.isVisible():
            box = self.frameGeometry()
            y = min(box.top(), screen.bottom() - box.height() - SCREEN_MARGIN)
            self.move(box.left(), max(y, screen.top() + SCREEN_MARGIN))

    # ── state ───────────────────────────────────────────────────────────────

    def _set_mode(self, mode):
        if mode == popup.CUSTOM and not self.settings.text:
            self.settings.text = self.editor.toPlainText()       # start from the generated one
        self.settings.mode = mode
        self.mode_buttons[mode].setChecked(True)
        self.ftl_toggle.setChecked(mode == popup.CUSTOM)        # your own: the code is the work
        self._render()

    def _changed(self, *_):
        kind = self.kind.currentData()
        self.settings.kind = "" if kind == self._classes.kind else kind
        self.settings.type_name = self.type_name.text()
        self.settings.unit = self.unit.text()
        self.settings.decimals = self.decimals.value()
        self._render()

    def _edited(self):
        if self.settings.mode == popup.CUSTOM:
            self._graph_error = ""                          # edited since: the next publish will tell
            self.settings.text = self.editor.toPlainText()
            self._render_checks(self.settings.text, [])

    # ── rendering ───────────────────────────────────────────────────────────

    def _render(self):
        mode = self.settings.mode
        generate, custom = mode == popup.GENERATE, mode == popup.CUSTOM
        kind = self.kind.currentData()
        self.kind_hint.setText(f"From the style: {self._classes.describe()}.")
        self.settings_box.setVisible(generate)
        self.preview_panel.setVisible(generate)
        for field, visible in ((self.unit, kind == popup.VALUE), (self.decimals, kind != popup.CATEGORICAL)):
            set_row_visible(self._form, field, visible)
        self.load_button.setVisible(custom)
        self.ftl_toggle.setVisible(mode != popup.NONE)
        self.copy_button.setVisible(mode != popup.NONE)

        text, problems = template_text(self.settings, self._classes, self._title, self._info)
        self.editor.blockSignals(True)
        if self.editor.toPlainText() != text:
            self.editor.setPlainText(text)
        self.editor.blockSignals(False)
        self.editor.setReadOnly(not custom)
        self._fill_examples()
        self._render_checks(text, problems)
        self._show_ftl(self.ftl_toggle.isChecked())

    def _show_ftl(self, shown):
        shown = shown and self.settings.mode != popup.NONE
        self.ftl_toggle.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)
        closing = self.editor.isVisible() and not shown
        self.editor.setVisible(shown)
        self._fit(shrink=closing)                   # closed: no empty band where the code was

    def _fill_examples(self):
        """The examples for the settings now, keeping the one chosen by its place (No Data is always
        last), not its text: a class can have the same label."""
        index, last = self.example.currentIndex(), self.example.count() - 1
        self.example.blockSignals(True)
        self.example.clear()
        for choice, value, hidden in popup.examples(self.settings, self._classes, self._info):
            self.example.addItem(choice, (value, hidden))
        count = self.example.count()
        self.example.setCurrentIndex(count - 1 if 0 < last == index else index if 0 <= index < count - 1 else 0)
        self.example.blockSignals(False)
        self._render_preview()

    def _render_preview(self, *_):
        value, hidden = self.example.currentData() or ("", "")
        self.preview.show_values(self._title, self.settings.type_name.strip() or "—",
                                 value or "a value in this class")
        self.hidden_note.setText(f"In the template but not shown on the web map: “{hidden}” (the web map shows the "
                                 "pixel value; batch feature info and PDF reports read this).")
        self.hidden_note.setVisible(bool(hidden) and self.settings.mode == popup.GENERATE)

    def _render_checks(self, text, problems):
        found = (problems + [(c.level, c.text) for c in popup.check(text)]
                 + [("error", message) for message in rules.template_conflicts(self._keywords)])
        if self._graph_error and self.settings.mode != popup.NONE:
            found = [("error", f"The server refused it: {self._graph_error}")] + found
        found = [(level, message.removeprefix("Popup template: ")) for level, message in found]  # the window's subject
        self.copy_button.setEnabled(bool(text))
        if self.settings.mode == popup.NONE:
            self.checks_label.setText("The layer is published without a map popup.")
        elif found:
            self.checks_label.setText(lines(found))
        else:
            self.checks_label.setText(line("ok", "No problems found"))
        self.apply_button.setEnabled(self.settings.mode == popup.NONE or bool(text))

    # ── actions ─────────────────────────────────────────────────────────────

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load a template", "", "FreeMarker template (*.ftl);;All files (*)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                self.editor.setPlainText(fh.read())
        except (OSError, UnicodeDecodeError) as e:
            self.checks_label.setText(line("error", f"Couldn't read {path}: {e}"))

    def _copy(self):
        QGuiApplication.clipboard().setText(self.editor.toPlainText())    # exactly as shown, indentation included
        self.copy_button.setToolTip("Copied")


class PopupTemplateField(QWidget):
    """The Options column's Map popup field: what the layer will show, and Edit… to change it."""

    changed = pyqtSignal()

    def __init__(self, context, parent=None):
        """context(): (classes, title, raster info, use cases) of the form's current layer."""
        super().__init__(parent)
        self._context = context
        self.settings = popup.PopupSettings()
        self.graph_error = ""        # why Graph refused the template at the last publish
        self.summary = muted_label()
        self.edit_button = QPushButton("Edit…")
        self.edit_button.clicked.connect(self.edit)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.summary, 1)
        row.addWidget(self.edit_button)
        self._render()

    def reset(self):
        self.settings = popup.PopupSettings()
        self.graph_error = ""
        self._render()
        self.changed.emit()

    def has_template(self):
        return self.settings.mode != popup.NONE

    def text(self):
        """The template for the form's layer as it is now ("" for none), and why there's none."""
        classes, title, info, _keywords = self._context()
        return template_text(self.settings, classes, title, info)

    def edit(self):
        classes, title, info, keywords = self._context()
        dialog = PopupTemplateDialog(self.settings, classes, title, info, keywords, self, self.graph_error)
        if dialog.exec():
            self.settings = dialog.settings
            self.graph_error = dialog._graph_error
            self._render()
            self.changed.emit()

    def _render(self):
        s = self.settings
        if s.mode == popup.GENERATE:
            classes = self._context()[0]
            kind = s.kind or classes.kind
            parts = [popup.KIND_LABELS[kind]]
            if kind == classes.kind and kind != popup.VALUE:
                parts.append(f"{len(classes.labels or classes.codes)} from the style")
            if kind == popup.VALUE and s.unit.strip():
                parts.append(s.unit.strip())
            if s.type_name.strip():
                parts.append(f"Type: {s.type_name.strip()}")
            self.summary.setText(" · ".join(parts))
        elif s.mode == popup.CUSTOM:
            self.summary.setText("Your own template")
        else:
            self.summary.setText("None")
