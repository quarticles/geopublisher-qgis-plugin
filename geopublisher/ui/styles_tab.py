"""The dock's Styles tab, as in Graph: the workspace's Style Library (count, search, + New) on the
left; on the right, the selected style's SLD to edit and save, or the New Style form (name and a
pasted SLD, an SLD file, or one made from a QGIS layer's style). SLDs are checked before they're
sent: Graph only checks their structure, GeoServer also needs markers it can draw. Either SLD can
also be applied to a layer of the QGIS project (Apply to QGIS Layer), as a new style in its style
list."""

import os
from html import escape

from qgis.core import QgsMapLayer, QgsProject
from qgis.PyQt.QtCore import QLocale, Qt, QTime, QTimer
from qgis.PyQt.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import icons, rules, settings, sld_check, sld_file, sld_import
from ..core.client import GraphError
from ..core.style_export import StyleExporter
from .apply_style import ApplyStyleDialog
from .code_editor import CodeEditor
from .session import busy, session
from .style import color, error_label, muted_label

LIST_WIDTH = 300
NOT_SLD = sld_check.NOT_SLD
FORMAT_LABELS = {"sld": "SLD", "css": "CSS", "mbstyle": "MBStyle", "ysld": "YSLD"}

PLACEHOLDER, EDIT, CREATE = range(3)


def format_label(body, declared):
    """Graph's label for a style's format: sniffed from the body (XML is SLD, JSON is MBStyle),
    else the format Graph declares."""
    text = body.strip()
    detected = "sld" if text.startswith("<") else "mbstyle" if text.startswith("{") else declared
    return FORMAT_LABELS.get((detected or "").lower(), (detected or "").upper())


def _code_editor(placeholder=""):
    return CodeEditor(placeholder)


class StylesTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._style = None               # the style in the editor: {"name", "workspace", "format", "body"}
        self._applied = None             # the last Apply to QGIS Layer: (sld_import.Applied, message label)
        # The folder of the SLD file opened in New Style: its icons (icons/plane.svg) are looked
        # for there. Kept while the body is edited; cleared when the body is replaced (+ New, From
        # QGIS layer, another file) or emptied.
        self._new_base_dir = None

        # ── left: Style Library ──
        self.heading = QLabel()
        self.heading.setStyleSheet("font-weight: 600;")
        self.new_button = QPushButton("+ New")
        self.new_button.setToolTip("Create a style from an SLD document")
        self.new_button.clicked.connect(lambda: self.start_create())
        top = QHBoxLayout()
        top.addWidget(self.heading, 1)
        top.addWidget(self.new_button)
        self.summary = muted_label()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search styles by name")
        self.search.setToolTip("Search styles")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self._fill())
        self.list = QListWidget()
        self.list.setSpacing(2)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(lambda item: self.open_style(item.text()))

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
        left.addLayout(top)
        left.addWidget(self.summary)
        left.addWidget(self.search)
        left.addWidget(self.list_stack, 1)
        left_widget = QWidget()
        left_widget.setLayout(left)
        left_widget.setFixedWidth(LIST_WIDTH)

        # ── right: placeholder | edit | create ──
        placeholder = muted_label("Select a style to edit its SLD body.")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.panel = QStackedWidget()
        self.panel.addWidget(placeholder)
        self.panel.addWidget(self._build_editor())
        self.panel.addWidget(self._build_create())

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFrameShadow(QFrame.Shadow.Sunken)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(left_widget)
        layout.addWidget(divider)
        layout.addWidget(self.panel, 1)

        session().styles_changed.connect(self._fill)
        self._fill()

    def detach(self):
        """Stop following the session, before the tab is deleted."""
        session().styles_changed.disconnect(self._fill)

    def _build_editor(self):
        self.style_name = QLabel()
        self.style_name.setStyleSheet("font-weight: 600;")
        self.style_info = muted_label()
        self.body = _code_editor()
        self.body.textChanged.connect(self._body_changed)
        self.save_message = error_label()
        self.save_message.linkActivated.connect(self.undo_apply)
        self.save_button = QPushButton("Save Style")
        self.save_button.clicked.connect(self.save)
        self.fix_body = self._fix_button(self.body, self.save_message)
        self.apply_body = self._apply_button(self.body)
        actions = QHBoxLayout()
        actions.addWidget(self.save_message, 1)
        actions.addStretch(0)
        actions.addWidget(self.fix_body, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(self.apply_body, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(self.save_button, 0, Qt.AlignmentFlag.AlignTop)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.style_name)
        layout.addWidget(self.style_info)
        layout.addWidget(self.body, 1)
        layout.addLayout(actions)
        return page

    def _build_create(self):
        title = QLabel("New Style")
        title.setStyleSheet("font-weight: 600;")
        intro = muted_label("Create an SLD style. Paste an SLD (XML) document, or open an SLD file.")
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("e.g. my_raster_style")
        self.new_name.textChanged.connect(lambda _text: self._update_create())
        self.new_body = _code_editor("Paste the SLD (XML) style body here...")
        self.new_body.textChanged.connect(self._update_create)
        self.open_file = QPushButton("Open File…")
        self.open_file.setToolTip("Fill in the SLD from an .sld or .xml file on this computer")
        self.open_file.clicked.connect(lambda: self.open_sld_file())
        self.from_qgis = QPushButton("From QGIS layer")
        self.from_qgis.setToolTip("Fill in the SLD from a layer's style in this QGIS project")
        self.from_qgis_menu = QMenu(self)
        self.from_qgis_menu.aboutToShow.connect(self._fill_layer_menu)
        self.from_qgis.setMenu(self.from_qgis_menu)
        self.create_message = error_label()
        self.create_message.linkActivated.connect(self.undo_apply)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.cancel_create)
        self.create_button = QPushButton("Create Style")
        self.create_button.setDefault(True)
        self.create_button.clicked.connect(self.create)
        self.fix_new = self._fix_button(self.new_body, self.create_message)
        self.apply_new = self._apply_button(self.new_body)
        self.new_summary = QLabel()
        self.new_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.new_summary.setWordWrap(True)
        self.new_summary.hide()
        self.summary_timer = QTimer(self)               # checks the pasted SLD once typing pauses
        self.summary_timer.setSingleShot(True)
        self.summary_timer.setInterval(300)
        self.summary_timer.timeout.connect(self._show_summary)

        form = QFormLayout()
        form.addRow("Style name", self.new_name)
        body_label = QHBoxLayout()
        body_label.addWidget(QLabel("Style body"))
        body_label.addStretch(1)
        body_label.addWidget(self.open_file)
        body_label.addWidget(self.from_qgis)
        actions = QHBoxLayout()
        actions.addWidget(self.create_message, 1)
        actions.addStretch(0)
        actions.addWidget(self.fix_new, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(self.apply_new, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(cancel, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(self.create_button, 0, Qt.AlignmentFlag.AlignTop)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(title)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addLayout(body_label)
        layout.addWidget(self.new_body, 1)
        layout.addWidget(self.new_summary)
        layout.addLayout(actions)
        return page

    # ── library ─────────────────────────────────────────────────────────────

    def _fill(self):
        styles = sorted(session().styles, key=str.lower)
        term = self.search.text().strip().lower()
        shown = [s for s in styles if term in s.lower()]
        self.heading.setText(f"Style Library  {len(styles)}")
        self.summary.setText(f"Showing {len(shown)} of {len(styles)} styles" if term
                             else "Styles available in this workspace.")
        current = self._style["name"] if self._style and self.panel.currentIndex() == EDIT else ""
        self.list.clear()
        for name in shown:
            item = QListWidgetItem(name)
            item.setToolTip(name)
            self.list.addItem(item)
            if name == current:
                self.list.setCurrentItem(item)
        self.search.setVisible(bool(styles))
        if not styles:
            self.empty_text.setText("No styles in this workspace yet.")
            self.clear_button.hide()
        elif not shown:
            self.empty_text.setText(f"No styles match “{self.search.text().strip()}”.")
            self.clear_button.show()
        self.list_stack.setCurrentIndex(0 if shown else 1)

    # ── edit ────────────────────────────────────────────────────────────────

    def open_style(self, name):
        """Load a style's SLD into the editor."""
        try:
            with busy():
                style = session().client.style(name)
        except GraphError as e:
            self._style = None
            self.panel.setCurrentIndex(PLACEHOLDER)
            self._fill()
            self.summary.setText(f"Couldn't open {name}: {e}")
            return False
        self._style = style
        self.style_name.setText(style["name"])
        self.body.blockSignals(True)
        self.body.setPlainText(style["body"])
        self.body.blockSignals(False)
        self._body_changed()
        self.save_message.hide()
        self.fix_body.hide()
        self.panel.setCurrentIndex(EDIT)
        self._fill()
        return True

    def _body_changed(self):
        if self._style:
            label = format_label(self.body.toPlainText(), self._style["format"])
            self.style_info.setText(" · ".join(p for p in (self._style["workspace"], label) if p))
            self.apply_body.setEnabled(label == "SLD")

    def save(self):
        if not self._style:
            return False
        name = self._style["name"]
        is_sld = format_label(self.body.toPlainText(), self._style["format"]) == "SLD"
        warnings = []
        body, found = self.body.toPlainText(), icons.StyleIcons()
        if is_sld:
            ok, warnings, found = self._check(self.body, self.save_message, self.fix_body, strict=False)
            if not ok:
                return False
        try:
            with busy():
                body = icons.upload(session().client, body, found, timeout_s=icons.WINDOW_TIMEOUT_S)[0]
                session().client.update_style(name, body, self._style["format"])
        except GraphError as e:
            self._message(self.save_message, f"Save failed: {e}", "error")
            self.body.show_error_line(str(e))           # "XML syntax error on line 32"
            return False
        if body != self.body.toPlainText():
            self.body.setPlainText(body)                # now naming the uploaded icons
        self._style["body"] = body
        when = QLocale().toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        if warnings:              # saved, as Graph would; its map may still not draw it all
            self._message(self.save_message, f"Saved {name} at {when}, but the web map may not draw all of it:\n"
                          + "\n".join(warnings), "warning")
        else:
            self._message(self.save_message, f"Saved {name} at {when}", "ok")
        return True

    # ── create ──────────────────────────────────────────────────────────────

    def start_create(self, name="", body=""):
        self.list.clearSelection()
        self._new_base_dir = None
        self.new_name.setText(name)
        self.new_body.setPlainText(body)
        self.create_message.hide()
        self.fix_new.hide()
        self.panel.setCurrentIndex(CREATE)
        self.new_name.setFocus()
        self._update_create()

    def cancel_create(self):
        self.create_message.hide()
        self.fix_new.hide()
        if self._style:
            self.panel.setCurrentIndex(EDIT)
            self._fill()
        else:
            self.panel.setCurrentIndex(PLACEHOLDER)

    def _update_create(self):
        body = self.new_body.toPlainText()
        if not body.strip():
            self._new_base_dir = None
        self.create_button.setEnabled(bool(self.new_name.text().strip() and body.strip()))
        self.apply_new.setEnabled(bool(body.strip()))
        if not body.strip():
            self.summary_timer.stop()
            self.new_summary.hide()
            return
        self.summary_timer.start()

    def _show_summary(self):
        body = self.new_body.toPlainText()
        if not body.strip():
            return
        info = sld_import.analyse(body, self._new_base_dir)
        level, text = ("ok", "Valid SLD · " + info.summary()) if info.valid else ("error", info.errors[0])
        self.new_summary.setText(f"{'✓' if info.valid else '✕'}  {text}")
        self.new_summary.setStyleSheet(f"color: {color(level)}; font-size: 12px;")
        self.new_summary.show()

    def _fill_layer_menu(self):
        self.from_qgis_menu.clear()
        layers = [layer for layer in QgsProject.instance().mapLayers().values()
                  if layer.type() in (QgsMapLayer.LayerType.VectorLayer, QgsMapLayer.LayerType.RasterLayer)]
        if not layers:
            self.from_qgis_menu.addAction("No layers in this project").setEnabled(False)
        for layer in sorted(layers, key=lambda lyr: lyr.name().lower()):
            self.from_qgis_menu.addAction(layer.name(), lambda lyr=layer: self.fill_from_layer(lyr))

    def fill_from_layer(self, layer):
        """Put the QGIS layer's style, as SLD, in the body (and name the style after the layer).
        QGIS markers GeoServer doesn't have are swapped for the closest one, and listed."""
        ok, sld, replaced = StyleExporter.export(layer)
        if not ok:
            self._message(self.create_message, f"The QGIS style couldn't be converted to SLD: {sld}", "error")
            return False
        if not self._may_replace_body(sld, f"{layer.name()}'s QGIS style"):
            return False                        # the body, and what's said about it, stay as they were
        self._new_base_dir = None
        self.new_body.setPlainText(sld)
        self._name_after(layer.name())
        self.fix_new.hide()
        self._show_filled(sld, [f"The web map can't draw some of this style's markers, so they were replaced: "
                                f"{sld_check.describe(replaced)}."] if replaced else [])
        return True

    def open_sld_file(self, path=None):
        """Put an SLD file's text in the body, as written (and name the style after the file).
        Icons named by a path relative to the file are looked for beside it and uploaded with the
        style, as from a QGIS layer."""
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Open an SLD file", settings.sld_folder(),
                                                  "SLD styles (*.sld *.xml);;All files (*)")
            if not path:
                return False
        name = os.path.basename(path)
        try:
            sld = sld_file.read(path)
        except sld_file.SldFileError as e:
            self.fix_new.hide()                 # it acted on the body before; this error is about the file
            self._message(self.create_message, str(e), "error")
            return False
        settings.remember_sld_folder(os.path.dirname(path))
        if not self._may_replace_body(sld, name):
            return False                        # the body, and what's said about it, stay as they were
        self._new_base_dir = None               # replaced below: not the folder of the body before
        self.new_body.setPlainText(sld)
        self._new_base_dir = os.path.dirname(os.path.abspath(path))
        self._name_after(os.path.splitext(name)[0])
        self.fix_new.hide()
        self._show_filled(sld, [f"Opened {name}."], first=True)
        return True

    def _name_after(self, text):
        """Name the new style after `text` (a file or layer name). A name with no a-z or 0-9
        ("Карта Зон") suggests none, so the name already there stays."""
        suggested = rules.name_from_text(text)
        if suggested:
            self.new_name.setText(suggested)

    def _may_replace_body(self, sld, source):
        """Whether `sld` may go in the body: yes when the body is empty or already holds it,
        otherwise only when the user says so (Open File and From QGIS layer ask alike)."""
        typed = self.new_body.toPlainText().strip()
        return not typed or typed == sld.strip() or QMessageBox.question(
            self, "Replace the Style Body?", f"Replace the SLD in Style body with {source}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes

    def _show_filled(self, sld, notes, first=False):
        """Under a body filled in for the user: what Graph would refuse, else the icons that will be
        uploaded and the other `notes` (before the icons when `first`)."""
        found, checked = icons.for_graph(sld, session().stores_icons, self._new_base_dir)
        problems = found.problems() + sld_check.problems(checked)
        uploads = [icons.describe(found, "when you click Create Style")] if found.icons else []
        notes = notes + uploads if first else uploads + notes
        if problems:                            # e.g. SVG symbols on a Graph without icons
            self._message(self.create_message, "\n".join((notes[:1] if first else []) + problems), "error")
        elif notes:
            self._message(self.create_message, "\n".join(notes), "info")
        else:
            self.create_message.hide()

    def create(self):
        name, body = self.new_name.text().strip(), self.new_body.toPlainText()
        if not (name and body.strip()):
            return False
        if name in session().styles:
            self._message(self.create_message, f"A style called {name} already exists.", "error")
            return False
        ok, _warnings, found = self._check(self.new_body, self.create_message, self.fix_new,
                                           base_dir=self._new_base_dir)
        if not ok:
            return False
        try:
            with busy():
                body = icons.upload(session().client, body, found, timeout_s=icons.WINDOW_TIMEOUT_S)[0]
                session().client.create_style(name, body)
            session().refresh_styles()
        except GraphError as e:
            self._message(self.create_message, f"The style could not be created: {e}", "error")
            self.new_body.show_error_line(str(e))
            return False
        self.search.clear()
        return self.open_style(name)            # open it in the editor, as Graph does

    # ── apply to a QGIS layer ───────────────────────────────────────────────

    def _apply_button(self, editor):
        button = QPushButton("Apply to QGIS Layer")
        button.setToolTip("Make this SLD the style of a layer in this QGIS project; its own style is kept")
        menu = QMenu(self)
        menu.aboutToShow.connect(lambda: self._fill_apply_menu(menu, editor))
        button.setMenu(menu)
        return button

    def _fill_apply_menu(self, menu, editor):
        """The project's layers: the ones that can take the SLD first, then the others greyed, with
        the reason."""
        menu.clear()
        info = sld_import.analyse(editor.toPlainText(), self._base_dir(editor))
        if not info.valid:
            menu.addAction(info.errors[0]).setEnabled(False)
            return
        layers = sorted(QgsProject.instance().mapLayers().values(), key=lambda lyr: lyr.name().lower())
        if not layers:
            menu.addAction("No layers in this project").setEnabled(False)
            return
        usable = [lyr for lyr in layers if not sld_import.why_not(info, lyr)]
        for layer in usable:
            note = sld_import.note(info, layer)
            action = menu.addAction(f"{layer.name()}  ·  {note}" if note else layer.name())
            action.triggered.connect(lambda _checked=False, lyr=layer: self.apply_to(lyr, editor))
        others = [lyr for lyr in layers if lyr not in usable]
        if usable and others:
            menu.addSeparator()
        for layer in others:
            menu.addAction(f"{layer.name()}  ·  {sld_import.why_not(info, layer)}").setEnabled(False)

    def _base_dir(self, editor):
        """The folder of the SLD file opened in New Style, for that editor's icons; None for a
        Graph style (its icons are on Graph)."""
        return self._new_base_dir if editor is self.new_body else None

    def apply_to(self, layer, editor):
        """Show what the SLD brings to the layer, then apply it as a new style in the layer's list."""
        label = self.save_message if editor is self.body else self.create_message
        body = editor.toPlainText()
        base_dir = self._base_dir(editor)
        info = sld_import.analyse(body, base_dir)
        reason = sld_import.why_not(info, layer)
        if reason:
            self._message(label, f"The style can't be applied to {layer.name()}: {reason}.", "error")
            return False
        graph_style = self._style["name"] if editor is self.body and self._style else ""
        name = sld_import.style_name(graph_style)
        title = graph_style or self.new_name.text().strip() or name
        saved = graph_style and _same_text(body, self._style["body"])   # not edits Graph doesn't have yet
        dialog = ApplyStyleDialog(title, layer, info, sld_import.warnings(info, layer), name, self)
        if not dialog.exec():
            return False
        try:
            applied = sld_import.apply(layer, body, name, info, graph_style if saved else "",
                                       session().client.workspace if saved else "",   # whose Style Library
                                       base_dir=base_dir)
        except sld_import.ApplyError as e:
            self._message(label, str(e), "error")
            return False
        if self._applied and self._applied[1] is not label:
            self._applied[1].hide()                     # only the last apply has an Undo
        self._applied = (applied, label)
        when = QLocale().toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        text = escape(f"Applied to {layer.name()} at {when} as “{name}”.")
        if applied.warnings:
            text += "<br>" + "<br>".join(escape(w) for w in applied.warnings)
        level = "warning" if applied.warnings else "ok"
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setStyleSheet(f"color: {color(level)};")
        label.setText(f'{text} <a href="undo">Undo</a>')
        label.show()
        return True

    def undo_apply(self, _link=""):
        """Put back the style the layer had before the last Apply."""
        if not self._applied:
            return False
        applied, label = self._applied
        self._applied = None
        layer = QgsProject.instance().mapLayer(applied.layer_id)
        if layer is None:
            self._message(label, "The layer is no longer in the project.", "error")
            return False
        if not sld_import.undo(layer, applied):
            self._message(label, f"Couldn't undo: “{applied.previous}” is no longer in {layer.name()}'s style "
                                 "list. Choose a style in Layer Properties → Style.", "error")
            return False
        earlier = "the style it had before" if applied.before is not None else f"its style “{applied.previous}”"
        self._message(label, f"Undone: {layer.name()} has {earlier} back.", "ok")
        return True

    # ── SLD checks ──────────────────────────────────────────────────────────

    def _fix_button(self, editor, label):
        button = QPushButton("Replace markers")
        button.setToolTip("Replace the markers the web map can't draw with the closest ones it can")
        button.clicked.connect(lambda: self._replace_marks(editor, label, button))
        button.hide()
        return button

    def _check(self, editor, label, fix_button, strict=True, base_dir=None):
        """(ok, warnings, icons) for the SLD in the editor; shows what stops it. Strict (a new style)
        is stopped by warnings too; an existing style is only stopped by what Graph would reject.
        SVG files on this computer are uploaded with the style when Graph stores icons, so they're
        checked as Graph will get them; one Graph would refuse stops it either way. `base_dir`: the
        folder of an SLD opened from a file, where its icons are."""
        found, checked = icons.for_graph(editor.toPlainText(), session().stores_icons, base_dir)
        errors, warnings = sld_check.check(checked)
        if strict:
            errors = found.problems() + errors
        else:
            # A style already on Graph may name SVG files on Graph's server (symbols/pin.svg,
            # file:/var/geoserver/…): as before icons were uploaded, they're left as they are.
            errors = found.problems(missing=False) + errors
            warnings = [f"{name}: not on this computer, left as it is in the style"
                        for name, _ in found.missing] + warnings
            found = found.without_missing()
        fix_button.setVisible(bool(sld_check.replace_marks(editor.toPlainText())[1]))
        blocking = errors + warnings if strict else errors
        if blocking:
            self._message(label, "\n".join(blocking), "error")
        return not blocking, warnings, found

    def _replace_marks(self, editor, label, fix_button):
        body, replaced = sld_check.replace_marks(editor.toPlainText())
        editor.setPlainText(body)
        fix_button.hide()
        self._message(label, f"Replaced {sld_check.describe(replaced)}. Check the style, then save it.", "info")

    @staticmethod
    def _message(label, text, level):
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setStyleSheet(f"color: {color(level)};")
        label.setText(text)
        label.show()


def _same_text(a, b):
    """The same text, whatever its line endings (the editor shows a CRLF body with LF)."""
    return a.replace("\r\n", "\n").strip() == (b or "").replace("\r\n", "\n").strip()
