"""Use cases by goal: the picker (a card per goal: Map, Point hazard lookup, Points enrichment,
PDF report) and the Publish tab's Use cases field (chips and Browse All…).

The options come from rules.USE_CASES and are shown by name; the keywords they send are for Graph
and support (docs/reference/use-cases.md), not for the window. A layer can also have keywords the
picker doesn't offer (GeoTIFF, which the map popup decides, keywords Graph no longer reads, ones
set outside GeoPublisher): Graph keeps them, so they're listed under Other keywords, ticked, and
stay unless unticked. Those have no name, so they're shown as they are."""

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import rules
from ..core.rules import ordered_keywords
from .style import chip_style, divider, lines, muted_label, muted_style, section_label

# Outlined, not filled: a check box is drawn in the base colour, so a filled card would hide it on
# some dark themes.
_CARD = "QFrame#useCaseCard { border: 1px solid palette(mid); border-radius: 8px; }"
_SMALL = " font-size: 11px;"


def _small_muted(text):
    label = muted_label(text)
    label.setStyleSheet(muted_style() + _SMALL)
    return label


class KeywordPickerDialog(QDialog):
    """After exec(): `chosen` is the list of keywords to send, the use cases in the table's order,
    then the layer's other keywords as they were.

    locked: {keyword: why it can't be unticked} (GeoTIFF while the layer has a map popup).
    kind: "raster" or "vector" (None: either); vector-only use cases can't be ticked on a raster.
    has_template: whether the layer has a map popup template (None: can't tell)."""

    def __init__(self, selected, parent=None, locked=None, kind=None, has_template=None):
        super().__init__(parent)
        self.setWindowTitle("Use Cases")
        self.locked = dict(locked or {})
        self.kind, self.has_template = kind, has_template
        start = ordered_keywords(list(selected) + [k for k in self.locked if k not in selected])
        sections = [k for k in rules.PDF_SECTIONS if k in start]
        start = [k for k in start if k not in sections[1:]]       # the one Graph uses (old layers)
        self.boxes, self.other_boxes, self._titles, self._pdf = {}, {}, [], {}
        style = self.style()
        self._indent = (style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)
                        + style.pixelMetric(QStyle.PixelMetric.PM_CheckBoxLabelSpacing))

        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 2, 2, 2)
        body.setSpacing(10)
        for group in rules.GROUPS:
            card, options = self._card(group)
            if group == rules.PDF:
                self._add_pdf(options, rules.pdf_section(start), len(sections) > 1)
            else:
                for use_case in (u for u in rules.USE_CASES if u.group == group):
                    box = QCheckBox(use_case.label)
                    box.setChecked(use_case.keyword in start)
                    if kind and kind not in use_case.kinds and not box.isChecked():
                        box.setEnabled(False)
                        box.setToolTip(f"{kind.capitalize()} layers can't use it.")
                    box.toggled.connect(lambda on, k=use_case.keyword: self._toggled(k, on))
                    self.boxes[use_case.keyword] = box
                    needs = f" Needs: {use_case.needs[0].lower()}{use_case.needs[1:]}."
                    self._add_option(options, box, use_case.help + needs)
            body.addWidget(card)
        body.addWidget(self._others(start))
        body.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(content)

        self.problems_line = divider()
        self.problems = QLabel()
        self.problems.setWordWrap(True)
        self.problems.setTextFormat(Qt.TextFormat.RichText)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.apply_button = QPushButton("Apply Use Cases")
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.apply_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.problems_line)
        layout.addWidget(self.problems)
        layout.addLayout(buttons)
        self._update()
        # Wide enough for the longest option in this system's font, so nothing is cut off and the
        # list never scrolls sideways; at least 420 px.
        margins = layout.contentsMargins()
        fits = (content.minimumSizeHint().width() + self.scroll.verticalScrollBar().sizeHint().width()
                + margins.left() + margins.right() + 2)
        self.setMinimumWidth(max(420, fits))
        self.resize(max(520, fits), 640)

    # ── building ────────────────────────────────────────────────────────────

    def _card(self, group):
        """A group's card: its title in bold, what the group is for, then a layout for its options."""
        self._titles.append(group)
        card = QFrame()
        card.setObjectName("useCaseCard")
        card.setStyleSheet(_CARD)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(2)
        title = QLabel(group)
        font = QFont(title.font())
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() + 1)
        title.setFont(font)
        layout.addWidget(title)
        layout.addWidget(_small_muted(rules.GROUP_HELP[group]))
        layout.addSpacing(6)
        options = QVBoxLayout()
        options.setSpacing(2)
        layout.addLayout(options)
        return card, options

    def _indented(self, widget):
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(self._indent, 0, 0, 6)
        row.addWidget(widget, 1)
        return holder

    def _add_option(self, layout, button, help_text):
        """The check box or radio button, and under it, smaller and muted, what it does."""
        layout.addWidget(button)
        layout.addWidget(self._indented(_small_muted(help_text)))

    def _add_pdf(self, layout, current, several):
        group = QButtonGroup(self)
        none = QRadioButton("Not in the report")
        none.setChecked(not current)
        self._pdf[""] = none
        group.addButton(none)
        layout.addWidget(none)
        layout.addSpacing(6)
        for use_case in (u for u in rules.USE_CASES if u.group == rules.PDF):
            button = QRadioButton(use_case.label)
            button.setChecked(use_case.keyword == current)
            self._pdf[use_case.keyword] = button
            group.addButton(button)
            self._add_option(layout, button, use_case.help)      # what it needs: once, in the note
        for keyword, button in self._pdf.items():
            button.toggled.connect(lambda on, k=keyword: on and self._pdf_chosen(k))
        note = ("Needs a map popup template. Choosing a section also ticks Show in the point hazard lookup. "
                + rules.PDF_NOTE)
        if several:
            note = ("The layer was in more than one section; the server only uses "
                    f"{rules.USE_CASE[current].label}, which is kept. " + note)
        self.pdf_note = _small_muted(note)
        layout.addWidget(self.pdf_note)

    def _others(self, start):
        """The layer's keywords the window doesn't offer, quieter, after the cards."""
        self.other_group = QWidget()
        others = QVBoxLayout(self.other_group)
        others.setContentsMargins(0, 4, 0, 0)
        others.setSpacing(2)
        others.addWidget(divider())
        others.addWidget(section_label("Other keywords"))
        others.addWidget(_small_muted("On the layer, but not offered above. The server keeps them; untick one to "
                                      "remove it."))
        for keyword in rules.other_keywords(start):
            box = QCheckBox(rules.short_label(keyword))
            box.setChecked(True)
            others.addWidget(box)
            if keyword in self.locked:
                box.setEnabled(False)
                box.setToolTip(self.locked[keyword])
                others.addWidget(self._indented(_small_muted(self.locked[keyword])))
            box.toggled.connect(lambda _on: self._update())
            self.other_boxes[keyword] = box
        self.other_group.setVisible(bool(self.other_boxes))
        return self.other_group

    # ── reading ─────────────────────────────────────────────────────────────

    def group_titles(self):
        return list(self._titles)

    def pdf_buttons(self):
        return list(self._pdf.values())

    def pdf_button(self, keyword):
        return self._pdf[keyword]

    # ── reacting ────────────────────────────────────────────────────────────

    def _toggled(self, keyword, on):
        if keyword == "hazardlookup" and not on and not self._pdf[""].isChecked():
            self._pdf[""].setChecked(True)          # a PDF section needs the point hazard lookup
        self._update()

    def _pdf_chosen(self, keyword):
        if keyword and not self.boxes["hazardlookup"].isChecked():
            self.boxes["hazardlookup"].setChecked(True)
        self._update()

    def _update(self):
        ticked = [k for k, box in self.boxes.items() if box.isChecked()]
        section = next(k for k, button in self._pdf.items() if button.isChecked())
        others = [k for k, box in self.other_boxes.items() if box.isChecked() or k in self.locked]
        self.chosen = ordered_keywords(ticked + ([section] if section else []) + others)
        found = rules.use_case_problems(self.chosen, self.kind, self.has_template)
        self.problems.setText(lines(found))
        self.problems.setVisible(bool(found))
        self.problems_line.setVisible(bool(found))
        self.apply_button.setEnabled(not any(level == "error" for level, _ in found))


class UseCasesField(QWidget):
    """The Publish tab's Use cases field: chips (click to remove) and Browse All…"""

    changed = pyqtSignal()
    MAX_CHIPS = 3

    def __init__(self, layer_context=lambda: (None, None), parent=None):
        """layer_context() -> (kind, has_template) of the layer being published, for the picker."""
        super().__init__(parent)
        self._selected = []
        self._layer_context = layer_context
        self.chips = QHBoxLayout()
        self.chips.setContentsMargins(0, 0, 0, 0)
        self.chips.setSpacing(4)
        self.empty = muted_label("No use cases selected.")
        self.browse_button = QPushButton("Browse All…")
        self.browse_button.clicked.connect(self.browse)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addLayout(self.chips)
        row.addWidget(self.empty)
        row.addStretch(1)
        row.addWidget(self.browse_button)
        self._render()

    def selected(self):
        return list(self._selected)

    def set_selected(self, keywords):
        chosen = ordered_keywords(keywords)
        if chosen != self._selected:
            self._selected = chosen
            self._render()
            self.changed.emit()

    def browse(self):
        kind, has_template = self._layer_context()
        picker = KeywordPickerDialog(self._selected, self, kind=kind, has_template=has_template)
        if picker.exec():
            self.set_selected(picker.chosen)

    def _render(self):
        while self.chips.count():
            widget = self.chips.takeAt(0).widget()
            if widget:
                widget.hide()             # gone now, not when Qt gets round to deleting it
                widget.deleteLater()
        shown = self._selected[:self.MAX_CHIPS]
        for keyword in shown:
            chip = QToolButton()
            chip.setText(f"{rules.short_label(keyword)}  ✕")
            use_case = rules.USE_CASE.get(keyword)
            chip.setToolTip(f"{use_case.label if use_case else keyword}. Click to remove.")
            chip.setStyleSheet(chip_style())
            chip.clicked.connect(lambda _checked, k=keyword: self.set_selected(
                [x for x in self._selected if x != k]))
            self.chips.addWidget(chip)
        hidden = len(self._selected) - len(shown)
        if hidden:
            more = QToolButton()
            more.setText(f"+{hidden} more")
            more.setToolTip(", ".join(rules.short_label(k) for k in self._selected[self.MAX_CHIPS:]))
            more.setAutoRaise(True)
            more.clicked.connect(self.browse)
            self.chips.addWidget(more)
        self.empty.setVisible(not self._selected)
