"""Graph's Layer Status pane: Details (name, status, styles, use cases, and a raster's map popup)
and Unpublish, for the selected layer. (Access has its own tab in the dock, as in Graph.)"""

from dataclasses import replace
from html import escape

from qgis.PyQt.QtCore import QLocale, Qt, QTime, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QHBoxLayout,
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import icons, popup, rules, sld_check
from ..core.client import GraphError
from ..core.popup import FTL_KEYWORD
from ..core.style_export import StyleExporter
from .keyword_picker import KeywordPickerDialog
from .popup_diff import PopupDiffDialog
from .popup_template import PopupTemplateDialog, template_text
from .session import busy, session
from .style import color, error_label, muted_label, muted_style, section_label, status_color
from .style_picker import StylePickerDialog


class LayerDetails(QWidget):
    unpublish_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layer = None
        self._styles = {}            # layer name -> {"default", "styles"}, until the next refresh
        self._details = {}           # layer name -> Graph's layer details (use cases, map popup), until the next refresh
        self._popup_errors = {}      # layer name -> why Graph refused the last template
        self._failed = {}            # ("styles" or "details", layer name) -> GraphError, while selected

        heading = QLabel("Layer Status")
        heading.setStyleSheet("font-weight: 600;")
        intro = muted_label("Status and configuration for the selected layer.")

        # Details tab
        self.full_name = QLabel()
        self.full_name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.full_name.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.edit_style_button = QPushButton("Edit")
        self.edit_style_button.clicked.connect(self._edit_style)
        styles_header = QHBoxLayout()
        styles_header.addWidget(section_label("Styles"))
        styles_header.addStretch(1)
        styles_header.addWidget(self.edit_style_button)
        self.styles_list = QLabel()
        self.styles_list.setWordWrap(True)
        self.styles_list.setTextFormat(Qt.TextFormat.RichText)
        self.style_message = error_label()

        self.keywords_caption = section_label("Use cases")
        self.edit_keywords_button = QPushButton("Edit")
        self.edit_keywords_button.clicked.connect(self._edit_keywords)
        keywords_header = QHBoxLayout()
        keywords_header.addWidget(self.keywords_caption)
        keywords_header.addStretch(1)
        keywords_header.addWidget(self.edit_keywords_button)
        self.keywords_list = QLabel()
        self.keywords_list.setWordWrap(True)
        self.keywords_note = muted_label()
        self.keywords_message = error_label()

        details = QVBoxLayout()
        details.addWidget(section_label("Name"))
        details.addWidget(self.full_name)
        details.addSpacing(8)
        details.addWidget(section_label("Status"))
        details.addWidget(self.status)
        details.addSpacing(8)
        details.addLayout(styles_header)
        details.addWidget(self.styles_list)
        details.addWidget(self.style_message)
        details.addSpacing(8)
        details.addLayout(keywords_header)
        details.addWidget(self.keywords_list)
        details.addWidget(self.keywords_note)
        details.addWidget(self.keywords_message)
        self.popup_box = QWidget()
        popup_layout = QVBoxLayout(self.popup_box)
        popup_layout.setContentsMargins(0, 8, 0, 0)
        self.edit_popup_button = QPushButton("Edit…")
        self.edit_popup_button.clicked.connect(self._edit_popup)
        popup_header = QHBoxLayout()
        popup_header.addWidget(section_label("Map popup"))
        popup_header.addStretch(1)
        popup_header.addWidget(self.edit_popup_button)
        self.popup_summary = QLabel()
        self.popup_note = muted_label("What the web map shows when someone clicks the layer.")
        self.popup_message = error_label()
        popup_layout.addLayout(popup_header)
        popup_layout.addWidget(self.popup_summary)
        popup_layout.addWidget(self.popup_note)
        popup_layout.addWidget(self.popup_message)
        details.addWidget(self.popup_box)
        details.addStretch(1)
        details_content = QWidget()
        details_content.setLayout(details)
        details_page = QScrollArea()       # the dock can be short; the Details scroll instead of clipping
        details_page.setWidgetResizable(True)
        details_page.setFrameShape(QFrame.Shape.NoFrame)
        details_page.setWidget(details_content)

        # Unpublish tab
        warning = QLabel("Unpublishing removes the layer from the server for good. This cannot be undone.")
        warning.setWordWrap(True)
        self.unpublish_button = QPushButton("Unpublish Layer")
        self.unpublish_button.setStyleSheet(f"color: {color('error')};")
        self.unpublish_button.clicked.connect(self.unpublish_requested)
        unpublish = QVBoxLayout()
        unpublish.addWidget(warning)
        unpublish.addWidget(self.unpublish_button, 0, Qt.AlignmentFlag.AlignLeft)
        unpublish.addStretch(1)
        unpublish_page = QWidget()
        unpublish_page.setLayout(unpublish)

        self.tabs = QTabWidget()
        self.tabs.addTab(details_page, "Details")
        self.tabs.addTab(unpublish_page, "Unpublish")

        placeholder = muted_label("Select a layer to see its status and configuration.")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack = QStackedWidget()
        self.stack.addWidget(placeholder)
        self.stack.addWidget(self.tabs)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(heading)
        layout.addWidget(intro)
        layout.addWidget(self.stack, 1)

    def forget_styles(self):
        """Drop cached styles, use cases and map popups (after a refresh)."""
        self._styles = {}
        self._details = {}
        self._failed = {}

    def set_layer(self, layer):
        """Show `layer` (a dict from session().layers), or the placeholder for None."""
        changed = layer is None or self.layer is None or layer["name"] != self.layer["name"]
        self.layer = layer
        if changed:
            self._failed = {}                    # selected again: ask the server again
            self.style_message.hide()
            self.keywords_message.hide()
            self.popup_message.hide()
        if layer is None:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        self.full_name.setText(self._full_name())
        label = layer["status"]
        text = f'<span style="color:{status_color(label)}">●</span>&nbsp;{escape(label)}'
        if label == "Failed":
            text += "<br>" + escape(layer["reason"] or "The server gave no reason.")
        elif label == "Pending":
            text += f'<br><span style="{muted_style()}">The server is still setting up this layer.</span>'
        self.status.setText(text)
        self._show_styles()
        self._show_keywords()
        self._show_popup()

    def _full_name(self):
        workspace = self.layer.get("workspace")
        return f"{workspace}:{self.layer['name']}" if workspace else self.layer["name"]

    def _read(self, kind, cache, fetch, reload):
        """The selected layer's `kind` ("styles" or "details") from `cache`, read with `fetch(name)`
        when missing or on `reload`. A failed read is remembered too, until another layer is
        selected or a refresh: the 10 s refresh redraws the pane, and each read blocks QGIS for up
        to a minute when the server doesn't answer."""
        name = self.layer["name"]
        key = (kind, name)
        if not reload and key in self._failed:
            raise self._failed[key]
        if reload or name not in cache:
            try:
                with busy():
                    cache[name] = fetch(name)
            except GraphError as e:
                self._failed[key] = e
                raise
            self._failed.pop(key, None)
        return cache[name]

    def _layer_styles(self, reload=False):
        return self._read("styles", self._styles, session().client.layer_styles, reload)

    def _show_styles(self):
        try:
            styles = self._layer_styles()
        except GraphError as e:
            self.styles_list.setText(f'<span style="{muted_style()}">Couldn\'t load the styles.</span>')
            self._message(f"Couldn't load the styles: {e}", "error")
            self.edit_style_button.setEnabled(False)
            return
        self.edit_style_button.setEnabled(True)
        if not styles["styles"]:
            self.styles_list.setText(f'<span style="{muted_style()}">No styles assigned.</span>')
            return
        self.styles_list.setText("<br>".join(
            escape(s) + (f' <span style="{muted_style()}">(default)</span>' if s == styles["default"] else "")
            for s in styles["styles"]))

    def _edit_style(self):
        client = session().client
        kind = self.layer["type"].lower()
        try:
            with busy():
                workspace_styles = client.workspace_info()["styles"]
        except GraphError as e:
            self._message(f"Couldn't load the workspace styles: {e}", "error")
            return
        current = self._styles.get(self.layer["name"], {}).get("default", "")
        picker = StylePickerDialog(workspace_styles, current, kind, self)
        if not picker.exec():
            return
        name = self.layer["name"]
        replaced, uploaded = [], []
        try:
            with busy():
                if picker.qgis_layer is not None:
                    ok, sld, replaced = StyleExporter.export(picker.qgis_layer)
                    if not ok:
                        raise GraphError(f"the QGIS style couldn't be converted to SLD: {sld}")
                    found, checked = icons.for_graph(sld, session().stores_icons)
                    problems = found.problems() + sld_check.problems(checked)
                    if problems:
                        raise GraphError(" ".join(problems))
                    sld, uploaded = icons.upload(client, sld, found, timeout_s=icons.WINDOW_TIMEOUT_S)
                    style = client.create_unique_style(name, sld)
                else:
                    style = picker.chosen
                    if style == current:
                        return
                client.set_layer_style(kind, name, style)
                self._layer_styles(reload=True)
        except GraphError as e:
            self._message(f"The default style could not be updated: {e}", "error")
            return
        self._show_styles()
        when = QLocale().toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        note = f" Markers the web map can't draw were replaced: {sld_check.describe(replaced)}." if replaced else ""
        if uploaded:
            note += f" Uploaded {icons.count_text(len(uploaded))} with it."
        self._message(f"Default style set to {style} at {when}.{note}", "ok")

    # ── use cases ───────────────────────────────────────────────────────────

    def _layer_detail(self, reload=False):
        return self._read("details", self._details, session().client.layer_detail, reload)

    def _layer_keywords(self, reload=False):
        """The layer's keywords as Graph reports them (rasters and vectors alike)."""
        return self._layer_detail(reload)["keywords"]

    def _show_keywords(self):
        try:
            keywords = self._layer_keywords()
        except GraphError as e:
            self.keywords_caption.setText("USE CASES")
            self.keywords_list.setText("")
            self.keywords_note.hide()
            self._message(f"Couldn't load the use cases: {e}", "error", self.keywords_message)
            self.edit_keywords_button.setEnabled(False)
            return
        self.edit_keywords_button.setEnabled(True)
        self.keywords_caption.setText(f"USE CASES ({len(keywords)})")
        self.keywords_list.setText(", ".join(rules.short_label(k) for k in rules.ordered_keywords(keywords)))
        self.keywords_list.setVisible(bool(keywords))
        self.keywords_note.setText("" if keywords else "No use cases set.")
        self.keywords_note.setVisible(not keywords)

    def _edit_keywords(self):
        current = self._layer_keywords()
        has_template = self._has_popup()
        locked = {FTL_KEYWORD: "Kept while the layer has a map popup: without it, the web map doesn't show "
                               "the popup."} if has_template else {}
        name, kind = self.layer["name"], self.layer["type"].lower()
        known = self._stores_ftl()
        picker = KeywordPickerDialog(current, self, locked, kind=kind, has_template=has_template if known else None)
        if not picker.exec():
            return
        # Graph's keyword update replaces the whole list and doesn't add GeoTIFF back, so it's kept
        # whenever the layer has a map popup, whatever the picker returned.
        keywords = rules.with_popup_keyword(picker.chosen, has_template or FTL_KEYWORD in picker.chosen)
        try:
            with busy():
                session().client.set_layer_keywords(kind, name, keywords)
                self._layer_keywords(reload=True)
        except GraphError as e:
            self._message(f"The use cases could not be updated: {e}", "error", self.keywords_message)
            return
        self._show_keywords()
        when = QLocale().toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        self._message(f"Use cases saved at {when}.", "ok", self.keywords_message)

    # ── map popup ───────────────────────────────────────────────────────────

    def _has_popup(self):
        try:
            return bool(self._layer_detail()["ftl"].strip())
        except GraphError:
            return False

    def _stores_ftl(self):
        """Whether Graph reports the layer's template at all (older Graphs don't)."""
        try:
            return self._layer_detail()["stores_ftl"]
        except GraphError:
            return False

    def _show_popup(self):
        """Rasters only, as on the Publish tab, and only on a Graph that stores map popups."""
        try:
            detail = self._layer_detail()
        except GraphError:
            self.popup_box.hide()               # the use cases already say Graph didn't answer
            return
        self.popup_box.setVisible(self.layer["type"].lower() == "raster" and detail["stores_ftl"])
        ftl = detail["ftl"]
        lines_count = len(ftl.splitlines())
        self.popup_summary.setText(f"Template · {lines_count} line{'' if lines_count == 1 else 's'}" if ftl.strip()
                                   else "None: the web map's default popup")

    def _popup_classes(self):
        """The classes of the layer's default Graph style, for Generate."""
        style = self._layer_styles().get("default", "")
        if not style:
            return popup.Classes(popup.VALUE, warnings=["the layer has no default style on the server"])
        try:
            with busy():
                return popup.classes_from_style(session().client.style(style)["body"])
        except GraphError as e:
            return popup.Classes(popup.VALUE, warnings=[f"couldn't read the style {style}: {e}"])

    def _edit_popup(self):
        """The Map Popup window on the template Graph has now, then Replace Map Popup? with the
        changes; Back to Editing returns to the window as it was left."""
        name = self.layer["name"]
        try:
            detail = self._layer_detail(reload=True)                 # the template as it is now
            styles = self._layer_styles()
        except GraphError as e:
            self._message(f"Couldn't load the map popup: {e}", "error", self.popup_message)
            return
        current = detail["ftl"]
        info = {"nodata": None, "type": "Float32", "bands": 1, "min": None, "max": None}   # as Graph stores rasters
        settings, nodata = popup.settings_from_template(current) or (popup.PopupSettings(popup.GENERATE), [])
        info["nodata"] = nodata or None              # all of them: Generate starts from what Graph's template was made with
        if current.strip():
            settings = replace(settings, mode=popup.CUSTOM, text=current)
        classes = self._popup_classes() if styles.get("default") else popup.Classes(popup.VALUE)
        title = popup.template_title(current, name)
        while True:
            dialog = PopupTemplateDialog(settings, classes, title, info, detail["keywords"], self,
                                         self._popup_errors.get(name, ""), published=(name, current))
            if not dialog.exec():
                return
            settings = dialog.settings
            text = template_text(settings, classes, title, info)[0]
            if not text.strip():
                return
            if text == current:
                self._message("No changes: the map popup is as the server has it.", "ok", self.popup_message)
                return
            review = PopupDiffDialog(name, self.layer.get("workspace", ""), current, text, self)
            if review.exec():
                break
        try:
            with busy():
                saved = session().client.set_layer_ftl(name, text)
        except GraphError as e:
            self._popup_errors[name] = str(e)
            self._message(f"The map popup could not be replaced: {e}. Edit… shows where.", "error",
                          self.popup_message)
            return
        self._popup_errors.pop(name, None)
        detail.update(ftl=saved["ftl"], keywords=saved["keywords"] or detail["keywords"])
        self._show_keywords()
        self._show_popup()
        when = QLocale().toString(QTime.currentTime(), QLocale.FormatType.ShortFormat)
        self._message(f"Map popup replaced at {when}.", "ok", self.popup_message)

    def _message(self, text, level, label=None):
        label = label or self.style_message
        label.setStyleSheet(f"color: {color(level)};")
        label.setText(text)
        label.show()
