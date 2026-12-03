"""The dock's Publish tab, following Graph's two publish forms:

  Raster  Name*, Title (optional), SRS, Style*, Use cases, Popup template
  Vector  Name*, Title*, Style*, Source EPSG, Target EPSG, Target Table, GeoPackage Layer, Use cases

The layer to publish is picked from the QGIS project; its kind picks the form (the Raster/Vector
switch narrows the layer list). Core fields are on the left, options on the right, as in Graph.
Publish asks "Commit Publish?" with a summary first, then shows the progress in place.
The form follows the layer clicked in the QGIS Layers panel, switching between the raster and
vector forms.
"""

import time
from html import escape

from qgis.core import Qgis, QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QFontDatabase, QGuiApplication
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QPlainTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import checks, icons, popup, raster_source, rules, settings, sld_check, sld_import, vector_source
from ..core.client import GraphError, epsg_code
from ..core.publish_log import duration
from ..core.publisher import STEP_LABELS, STEPS, PublishJob, PublishTask
from ..core.style_export import StyleExporter
from . import brand, report
from .add_to_map import add_to_map
from .keyword_picker import UseCasesField
from .popup_template import PopupTemplateField
from .session import session
from .style import (chip, chip_style, color, divider, error_label, line, lines, muted_label, section_label,
                    set_row_visible)

QGIS_STYLE = "This layer's QGIS style"
RASTER_SRS = "EPSG:3857"       # the only CRS Graph accepts for uploaded rasters
TARGET_EPSG = "3857"
SLOW_STEP_S = 120                  # after this long, say that Graph's step can take several minutes
SERVICE_PROVIDERS = {"wms", "arcgismapserver"}     # WMS/WMTS/XYZ and ArcGIS map services: pictures, not data
FORM_SPACING = 12            # between a field's label and the field (macOS's default is ~2 px)
FTL_KEYWORD = popup.FTL_KEYWORD


def publishable(layer):
    """Whether the Publish tab can take this layer (for following the QGIS Layers panel)."""
    if isinstance(layer, QgsVectorLayer):
        return layer.isSpatial()
    if isinstance(layer, QgsRasterLayer):
        return layer.providerType() not in SERVICE_PROVIDERS
    return False


_ORPHANS = set()        # publishes still running after their tab was closed (signed out, switched server)


def _remember(task):
    """What a publish leaves for the Layers tab: the layer's title, under the server it was
    published to (not the session's: the user may have signed out or switched server since)."""
    if task.may_have_published:
        settings.remember_title(task.client.server_url, task.job.name, task.job.title)


def _orphan_finished(task):
    _ORPHANS.discard(task)
    _remember(task)


class PublishTab(QWidget):
    view_status = pyqtSignal(str)      # layer name: show it in the Layers tab

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.task = None                 # the publish this page shows (Stop, progress, result)
        self._background = set()         # earlier publishes still checking Graph's map (Publish another)
        self._task_slots = {}            # running task -> [(signal, slot)] this tab connected to it
        self._checks = []
        self._azure_key = ""
        self._azure_input_layer = ""
        self._last_layer_id = None
        self._job = None
        self._failure = None             # (error, step, layer summary) of the last failed publish
        self._spare_styles = {}          # job.style_key() -> style a failed publish made from it (Graph can't delete styles)
        self._attempted = False          # Publish was clicked: show what's missing
        self._watched = None             # the vector layer whose selection the form follows
        self._selection_timer = QTimer(self)     # selecting on the map fires often: check once it settles
        self._selection_timer.setSingleShot(True)
        self._selection_timer.setInterval(300)
        self._selection_timer.timeout.connect(self._on_selection_changed)
        self._pending_layer = None       # clicked in the Layers panel while the form wasn't showing
        self._styled = None              # the layer whose style the form follows
        self._styled_manager = None      # and its style manager (switching styles in its list)
        self._style_timer = QTimer(self)         # a style edit fires often: check once it settles
        self._style_timer.setSingleShot(True)
        self._style_timer.setInterval(300)
        self._style_timer.timeout.connect(self._on_style_changed)
        self._style_version = 0          # counts the followed layer's style changes
        self._applied_cache = None       # (layer id, its APPLIED property, _style_version) -> _applied_style
        self._graph_bodies = {}          # Graph style -> its body now (None: unreadable), for applied styles
        # The Graph style applied to the layer from the Styles tab: (style, unchanged, changed where:
        # "qgis" or "graph"); ("", False, "") when there's none, or it's not in this Style Library.
        self._applied_style = ("", False, "")
        self._style_key = None           # (layer id, style, unchanged): the Style was last chosen for it
        self._style_picked = False       # the Style was chosen for the applied Graph style
        self._hand_picked = False        # the Style was chosen by hand for the followed layer: kept for it
        self._style_classes = {}         # Graph style name -> popup.Classes read from its SLD

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_form())
        self.stack.addWidget(self._build_progress())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack, 1)
        layout.addWidget(divider())
        layout.addLayout(self._build_actions())

        self._session = session()            # detach() disconnects from this one, even if replaced since
        self._detached = False
        self._session.changed.connect(self._on_session_changed)
        self._session.styles_changed.connect(self._fill_styles)
        self._session.layers_changed.connect(self._validate)
        iface.currentLayerChanged.connect(self._follow_layer)
        if publishable(iface.activeLayer()):            # clicked before the tab existed
            self._pending_layer = iface.activeLayer()
        self._fill_styles()
        self._set_page("form")
        self._on_session_changed()

    def detach(self):
        """Stop following the session, the project's layers and QGIS, before the tab is deleted.
        A tab that's gone but not yet deleted must not react: its layer box follows the project, and
        each layer change would check the layer against Graph (network requests) for nothing.
        Safe to call twice."""
        if self._detached:
            return
        self._detached = True
        for signal, slot in ((self._session.changed, self._on_session_changed),
                             (self._session.styles_changed, self._fill_styles),
                             (self._session.layers_changed, self._validate),
                             (self.layer.layerChanged, self._on_layer_changed),
                             (self.iface.currentLayerChanged, self._follow_layer)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._watch_selection(None)
        self._watch_style(None)
        self._selection_timer.stop()
        self._style_timer.stop()
        self._tick.stop()
        self._release_tasks()

    def _release_tasks(self):
        """Publishes still running when the tab goes (signed out, switched server): unbound from the
        tab, whose widgets are about to be deleted. They carry on, and when they end only the
        layer's title is kept, for the server they published to."""
        for task, slots in self._task_slots.items():
            for signal, slot in slots:
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
            _ORPHANS.add(task)                   # kept alive (and its title remembered) until it ends
            task.taskCompleted.connect(lambda task=task: _orphan_finished(task))
            task.taskTerminated.connect(lambda task=task: _orphan_finished(task))
        self._task_slots = {}
        self._background = set()
        self.task = None

    # ── form ────────────────────────────────────────────────────────────────

    def _build_form(self):
        self.heading = QLabel()
        self.heading.setStyleSheet("font-weight: 600;")
        self.kind_buttons = {}
        kinds = QButtonGroup(self)
        kind_row = QHBoxLayout()
        kind_row.setSpacing(4)
        for kind in ("raster", "vector"):
            button = QToolButton()
            button.setText(kind.capitalize())
            button.setCheckable(True)
            button.setStyleSheet(chip_style())
            button.clicked.connect(lambda _checked, k=kind: self._choose_kind(k))
            kinds.addButton(button)
            self.kind_buttons[kind] = button
            kind_row.addWidget(button)
        top = QHBoxLayout()
        top.addWidget(self.heading, 1)
        top.addLayout(kind_row)

        self.layer = QgsMapLayerComboBox()
        self.layer.setFilters(Qgis.LayerFilters(Qgis.LayerFilter.HasGeometry | Qgis.LayerFilter.RasterLayer))
        self.layer.setAllowEmptyLayer(True)
        self.layer.layerChanged.connect(self._on_layer_changed)
        self.source_label = muted_label()

        self.data_in_place = QRadioButton("Use it where it is, in the server's cloud storage (no upload)")
        self.data_upload = QRadioButton("Upload a copy to the server")
        self.data_in_place.setChecked(True)
        self.data_in_place.toggled.connect(self._validate)
        data_box = QVBoxLayout()
        data_box.setContentsMargins(0, 0, 0, 0)
        data_box.setSpacing(2)
        data_box.addWidget(self.data_in_place)
        data_box.addWidget(self.data_upload)
        self.data_row = QWidget()
        self.data_row.setLayout(data_box)

        # Core fields (left column)
        self.name = QLineEdit()
        self.name.setPlaceholderText("e.g. natura2000-sites")
        self.name.textChanged.connect(self._validate)
        self.name_hint = QLabel()
        self.name_hint.setWordWrap(True)
        self.title = QLineEdit()
        self.title.textChanged.connect(self._validate)
        self.title_hint = QLabel()
        self.title_hint.setWordWrap(True)
        self.title_label = QLabel()
        self.srs = QLineEdit(RASTER_SRS)
        self.srs.textChanged.connect(self._validate)
        self.srs_hint = muted_label()
        self.source_srid = QLineEdit()
        self.source_srid.setPlaceholderText("from the file")
        self.source_srid.setToolTip("The data's CRS, as a bare EPSG code. Filled in from the QGIS layer.")
        self.source_srid.textChanged.connect(self._validate)
        self.target_srid = QLineEdit(TARGET_EPSG)
        self.target_srid.setToolTip("The CRS the server stores and serves the layer in, as a bare EPSG code.")
        self.target_srid.textChanged.connect(self._validate)
        self.epsg_hint = QLabel()
        self.epsg_hint.setWordWrap(True)
        self.style_combo = self._style_search()
        self.style_combo.currentIndexChanged.connect(self._validate)
        self.style_combo.activated.connect(self._on_style_chosen)   # by hand only
        self.style_hint = QLabel()
        self.style_hint.setWordWrap(True)
        self.style_hint.setTextFormat(Qt.TextFormat.RichText)      # line() without a colour has no tag to detect

        core = QFormLayout()
        core.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        core.setHorizontalSpacing(FORM_SPACING)
        core.addRow(self._required("Name"), self.name)
        core.addRow("", self.name_hint)
        core.addRow(self.title_label, self.title)
        core.addRow("", self.title_hint)
        self.srs_label = QLabel("SRS")
        core.addRow(self.srs_label, self.srs)
        core.addRow("", self.srs_hint)
        epsg = QHBoxLayout()
        epsg.setContentsMargins(0, 0, 0, 0)
        epsg.addWidget(QLabel("Source"))
        epsg.addWidget(self.source_srid, 1)
        epsg.addSpacing(8)
        epsg.addWidget(QLabel("Target"))
        epsg.addWidget(self.target_srid, 1)
        self.epsg_row = QWidget()
        self.epsg_row.setLayout(epsg)
        self.epsg_label = QLabel("EPSG")
        core.addRow(self.epsg_label, self.epsg_row)
        core.addRow("", self.epsg_hint)
        core.addRow(self._required("Style"), self.style_combo)
        core.addRow("", self.style_hint)
        self._core = core

        # Options (right column)
        self.target_table = QLineEdit()
        self.target_table.textChanged.connect(self._validate)
        self.target_table_hint = muted_label()
        self.input_layer = QLineEdit()
        self.input_layer_hint = muted_label("Only needed when the GeoPackage has more than one layer.")
        self.use_cases = UseCasesField(lambda: (self.kind(), self._has_template()))
        self.use_cases.setToolTip("Selected use cases are attached to the layer.")
        self.use_cases.changed.connect(self._validate)
        self.use_cases_hint = muted_label("Selected use cases are attached to the layer.")
        self.selected_only = QCheckBox()
        self.selected_only.setToolTip("Publish only the features selected on the map")
        self.selected_only.toggled.connect(lambda _on: self._recheck(selection_only=True))
        self.popup = PopupTemplateField(self._popup_context)
        self.popup.setToolTip("What the web map shows when someone clicks the layer")
        self.popup.changed.connect(self._on_popup_changed)
        self._ftl_support = {}            # server -> whether its Graph stores map popups (task 3211)
        self._style_icons = icons.StyleIcons()   # SVG icons of the layer's QGIS style, uploaded with it
        # (layer id, checks, icons) of the last QGIS style check: a selection doesn't change the
        # style, so a recheck for a selection reuses it instead of exporting the style and its icons.
        self._style_check = None
        # (layer id, the features scanned, (invalid, empty, scanned)) of the last geometry check: a
        # style edit or a selection doesn't change the features, so a recheck for one reuses it.
        self._geometry_scan = None
        self._recheck_for = ""           # while checking again for a "style" edit or a "selection"

        options = QFormLayout()
        options.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        options.setHorizontalSpacing(FORM_SPACING)
        self.target_table_label = QLabel("Target Table")
        options.addRow(self.target_table_label, self.target_table)
        options.addRow("", self.target_table_hint)
        self.input_layer_label = QLabel("GeoPackage Layer")
        options.addRow(self.input_layer_label, self.input_layer)
        options.addRow("", self.input_layer_hint)
        self.selected_only_label = QLabel("Features")
        options.addRow(self.selected_only_label, self.selected_only)
        options.addRow("Use cases", self.use_cases)
        options.addRow("", self.use_cases_hint)
        self.popup_label = QLabel("Map popup")
        options.addRow(self.popup_label, self.popup)
        self.data_label = QLabel("Data")
        options.addRow(self.data_label, self.data_row)
        self._options = options

        # Checks (full width)
        self.checks_label = QLabel()
        self.checks_label.setWordWrap(True)
        self.checks_label.setTextFormat(Qt.TextFormat.RichText)
        self.checks_details = muted_label()
        self.checks_details.setTextFormat(Qt.TextFormat.RichText)
        self.checks_details.hide()
        self.details_button = QToolButton()
        self.details_button.setText("Details")
        self.details_button.setAutoRaise(True)
        self.details_button.setCheckable(True)
        self.details_button.toggled.connect(self.checks_details.setVisible)
        checks_row = QHBoxLayout()
        checks_row.addWidget(section_label("Checks"))
        checks_row.addWidget(self.checks_label, 1)
        checks_row.addWidget(self.details_button, 0, Qt.AlignmentFlag.AlignTop)

        layer_form = QFormLayout()
        layer_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layer_form.addRow(self._required("Layer"), self.layer)
        layer_form.addRow("", self.source_label)

        columns = QGridLayout()
        columns.setHorizontalSpacing(24)
        columns.setColumnStretch(0, 1)
        columns.setColumnStretch(1, 1)
        columns.addLayout(core, 0, 0, Qt.AlignmentFlag.AlignTop)
        columns.addLayout(options, 0, 1, Qt.AlignmentFlag.AlignTop)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addLayout(layer_form)
        layout.addLayout(columns)
        layout.addLayout(checks_row)
        layout.addWidget(self.checks_details)
        layout.addStretch(1)
        return page

    @staticmethod
    def _required(text):
        return QLabel(f"{text} *")

    def _build_progress(self):
        """While publishing: the bar, each step with its time (the running one counting up), and
        the log. Once the layer is published: the result instead of the bar."""
        page = QWidget()
        self.progress_title = QLabel()
        self.progress_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        self.progress_step = muted_label()
        self.progress_steps = QLabel()
        self.progress_steps.setTextFormat(Qt.TextFormat.RichText)
        self.progress_error = error_label()
        self.progress_error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.log_toggle = QToolButton()
        self.log_toggle.setText("Log")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.log_toggle.setStyleSheet("QToolButton { border: none; font-weight: 600; }")
        self.log_toggle.toggled.connect(self._show_log)
        self.log_copy = QToolButton()
        self.log_copy.setIcon(QgsApplication.getThemeIcon("/mActionEditCopy.svg"))
        self.log_copy.setAutoRaise(True)
        self.log_copy.setToolTip("Copy the log")
        self.log_copy.clicked.connect(self._copy_log)
        log_row = QHBoxLayout()
        log_row.addWidget(self.log_toggle)
        log_row.addStretch(1)
        log_row.addWidget(self.log_copy)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setMinimumHeight(120)
        self.log_view.hide()
        self._log_lines = 0                  # lines of the task's log already shown

        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.progress_title)
        layout.addWidget(self.progress_bar)
        layout.addWidget(self.progress_step)
        layout.addWidget(self.progress_steps)
        layout.addWidget(self.progress_error)
        layout.addLayout(log_row)
        layout.addWidget(self.log_view, 1)
        layout.addStretch(1)

        self._tick = QTimer(self)            # the running step's time and new log lines, every second
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh_progress)
        return page

    def _build_actions(self):
        self.form_error = error_label()
        self.view_status_button = QPushButton("View Status")
        self.view_status_button.setToolTip("Show the layer in the Layers tab")
        self.view_status_button.clicked.connect(lambda: self.view_status.emit(self._job.name))
        self.add_to_map_button = QPushButton("Add to map")
        self.add_to_map_button.clicked.connect(self._add_result_to_map)
        self.again_button = QPushButton("Publish another")
        self.again_button.clicked.connect(self._back_to_form)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setToolTip("Stop publishing. Once the server has the layer, it carries on: the plugin "
                                    "only stops waiting")
        self.stop_button.clicked.connect(self._stop)
        self.report_button = QPushButton("Report this problem")
        self.report_button.setToolTip(f"Email the error details to {brand.CONTACT}")
        self.report_button.clicked.connect(self._report_failure)
        self.copy_button = QPushButton("Copy details")
        self.copy_button.setToolTip("Copy the error details, to paste into any email")
        self.copy_button.clicked.connect(self._copy_failure)
        self.publish_button = QPushButton("Publish")
        self.publish_button.setObjectName("publish")
        self.publish_button.setDefault(True)
        self.publish_button.clicked.connect(self._publish)
        font = self.publish_button.font()
        font.setBold(True)
        self.publish_button.setFont(font)
        self.publish_button.setStyleSheet(
            f"QPushButton#publish:enabled {{ background: {brand.accent()}; color: white; border: none;"
            " border-radius: 4px; padding: 4px 18px; }")

        row = QHBoxLayout()
        row.addWidget(self.form_error, 1)
        row.addStretch(0)
        for b in (self.stop_button, self.report_button, self.copy_button, self.view_status_button,
                  self.add_to_map_button, self.again_button, self.publish_button):
            row.addWidget(b)
        return row

    def _set_page(self, page, running=False):
        on_form = page == "form"
        self.stack.setCurrentIndex(0 if on_form else 1)
        self.publish_button.setVisible(on_form)
        self.form_error.setVisible(on_form and bool(self.form_error.text()))
        self.view_status_button.setVisible(False)
        self.add_to_map_button.setVisible(False)
        self.add_to_map_button.setEnabled(True)
        self.report_button.setVisible(False)
        self.copy_button.setVisible(False)
        self.copy_button.setText("Copy details")
        self.again_button.setVisible(not on_form and not running)
        self.stop_button.setVisible(not on_form and running)
        self.stop_button.setEnabled(True)

    # ── session ─────────────────────────────────────────────────────────────

    def _on_session_changed(self):
        self._ftl_support = {server: known for server, known in self._ftl_support.items() if known is not None}
        if self.stack.currentIndex() == 0 and self.layer.currentLayer() is not None:
            self._on_layer_changed(self.layer.currentLayer())   # in-place option depends on the account
        else:
            self._validate()

    def _style_search(self):
        """The Style box: typing lists the styles whose name contains the text. Only a listed
        style can be chosen; text that names none is put back to the chosen style."""
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.lineEdit().setPlaceholderText("Search styles")
        completer = QCompleter(combo.model(), combo)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        combo.setCompleter(completer)
        combo.lineEdit().editingFinished.connect(
            lambda: combo.setEditText(combo.itemText(combo.currentIndex())))
        return combo

    def _style_name(self):
        """The chosen style as listed (the box's text may be a search)."""
        return self.style_combo.itemText(self.style_combo.currentIndex())

    def _fill_styles(self):
        self._style_classes = {}           # the styles may have been edited
        self._forget_graph_bodies()
        current = self.style_combo.currentData()
        self.style_combo.blockSignals(True)
        self.style_combo.clear()
        self.style_combo.addItem(QGIS_STYLE, "")
        for style in session().styles:
            self.style_combo.addItem(style, style)
        index = self.style_combo.findData(current)
        self.style_combo.setCurrentIndex(max(index, 0))
        self.style_combo.setEditText(self._style_name())
        self.style_combo.blockSignals(False)
        if self.layer.currentLayer() is not None:
            self._follow_applied_style(self.layer.currentLayer())   # the Library may have it now
        self._validate()

    # ── layer and kind ──────────────────────────────────────────────────────

    def kind(self):
        layer = self.layer.currentLayer()
        if isinstance(layer, QgsRasterLayer):
            return "raster"
        if isinstance(layer, QgsVectorLayer):
            return "vector"
        return "raster" if self.kind_buttons["raster"].isChecked() else "vector"

    def _choose_kind(self, kind):
        """The Raster/Vector switch: narrow the layer list, keeping the layer when it fits."""
        self.layer.setFilters(Qgis.LayerFilters(
            Qgis.LayerFilter.RasterLayer if kind == "raster" else Qgis.LayerFilter.HasGeometry))
        if self.layer.currentLayer() is None and self.layer.count() > 1:
            self.layer.setCurrentIndex(1)                        # index 0 is the empty entry
        self._show_kind(kind)

    def _show_kind(self, kind):
        self.kind_buttons[kind].setChecked(True)
        self.heading.setText("Publish a Raster" if kind == "raster" else "Publish a Vector")
        raster = kind == "raster"
        self.title_label.setText("Title" if raster else "Title *")
        self.title.setPlaceholderText("Optional, the name is used when empty" if raster else "")
        for field, visible in ((self.srs, raster), (self.srs_hint, raster), (self.epsg_row, not raster),
                               (self.epsg_hint, not raster)):
            set_row_visible(self._core, field, visible)
        for field, visible in ((self.target_table, not raster), (self.target_table_hint, not raster),
                               (self.popup, raster)):
            set_row_visible(self._options, field, visible)
        self._render_selection()
        self._validate()

    # ── following the QGIS Layers panel ─────────────────────────────────────

    def _follow_layer(self, layer):
        """Select the layer clicked in the QGIS Layers panel, switching to the raster or vector
        form. Layers that can't be published are ignored, so the form keeps its layer. While the
        tab is hidden or shows a publish, the layer is taken when the form shows again."""
        if not publishable(layer):
            return
        self._pending_layer = layer
        self._take_pending_layer()

    def _take_pending_layer(self):
        layer = self._pending_layer
        if layer is None or not self.isVisible() or self.stack.currentIndex() != 0:
            return
        self._pending_layer = None
        try:
            in_project = QgsProject.instance().mapLayer(layer.id()) is layer
        except RuntimeError:                # removed from the project meanwhile
            return
        if in_project:
            self.select_layer(layer)

    def showEvent(self, event):
        super().showEvent(event)
        self._take_pending_layer()
        if self.layer.currentLayer() is not None:
            self._forget_graph_bodies()                     # a style may have been saved meanwhile
            self._follow_applied_style(self.layer.currentLayer())   # applied from the Styles tab
            self._validate()

    def select_layer(self, layer):
        if layer is None:
            return
        if self.layer.currentLayer() is layer:
            self._on_layer_changed(layer)   # setLayer() emits nothing when it's already selected
            return
        self.layer.setFilters(Qgis.LayerFilters(Qgis.LayerFilter.HasGeometry | Qgis.LayerFilter.RasterLayer))
        self.layer.setLayer(layer)

    def _on_layer_changed(self, layer):
        self._attempted = False
        if self._recheck_for != "selection":
            self._style_check = None                    # anything but a selection may change the style
        self._watch_selection(layer if isinstance(layer, QgsVectorLayer) else None)
        self._watch_style(layer)
        if layer is None:
            self._applied_style = ("", False, "")
            self._checks = []
            self._azure_key = ""
            self._style_icons = icons.StyleIcons()
            self._show_kind(self.kind())
            return
        new_layer = layer.id() != self._last_layer_id
        if new_layer:
            self._last_layer_id = layer.id()
            self.selected_only.blockSignals(True)
            self.selected_only.setChecked(False)          # as QGIS's "Save only selected features"
            self.selected_only.blockSignals(False)
            vector_workspace = (session().client.workspace
                                if session().signed_in and isinstance(layer, QgsVectorLayer) else "")
            self.name.setText(rules.name_from_text(layer.name(), vector_workspace))
            self.title.setText(layer.serverProperties().title() or rules.title_from_text(layer.name()))
            self.use_cases.set_selected([])               # as Graph's form: none until chosen
            self.srs.setText(RASTER_SRS)
            self.target_srid.setText(TARGET_EPSG)
            self.source_srid.setText(epsg_code(layer.crs().authid()))
            self.target_table.clear()
            self.popup.reset()                     # emits changed: the hint and GeoTIFF follow
        self._azure_key = self._azure_input_layer = ""
        self._style_icons = icons.StyleIcons()
        if isinstance(layer, QgsVectorLayer):
            self._checks = checks.check_vector(layer, self._selected_only(), self._scan_geometries)
            self._check_vector_in_place(layer, new_layer)
            self._check_qgis_style(layer)
        elif isinstance(layer, QgsRasterLayer):
            self._checks = checks.check_raster(layer)
            self._check_in_place(layer)
            if new_layer:
                self.data_in_place.setChecked(True)
        else:
            self._checks = [checks.Check("error", "This layer type can't be published.")]
        if new_layer or not self.input_layer.text():
            self.input_layer.setText(self._azure_input_layer)
        self._follow_applied_style(layer)
        self._show_kind(self.kind())

    # ── selected features ───────────────────────────────────────────────────

    def _watch_selection(self, layer):
        """Follow the vector layer's selection, so the count and checks stay current."""
        if self._watched is layer:
            return
        if self._watched is not None:
            try:
                self._watched.selectionChanged.disconnect(self._selection_timer.start)
            except (RuntimeError, TypeError):
                pass                        # the layer was removed from the project meanwhile
        self._watched = layer
        if layer is not None:
            layer.selectionChanged.connect(self._selection_timer.start)

    # ── a Graph style applied from the Styles tab ───────────────────────────

    def _watch_style(self, layer):
        """Follow the layer's style, so a style changed in QGIS (Symbology, Labels, or another style
        chosen in its style list) is checked, and published, as it is."""
        if self._styled is layer:
            return
        if self._styled is not None:
            for signal in (self._styled.styleChanged, self._styled.rendererChanged,
                           self._styled_manager.currentStyleChanged):
                try:
                    signal.disconnect(self._on_style_signal)
                except (RuntimeError, TypeError):
                    pass                    # the layer was removed from the project meanwhile
        self._styled = layer
        self._styled_manager = layer.styleManager() if layer is not None else None
        self._applied_cache = None
        self._hand_picked = False
        if layer is not None:
            layer.styleChanged.connect(self._on_style_signal)
            layer.rendererChanged.connect(self._on_style_signal)
            self._styled_manager.currentStyleChanged.connect(self._on_style_signal)

    def _on_style_signal(self, *_):
        self._style_version += 1
        self._style_timer.start()

    def _on_style_changed(self):
        if self._styled is not None and self._styled is self.layer.currentLayer():
            self._recheck()

    def _on_style_chosen(self, _index):
        """A Style chosen by hand stays for this layer, whatever happens to its applied style."""
        self._hand_picked = True
        self._style_picked = False

    def _forget_graph_bodies(self):
        self._graph_bodies = {}
        self._applied_cache = None

    def _graph_body(self, style):
        if style not in self._graph_bodies:
            try:
                self._graph_bodies[style] = session().client.style(style)["body"]
            except GraphError:
                self._graph_bodies[style] = None    # unknown: the QGIS style is published, as it is
        return self._graph_bodies[style]

    def _applied(self, layer):
        """The layer's applied Graph style (see _applied_style), worked out again only when the layer,
        its style, or the note of what was applied changes: not on each selection change."""
        key = (layer.id(), str(layer.customProperty(sld_import.APPLIED, "") or ""), self._style_version)
        if self._applied_cache and self._applied_cache[0] == key:
            return self._applied_cache[1]
        client = session().client
        graph_style, unchanged = sld_import.applied_style(layer, client.workspace if client else "")
        where = ""
        if graph_style not in session().styles:            # deleted, or not in this workspace
            graph_style, unchanged = "", False
        elif not unchanged:
            where = "qgis"
        else:
            body = self._graph_body(graph_style)
            if body is None or sld_import.applied_mark(layer).get("body") != sld_import.body_hash(body):
                unchanged, where = False, "graph"           # saved on Graph since, by anyone
        result = (graph_style, unchanged, where)
        self._applied_cache = (key, result)
        return result

    def _follow_applied_style(self, layer):
        """Choose the Graph style applied to the layer from the Styles tab while the layer still draws
        it as applied and Graph's style is still the one applied: publishing then uses it, instead of
        making a new style from the QGIS one. Chosen again only when the layer or what's applied
        changes, and never once a Style was chosen by hand for this layer."""
        self._applied_style = self._applied(layer)
        graph_style, unchanged, _ = self._applied_style
        key = (layer.id(), graph_style, unchanged)
        if key == self._style_key:
            return
        self._style_key = key
        if self._hand_picked:
            return
        index = self.style_combo.findData(graph_style) if unchanged else -1
        if index > 0:
            self.style_combo.setCurrentIndex(index)
            self._style_picked = True
        elif self._style_picked:
            self.style_combo.setCurrentIndex(0)             # back to the layer's QGIS style
            self._style_picked = False

    def _style_hint(self):
        graph_style, unchanged, where = self._applied_style
        chosen = self.style_combo.currentData()
        if graph_style and unchanged and chosen == graph_style:
            return line("info", f"Applied to this layer from the Styles tab: the server's {graph_style} is used, "
                                "and no new style is made.")
        if graph_style and where == "graph" and not chosen:
            return line("info", f"{graph_style} was applied to this layer, but it has changed on the server since, so "
                                "a new style is made from the layer's QGIS style. Choose "
                                f"{graph_style} to publish the server's style as it is now.")
        if graph_style and not unchanged and not chosen:
            return line("info", f"{graph_style} was applied to this layer, but its style has changed since, so a "
                                f"new style is made from it. Choose {graph_style} to publish the server's style as it is.")
        return ""

    def _on_selection_changed(self):
        if self._watched is not None and self._watched is self.layer.currentLayer():
            self._recheck(selection_only=True)

    def _recheck(self, selection_only=False):
        """Check the current layer again, keeping what's typed in the form. `selection_only`: only
        the selection changed, so the QGIS style's checks are reused."""
        if self.layer.currentLayer() is not None and self.stack.currentIndex() == 0:
            self._recheck_for = "selection" if selection_only else "style"
            try:
                self._on_layer_changed(self.layer.currentLayer())
            finally:
                self._recheck_for = ""

    def _scan_geometries(self, layer, request):
        """checks.scan_geometries, run again only when the layer is chosen (its data may have been
        edited) or other features are published: not for a style edit, nor for a selection while
        all features are published, which would freeze QGIS on a large layer for each of them."""
        key = (layer.id(), frozenset(request.filterFids()))    # no filter: all features
        if not (self._recheck_for and self._geometry_scan and self._geometry_scan[:2] == key):
            self._geometry_scan = key + (checks.scan_geometries(layer, request),)
        return self._geometry_scan[2]

    def _selected_only(self):
        layer = self.layer.currentLayer()
        return isinstance(layer, QgsVectorLayer) and self.selected_only.isChecked()

    def _render_selection(self):
        """"Only selected features (120 of 5,000)": shown for a vector layer with a selection (or
        while ticked, so clearing the selection says so instead of publishing everything)."""
        layer = self.layer.currentLayer()
        vector = isinstance(layer, QgsVectorLayer) and self.kind() == "vector"
        selected = layer.selectedFeatureCount() if vector else 0
        if vector:
            self.selected_only.setText(f"Only selected features ({selected:,} of {layer.featureCount():,})")
        set_row_visible(self._options, self.selected_only,
                        vector and (selected > 0 or self.selected_only.isChecked()))

    def _note_copy_uploaded(self):
        self._checks.append(checks.Check(
            "info", "The server can only use files where they are when they're in its own cloud storage, "
                    "so a copy of this file will be uploaded."))

    def _check_qgis_style(self, layer):
        """Check the layer's own style as it would be published: markers that will be swapped, SVG
        icons that will be uploaded, and anything GeoServer couldn't draw (such as image files on
        this computer). Only counts while "This layer's QGIS style" is chosen."""
        if checks.has_errors(self._checks):
            return
        if self._style_check and self._style_check[0] == layer.id():
            _layer_id, style_checks, self._style_icons = self._style_check
            self._checks += style_checks
            return
        before = len(self._checks)
        self._run_style_checks(layer)
        self._style_check = (layer.id(), self._checks[before:], self._style_icons)

    def _run_style_checks(self, layer):
        ok, sld, replaced = StyleExporter.export(layer)
        if not ok:
            return                              # reported when publishing, with the reason
        sld = self._check_icons(sld)
        if replaced:
            self._checks.append(checks.Check(
                "info", "The web map can't draw some of the QGIS style's markers, so they'll be "
                        f"replaced: {sld_check.describe(replaced)}.", "qgis-style"))
        for problem in sld_check.problems(sld):
            self._checks.append(checks.Check("error", f"QGIS style: {problem}", "qgis-style"))

    def _check_icons(self, sld):
        """SVG files in the QGIS style (markers, fills): uploaded with it as workspace icons when this
        Graph stores them (Graph task 3222). Returns the SLD as it will be checked: naming the icons."""
        found, checked = icons.for_graph(sld, session().stores_icons)
        self._style_icons = found
        for problem in found.problems():
            self._checks.append(checks.Check("error", f"QGIS style: SVG icon {problem}", "qgis-style"))
        if found.icons:
            self._checks.append(checks.Check(
                "info", icons.describe(found, "with the style"), "qgis-style"))
        return checked                          # without icon support: sld_check refuses the files

    def _active_checks(self):
        """The checks that apply: the QGIS style's ones don't when a Graph style is chosen, and the
        upload's ones don't when Graph publishes the file from its Azure storage."""
        graph_style = bool(self.style_combo.currentData())
        in_place = self._in_place()
        return [c for c in self._checks
                if not (graph_style and c.code == "qgis-style") and not (in_place and c.code == "upload")
                ] + self._popup_checks() + self._use_case_checks()

    # ── popup template ──────────────────────────────────────────────────────

    def _popup_context(self):
        """(classes, title, raster info, use cases) the popup template is generated from: the
        chosen style's classes and the title Graph will give the layer."""
        layer = self.layer.currentLayer()
        if not isinstance(layer, QgsRasterLayer):
            return popup.Classes(popup.VALUE), "", {}, []
        title = self.title.text().strip() or self.name.text().strip()
        return self._classes(layer), title, popup.raster_info(layer), self.use_cases.selected()

    def _classes(self, layer):
        style = self.style_combo.currentData()
        if not style:
            return popup.classes_from_layer(layer)
        if style not in self._style_classes:
            try:
                body = session().client.style(style)["body"]
            except GraphError as e:
                return popup.Classes(popup.VALUE, warnings=[f"couldn't read the style {style}: {e}"])
            self._style_classes[style] = popup.classes_from_style(body)
        return self._style_classes[style]

    def _on_popup_changed(self):
        self._validate()

    def _has_template(self):
        return self.kind() == "raster" and self.popup.has_template()

    def _keywords(self):
        """The keywords sent: the chosen use cases, and GeoTIFF exactly when there's a map popup
        (Graph's map only shows a template on GeoTIFF layers)."""
        return rules.with_popup_keyword(self.use_cases.selected(), self._has_template())

    def _use_case_checks(self):
        return [checks.Check(level, f"Use cases: {text}", "use-cases")
                for level, text in rules.use_case_problems(self.use_cases.selected(), self.kind(),
                                                           self._has_template())]

    def _popup_checks(self):
        if self.kind() != "raster" or not self.popup.has_template():
            return []
        text, problems = self.popup.text()
        found = [checks.Check(level, message, "popup") for level, message in problems]
        found += popup.check(text)
        if self._stores_ftl() is False:
            found.append(checks.Check("error", "Map popup: this server doesn't store map popups yet. Choose None "
                                               "under Map popup to publish without one.", "popup"))
        return found

    def _popup_text(self):
        """The map popup template to send with the publish ("" for none)."""
        if self.kind() != "raster" or not self.popup.has_template():
            return ""
        return self.popup.text()[0]

    def _stores_ftl(self):
        """Whether the signed-in Graph stores map popups: True, False, or None when it can't be told
        yet. From Graph task 3211 on, a layer's details always have "ftl", so one of the user's
        layers answers it; with none, the publish itself reads the template back."""
        if not session().signed_in:
            return None
        server = session().client.server_url
        if server not in self._ftl_support:
            names = session().layer_names()
            if not names:
                return None
            try:
                self._ftl_support[server] = session().client.layer_detail(sorted(names)[0])["stores_ftl"]
            except GraphError:
                self._ftl_support[server] = None     # not asked again on each keystroke; asked at the next sign-in
        return self._ftl_support[server]

    def _check_in_place(self, layer):
        """Offer "use it where it is" when the raster sits in Graph's own Azure container."""
        if checks.has_errors(self._checks):
            return
        try:
            source = raster_source.resolve(layer)
        except raster_source.UnsupportedSource:
            return
        if not source.gdal_path.startswith("/vsi") or source.reader != "gdal":
            return
        if session().signed_in:
            self._azure_key = raster_source.graph_azure_key(source, session().azure_files())
        if not self._azure_key:
            self._note_copy_uploaded()

    def _check_vector_in_place(self, layer, new_layer):
        """Offer "use it where it is" when the vector file sits in Graph's own Azure container.
        Graph then imports the original file, so the plugin's filter and repairs don't apply:
        a filtered layer is always uploaded, and with invalid geometries uploading is preselected."""
        if checks.has_errors(self._checks):
            return
        source = vector_source.resolve(layer)
        if source is None:
            if layer.source().startswith("/vsi"):
                self._note_copy_uploaded()
            return
        key = raster_source.graph_azure_key(source, session().azure_files()) if session().signed_in else ""
        if not key:
            self._note_copy_uploaded()
            return
        if source.problem == vector_source.FILTERED:
            self._checks.append(checks.Check(
                "info", "This layer has a filter, so a copy with only the filtered features will be uploaded."))
            return
        if self._selected_only():
            self._checks.append(checks.Check(
                "info", "Only the selected features are published, so a copy with them will be uploaded."))
            return
        if source.problem == vector_source.UNKNOWN_LAYER:
            self._checks.append(checks.Check(
                "info", "This file has several layers and QGIS doesn't say which one this is, "
                        "so a copy of this layer will be uploaded."))
            return
        self._azure_key, self._azure_input_layer = key, source.input_layer
        invalid = any(c.code == "invalid-geometries" for c in self._checks)
        if invalid:
            self._checks.append(checks.Check(
                "info", "Used where it is, the file is imported unchanged and its invalid geometries "
                        "aren't repaired, so Upload a copy is preselected."))
        if new_layer:
            (self.data_upload if invalid else self.data_in_place).setChecked(True)

    def _in_place(self):
        return bool(self._azure_key) and self.data_in_place.isChecked()

    # ── validation ──────────────────────────────────────────────────────────

    def _render_checks(self, active):
        """Problems are always listed; when there are none, one summary line + Details."""
        problems = [(c.level, c.text) for c in active if c.level in ("error", "warning")]
        notes = [(c.level, self._reprojection() if c.code == "reproject" else c.text)
                 for c in active if c.level not in ("error", "warning")]
        notes = [(level, text) for level, text in notes if text]
        if not self._checks:
            self.checks_label.setText("Choose a layer.")
        elif problems:
            self.checks_label.setText(lines(problems))
        else:
            summary = " · ".join(t for lvl, t in notes if lvl == "ok") or "No problems found"
            self.checks_label.setText(line("ok", f"Ready · {summary}"))
        details = [n for n in notes if n[0] != "ok"] if not problems else notes
        self.checks_details.setText(lines(details))
        self.details_button.setVisible(bool(details))
        if not details:
            self.details_button.setChecked(False)

    def _reprojection(self):
        """The reprojection note for the EPSG codes in the form ("" when there's none to do)."""
        source = epsg_code(self.source_srid.text()) or epsg_code(self.layer.currentLayer().crs().authid())
        target = epsg_code(self.target_srid.text()) or TARGET_EPSG
        if source == target or self._in_place():
            return ""                      # in place, Graph reprojects the file itself
        return f"Will be reprojected from {'EPSG:' + source if source else 'its CRS'} to EPSG:{target}."

    def _render_source(self):
        layer = self.layer.currentLayer()
        if layer is None:
            text = "Choose a layer from the QGIS project."
        elif self._in_place():
            text = f"File in the server's cloud storage: {self._azure_key}"
        else:
            text = f"{layer.name()} from QGIS · a copy is uploaded"
        self.source_label.setText(text)
        in_place = bool(self._azure_key)
        set_row_visible(self._options, self.data_row, in_place)
        # The GeoPackage Layer only matters when Graph reads the original file.
        gpkg = self.kind() == "vector" and self._in_place() and self._azure_key.lower().endswith(".gpkg")
        for field in (self.input_layer, self.input_layer_hint):
            set_row_visible(self._options, field, gpkg)

    def _problems(self):
        """Field errors, as {field: message}."""
        problems = {}
        name = self.name.text().strip()
        problem = rules.name_error(name) if name else "Name is required."
        if not problem and session().signed_in and name in session().layer_names():
            problem = "You already published a layer with this name. Choose another name or unpublish it."
        if problem:
            problems["name"] = problem
        if self.kind() == "vector":
            if not self.title.text().strip():
                problems["title"] = "Title is required."
            bad = [label for label, field in (("Source", self.source_srid), ("Target", self.target_srid))
                   if field.text().strip() and not epsg_code(field.text())]
            if bad or not epsg_code(self.target_srid.text()):
                problems["epsg"] = "Use a bare EPSG code, for example 3857."
            typed = self.target_table.text().strip()
            if session().signed_in and (typed or "name" not in problems):
                table = rules.table_name(session().client.workspace, name, typed)
                problem = rules.table_error(table)
                if problem and len(table) > rules.MAX_TABLE_LENGTH:
                    problem += (" Type a shorter Target Table." if typed
                                else " Shorten the Name, or type a shorter Target Table.")
                if problem:
                    problems["table"] = problem
        elif self._in_place() and not epsg_code(self.srs.text()):
            problems["srs"] = "Use an EPSG code, for example EPSG:3857."
        return problems

    def _validate(self, *_):
        if self.stack.currentIndex() != 0:
            return
        raster = self.kind() == "raster"
        # Uploaded rasters must be in EPSG:3857 (Graph's validator), so only Azure files can change it.
        self.srs.setEnabled(self._in_place())
        if not self._in_place() and self.srs.text() != RASTER_SRS:
            self.srs.setText(RASTER_SRS)
        self.srs_hint.setText("The server converts the file to this CRS." if self._in_place()
                              else "The server accepts uploaded rasters in EPSG:3857 only; QGIS reprojects them.")
        workspace = session().client.workspace if session().signed_in else "<workspace>"
        default_table = rules.table_name(workspace, self.name.text().strip() or "name")
        self.target_table.setPlaceholderText(default_table)
        problems = self._problems()
        typed = self.target_table.text().strip()
        if "table" in problems:
            self.target_table_hint.setText(line("error", problems["table"]))
        elif typed and rules.table_name(workspace, "", typed) != typed:
            self.target_table_hint.setText(f"The server names the table {rules.table_name(workspace, '', typed)}.")
        else:
            self.target_table_hint.setText(f"Defaults to {default_table} when left blank.")
        self._render_source()
        active = self._active_checks()       # once: a map popup is made from the raster's statistics
        self._render_checks(active)

        name = self.name.text().strip()
        if "name" in problems and (name or self._attempted):
            self.name_hint.setText(line("error", problems["name"]))
        elif "table" in problems and not typed:            # the Name makes the default table
            self.name_hint.setText(line("error", problems["table"]))
        elif name and session().signed_in:
            self.name_hint.setText(line("ok", "Available"))
        else:
            self.name_hint.setText("")
        set_row_visible(self._core, self.name_hint, bool(self.name_hint.text()))
        title_error = "title" in problems and (self._attempted or bool(name))
        self.title_hint.setText(line("error", problems["title"]) if title_error else "")
        set_row_visible(self._core, self.title_hint, title_error)
        epsg_error = problems.get("epsg") or problems.get("srs") or ""
        self.epsg_hint.setText(line("error", epsg_error) if epsg_error and not raster else "")
        set_row_visible(self._core, self.epsg_hint, bool(self.epsg_hint.text()))
        self.style_hint.setText(self._style_hint())
        set_row_visible(self._core, self.style_hint, bool(self.style_hint.text()))
        if raster and epsg_error:
            self.srs_hint.setText(line("error", epsg_error))

        publishable = (session().signed_in and self.layer.currentLayer() is not None
                       and not checks.has_errors(active))
        ready = publishable and not problems
        self.publish_button.setEnabled(publishable)
        self.form_error.setText("Fix the highlighted fields before publishing."
                                if self._attempted and not ready else "")
        self.form_error.setVisible(bool(self.form_error.text()))
        return ready

    # ── publishing ──────────────────────────────────────────────────────────

    def _sections(self):
        """The confirmation's sections, as in Graph's "Commit Publish?": [(title, rows)] or
        [(title, rows, note)], a row being (label, value) or (label, value, note); a row without a
        label spans the section. A value is text, a tuple of use-case chips or a list of SVG icons
        (icons.Icon)."""
        raster = self.kind() == "raster"
        name = self.name.text().strip()
        data = [("File", self.source_label.text())]
        if raster:
            data.append(("SRS", self.srs.text().strip()))
        else:
            if self.input_layer.isVisible() and self.input_layer.text().strip():
                data.append(("GeoPackage Layer", self.input_layer.text().strip()))
            if self._selected_only():
                layer = self.layer.currentLayer()
                data.append(("Features", f"{layer.selectedFeatureCount():,} selected of {layer.featureCount():,}"))
            source, target = epsg_code(self.source_srid.text()) or "the file's", epsg_code(self.target_srid.text())
            data.append(("EPSG", target if source == target else f"{source} → {target}", self._reprojection()))
            data.append(("Target Table", rules.table_name(session().client.workspace, name, self.target_table.text())))
        layer_rows = [("Title", self.title.text().strip())] if self.title.text().strip() else []
        layer_rows.append(("Use cases", tuple(rules.short_label(k) for k in self.use_cases.selected())))
        sections = [("Data", data), ("Layer", layer_rows), ("Style and display", [("Style", self._style_name())])]
        if raster and self.popup.has_template():
            sections.append(("Map popup", [("Template", self.popup.summary.text())]))
        if not self.style_combo.currentData() and self._style_icons.icons:
            count = len(self._style_icons.icons)
            sections.append(("SVG icons", [("", list(self._style_icons.icons))],
                             f"{count} uploaded with the style"))
        return sections

    def _summary(self):
        """The confirmation as (label, value) text rows."""
        def text(value):
            if isinstance(value, tuple):
                return ", ".join(value) or "None"
            if isinstance(value, list):
                return "; ".join(icon.label for icon in value)
            return value
        return [(row[0] or section[0], text(row[1])) for section in self._sections() for row in section[1]]

    def _confirm(self):
        warnings = [c.text for c in self._active_checks() if c.level == "warning"]
        dialog = ConfirmPublishDialog(self.name.text().strip(), session().client.workspace,
                                      self.kind(), self._sections(), warnings, self)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _publish(self):
        self._attempted = True
        if not self._validate() or not self._confirm():
            return
        layer = self.layer.currentLayer()
        in_place = self._in_place()
        try:
            job = PublishJob.from_layer(
                layer, self.name.text().strip(), self.title.text().strip() or self.name.text().strip(),
                self._keywords(),
                existing_style=self.style_combo.currentData() or "",
                azure_key=self._azure_key if in_place else "",
                azure_input_layer=self.input_layer.text().strip() if in_place else "",
                srs=self.srs.text().strip(), target_srid=self.target_srid.text(),
                source_srid=self.source_srid.text(), target_table=self.target_table.text(),
                selected_only=self._selected_only(), ftl=self._popup_text())
        except GraphError as e:
            self._checks = self._checks + [checks.Check("error", str(e))]
            self._validate()
            return

        spare = self._spare_styles.get(job.style_key())
        if spare in session().styles:     # made by a publish that failed later: use it, don't add another
            job.style_name = spare
        self._layer_summary = self._describe(layer, job)
        try:
            map_logins = session().map_logins()      # read on the main thread: the task only checks the map
        except RuntimeError:
            map_logins = []                          # the password manager is locked: skip the map check
        task = self.task = PublishTask(session().client, job, map_logins, summary=self._layer_summary)
        # Bound to this task: after Publish another, an earlier task still checking the map must not
        # update the page, or take over the next publish when it ends.
        slots = [(task.step_changed, lambda s, state, d: task is self.task and self._on_step(s, state, d)),
                 (task.published, lambda ready: task is self.task and self._on_published(ready)),
                 (task.progressChanged, lambda p: task is self.task and self.progress_bar.setValue(int(p))),
                 (task.taskCompleted, lambda: self._on_finished(True, task)),
                 (task.taskTerminated, lambda: self._on_finished(False, task))]
        for signal, slot in slots:
            signal.connect(slot)
        self._task_slots[task] = slots           # detach() hands them over if the tab goes first
        self._log = task.log
        self._steps = {s: ("pending", "") for s in STEPS}
        self._times = {}                     # step -> [started, ended or None] (monotonic seconds)
        self._published_shown = False
        self._job = job
        self._failed_step = ""
        self._failure = None
        self._attempted = False
        self.progress_title.setText(f"Publishing {job.name}")
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.progress_step.setText("Starting…")
        self.progress_error.hide()
        self.log_view.clear()
        self._log_lines = 0
        self._render_steps()
        self._set_page("progress", running=True)
        self._tick.start()
        QgsApplication.taskManager().addTask(self.task)

    def _on_step(self, step, state, detail):
        now = time.monotonic()
        times = self._times.setdefault(step, [now, None])
        if state not in ("running",):
            times[1] = now
        self._steps[step] = (state, detail)
        if state == "failed":
            self._failed_step = STEP_LABELS[step]
        if state == "running" and not self._published_shown:
            self.progress_step.setText(STEP_LABELS[step] + (f" — {detail}" if detail else "") + "…")
        self._render_steps()

    def _step_time(self, step):
        """How long a step took, or has been running: "" before it starts."""
        if step not in self._times:
            return ""
        started, ended = self._times[step]
        return duration((ended or time.monotonic()) - started)

    def _render_steps(self):
        items = []
        for step in STEPS:
            state, detail = self._steps[step]
            text = STEP_LABELS[step] + (f" — {detail}" if detail and state != "failed" else "")
            took = self._step_time(step)
            if took and state not in ("pending", "info"):     # "info": a skipped step
                text += f" · {took}"
            if state == "running" and step == "import" and self._times[step][0] + SLOW_STEP_S < time.monotonic():
                text += " · the server is still publishing it; large layers can take several minutes"
            items.append((state, text))
        self.progress_steps.setText(lines(items))

    def _refresh_progress(self):
        if self._steps and any(state == "running" for state, _ in self._steps.values()):
            self._render_steps()
        self._render_log()

    def _render_log(self):
        """Append the log lines the task added since the last look (it writes from its thread)."""
        log = getattr(self, "_log", None)
        if log is None:
            return
        new = log.lines()[self._log_lines:]
        if new:
            self.log_view.appendPlainText("\n".join(new))
            self._log_lines += len(new)

    def _show_log(self, shown):
        self.log_toggle.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)
        self.log_view.setVisible(shown)
        if shown:
            self._render_log()

    def _copy_log(self):
        log = getattr(self, "_log", None)
        QGuiApplication.clipboard().setText(log.text() if log else "")
        self.log_copy.setToolTip("Copied")

    def _stop(self):
        if self.task is not None:
            self.stop_button.setEnabled(False)
            self.progress_step.setText("Stopping…")
            self.task.cancel()

    def _on_published(self, ready):
        """The layer is published: show the result now, while the map check goes on."""
        self._published_shown = True
        name = self._job.name
        self.progress_bar.hide()
        self.stop_button.setVisible(False)
        self.progress_title.setText(f"Published {name}")
        if self._steps["import"][0] == "warning":
            outcome = ("warning", "The server has the layer and is still publishing it. Check its status in the "
                                  "Layers tab.")
        elif not ready:
            outcome = ("warning", "The server has the layer and is still setting it up. Check its status in the "
                                  "Layers tab.")
        else:
            outcome = ("ok", f"Published in {duration(self._log.elapsed())}.")
        self.progress_step.setText(line(*outcome))
        self._result_ready = ready
        self._show_result_buttons()

    def _show_result_buttons(self):
        self.view_status_button.setVisible(True)
        self.add_to_map_button.setVisible(self._result_ready)
        self.again_button.setVisible(True)

    def _keep_styles(self, ok, task):
        """A finished publish: offer the style it made to the next one only when no layer uses it."""
        job = task.job
        if task.style_created and not task.may_have_published:
            self._spare_styles[job.style_key()] = task.style_used  # no layer uses it: the next publish can
        if ok and job.sld:
            self._spare_styles.pop(job.style_key(), None)    # the layer uses it now

    def _finished_in_background(self, ok, task):
        """An earlier publish ended after Publish another (its map check ran on): book-keeping only,
        the page belongs to the form or to the next publish now."""
        self._background.discard(task)
        self._keep_styles(ok, task)
        _remember(task)
        self._refresh_after(task)

    def _refresh_after(self, task):
        """The layer list (and the Style list, for a style it made) once a publish ends, when still
        signed in where it published."""
        if session().client is not task.client:
            return
        try:
            session().refresh_layers()
            if task.style_created:
                session().refresh_styles()           # the next publish can choose it
        except GraphError:
            pass

    def _on_finished(self, ok, task=None):
        if task is None:
            task = self.task
        if task is None:                             # already handled
            return
        self._task_slots.pop(task, None)
        if task is not self.task:
            self._finished_in_background(ok, task)
            return
        self.task = None
        self._set_page("progress", running=False)
        name = self._job.name
        if task:
            self._keep_styles(ok, task)
        self._tick.stop()
        self._render_steps()
        self._render_log()
        _remember(task)
        if ok:
            if not self._published_shown:    # e.g. stopped while waiting: the result still shows
                self._on_published(task.ready)
            else:
                self._show_result_buttons()  # _set_page above reset the buttons
            if task.stopped:                 # stopped once Graph had the layer: it carries on
                self.progress_title.setText(f"Stopped waiting for {name}")
                self.progress_step.setText(line("warning", task.stopped_message()))
            if not self.isVisible():
                if task.stopped:
                    self.iface.messageBar().pushMessage(
                        brand.PRODUCT, f"Stopped waiting for {name}: {task.stopped_message()}",
                        Qgis.MessageLevel.Warning, 15)
                else:
                    self._notify_published(name, task.ready)
        elif task is not None and task.stopped:
            self._show_stopped(name, task)
        else:
            error = (task.error if task else "") or "The task was stopped."
            if self._job.ftl and "ftl" in error.lower():      # Graph refused the map popup template
                self.popup.graph_error = error
                error += "\n\nOpen Map popup → Edit… to see the line the server names."
            spare = self._spare_styles.get(self._job.style_key())
            if spare:
                error += f"\n\nThe style {spare} is in the Style Library; publishing again uses it."
            self.progress_title.setText(f"Could not publish {name}")
            self.progress_bar.hide()
            self.progress_step.setText("")
            self.progress_error.setText(error)
            self.progress_error.show()
            self._failure = (error, self._failed_step, self._layer_summary)
            self.report_button.setVisible(True)
            self.copy_button.setVisible(True)
            if not self.isVisible():
                bar = self.iface.messageBar()
                item = bar.createMessage(brand.PRODUCT, f"Could not publish {name}: {error}")
                button = QPushButton("Report")
                button.clicked.connect(self._report_failure)
                item.layout().addWidget(button)
                bar.pushWidget(item, Qgis.MessageLevel.Critical, 0)
        self._refresh_after(task)

    def _show_stopped(self, name, task):
        """Stop clicked before Graph had the layer: not a failure, so no Report; it says what was
        done (a style made, or Graph may still publish the layer)."""
        message = task.error or task.stopped_message()
        spare = self._spare_styles.get(self._job.style_key()) if self._job.sld else None
        if spare and "is reused next time" not in message:
            message += f"\n\nThe style {spare} is in the Style Library; publishing again uses it."
        self.progress_title.setText(f"Stopped publishing {name}")
        self.progress_bar.hide()
        self.progress_step.setText("")
        self.progress_error.setText(message)
        self.progress_error.show()
        self._failure = None
        if not self.isVisible():
            self.iface.messageBar().pushMessage(brand.PRODUCT, f"Stopped publishing {name}: {message}",
                                                Qgis.MessageLevel.Warning, 15)

    @staticmethod
    def _describe(layer, job):
        """Type and location of the data, never its full path (it may contain credentials)."""
        if job.kind == "raster":
            where = job.raster["source"].description or "raster"
            return f"{job.name} (raster · {where} · {layer.width():,} × {layer.height():,} px)"
        count = (f"{job.vector['count']:,} selected of {layer.featureCount():,} features" if job.selected_only
                 else f"{layer.featureCount():,} features")
        return f"{job.name} (vector · {layer.providerType()} · {count} · {layer.crs().authid() or 'no CRS'})"

    def _failure_report(self):
        error, step, layer = self._failure or ("", "", "")
        log = getattr(self, "_log", None)
        return report.build(session(), error=error, step=step, layer=layer, log=log.text() if log else "")

    def _report_failure(self):
        report.send(self, *self._failure_report())

    def _copy_failure(self):
        report.copy_details(*self._failure_report())
        self.copy_button.setText("Copied")

    def _notify_published(self, name, ready=True):
        title = self._job.title          # this publish's: the next one may have started when it's clicked
        bar = self.iface.messageBar()
        if not ready:
            bar.pushMessage(brand.PRODUCT, f"Published {name}; the server is still setting it up. "
                                           "Check the Layers tab.", Qgis.MessageLevel.Warning, 15)
            return
        item = bar.createMessage(brand.PRODUCT, f"Published {name}.")
        button = QPushButton("Add to map")
        button.clicked.connect(lambda: add_to_map(self.iface.mainWindow(), name, title))
        item.layout().addWidget(button)
        bar.pushWidget(item, Qgis.MessageLevel.Success, 15)

    def _back_to_form(self):
        if self.task is not None:                    # Publish another while the map check goes on
            self._background.add(self.task)
            self.task = None
            self._tick.stop()
        self._set_page("form")
        self._last_layer_id = None
        if self._pending_layer is not None:          # a layer clicked during the publish
            self._take_pending_layer()
            if self._last_layer_id is not None:
                return
        self._on_layer_changed(self.layer.currentLayer())

    def _add_result_to_map(self):
        if add_to_map(self, self._job.name, self._job.title):
            self.add_to_map_button.setEnabled(False)


class ConfirmPublishDialog(QDialog):
    """Graph's "Commit Publish?": what is about to be published, before anything is sent. A card
    like Graph's: the layer name with its workspace and kind, then a section per part of the
    setup, the Checks' warnings, and Commit Publish as the primary button."""

    def __init__(self, name, workspace, kind, sections, warnings=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Commit Publish?")
        self.setMinimumWidth(500)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel(name)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        title.setStyleSheet("font-size: 15px; font-weight: 700;")
        title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        header.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(muted_label("to"), 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(chip(workspace), 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(chip(kind.capitalize(), *_KIND_COLORS[kind][brand.is_dark()]), 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        layout.addLayout(header)
        what = ("Committing queues the raster for reconciliation" if kind == "raster"
                else "Committing stages the file and triggers an import")
        layout.addWidget(muted_label(f"Review the setup below. {what}; Rollback returns to the form."))

        card = QFrame()
        card.setObjectName("summaryCard")
        card.setStyleSheet("#summaryCard { background: palette(alternate-base); border: 1px solid palette(mid);"
                           " border-radius: 8px; }")
        body = QVBoxLayout(card)
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(8)
        for i, (section, rows, *section_note) in enumerate(sections):
            if i:
                body.addWidget(divider())
            heading = QHBoxLayout()
            heading.setSpacing(8)
            heading.addWidget(section_label(section))
            if section_note:
                note = muted_label(section_note[0])
                note.setWordWrap(False)
                note.setStyleSheet(note.styleSheet() + " font-size: 11px;")
                heading.addWidget(note)
            heading.addStretch(1)
            body.addLayout(heading)
            grid = QGridLayout()
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(6)
            grid.setColumnMinimumWidth(0, 110)
            grid.setColumnStretch(1, 1)
            for r, (label, value, *note) in enumerate(rows):
                value = _value_widget(value, note[0] if note else "")
                if not label:
                    grid.addWidget(value, r, 0, 1, 2)                # e.g. the SVG icons: the whole width
                    continue
                caption = muted_label(label)
                caption.setWordWrap(False)
                grid.addWidget(caption, r, 0, Qt.AlignmentFlag.AlignTop)
                grid.addWidget(value, r, 1)
            body.addLayout(grid)
        layout.addWidget(card)

        if warnings:
            count = f"{len(warnings)} warning{'' if len(warnings) == 1 else 's'} in Checks"
            self.warnings = QLabel(f"<b>{escape(count)}</b><br>" + lines(("warning", w) for w in warnings))
            self.warnings.setWordWrap(True)
            self.warnings.setStyleSheet(f"border: 1px solid {color('warning')}; border-radius: 8px; padding: 8px;")
            layout.addWidget(self.warnings)
        else:
            self.warnings = None

        buttons = QDialogButtonBox()
        buttons.addButton("Rollback / Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        self.commit_button = buttons.addButton("Commit Publish", QDialogButtonBox.ButtonRole.AcceptRole)
        self.commit_button.setDefault(True)
        self.commit_button.setStyleSheet(
            f"QPushButton {{ background: {brand.accent()}; color: white; border: none; border-radius: 4px;"
            " padding: 5px 16px; font-weight: 600; }")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


# (border, background, text) for light and dark themes, keyed by is_dark(): the layer kind, and
# Graph's green use-case chips.
_KIND_COLORS = {"raster": {False: ("#bfdbfe", "#eff6ff", "#1d4ed8"), True: ("#1e3a8a", "#172554", "#93c5fd")},
                "vector": {False: ("#fed7aa", "#fff7ed", "#9a3412"), True: ("#7c2d12", "#431407", "#fdba74")}}
_USE_CASE_COLORS = {False: ("#a7f3d0", "#ecfdf5", "#047857"), True: ("#065f46", "#022c22", "#6ee7b7")}


def _value_widget(value, note=""):
    """A summary value: text (with a note under it), use-case chips, or SVG icons with previews."""
    box = QWidget()
    column = QVBoxLayout(box)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(4)
    if isinstance(value, tuple):
        if not value:
            column.addWidget(muted_label("None"))
        else:
            row = QHBoxLayout()
            row.setSpacing(4)
            for use_case in value:
                row.addWidget(chip(use_case, *_USE_CASE_COLORS[brand.is_dark()], mono=True))
            row.addStretch(1)
            column.addLayout(row)
    elif isinstance(value, list):
        for icon in value:
            name, _, colours = icon.label.partition(" (")
            row = QHBoxLayout()
            row.setSpacing(8)
            preview = QLabel()
            preview.setFixedSize(24, 24)
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if brand.can_render(icon.content):
                preview.setPixmap(brand._render(icon.content, QSize(18, 18)))
            else:                                       # Graph may still draw it; Qt can't preview it
                preview.setText("?")
                preview.setToolTip("No preview: QGIS can't draw this SVG.")
            row.addWidget(preview)
            row.addWidget(QLabel(name))
            if colours:
                colours = muted_label(colours.rstrip(")"))
                colours.setWordWrap(False)
                row.addWidget(colours)
            row.addStretch(1)
            column.addLayout(row)
    else:
        text = QLabel(value)
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        column.addWidget(text)
        if note:
            column.addWidget(muted_label(note))
    return box
