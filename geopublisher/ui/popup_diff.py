"""Replace Map Popup?: what replacing a published layer's map popup template changes, before
anything is sent to Graph. Removed lines in red with "−", added ones in green with "+" (the marks
say it without the colour), with the changes only or the whole template."""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFontDatabase, QTextCharFormat, QTextCursor, QTextFormat
from qgis.PyQt.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
)

from ..core.popup import template_diff
from . import brand
from .style import chip_style, color, muted_label, section_label

# Row backgrounds for (light, dark) themes.
_BACKGROUNDS = {"-": ("#fee2e2", "#4c1d1d"), "+": ("#dcfce7", "#14381f"), "@": ("#eef2f7", "#2a2f38")}
_MARKS = {"-": "−", "+": "+", " ": " "}


def diff_lines(diff):
    """(kind, text) rows to show: "@" for a place's heading ("Lines 3–7 of the new template"; the
    old template's lines when the place only removes some), then each line as old number, new
    number, mark and text."""
    out = []
    for rows in diff.hunks:
        numbers, which = [new for _mark, _old, new, _text in rows if new], "new"
        if not numbers:
            numbers, which = [old for _mark, old, _new, _text in rows if old], "old"
        if numbers:
            low, high = min(numbers), max(numbers)
            lines = f"Lines {low}–{high}" if high != low else f"Line {low}"
            out.append(("@", f"{lines} of the {which} template"))
        for mark, old, new, text in rows:
            out.append((mark, f"{old or '':>4} {new or '':>4} {_MARKS[mark]} {text}"))
    return out


class PopupDiffDialog(QDialog):
    """exec() is Accepted for Replace on Graph, Rejected for Back to Editing."""

    def __init__(self, name, workspace, old, new, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Replace Map Popup?")
        self.resize(700, 560)
        self._old, self._new = old, new
        self.diff = template_diff(old, new)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel(name)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        title.setStyleSheet("font-size: 15px; font-weight: 700;")
        header.addWidget(title)
        if workspace:
            header.addWidget(muted_label("on"))
            chip = QLabel(workspace)
            chip.setStyleSheet("border: 1px solid palette(mid); border-radius: 9px; padding: 1px 7px; font-weight: 600;")
            header.addWidget(chip)
        header.addStretch(1)

        self.counts = QLabel()
        self.counts.setTextFormat(Qt.TextFormat.RichText)
        places = len(self.diff.hunks)
        self.counts.setText(
            f'<span style="color:{color("ok")}; font-weight:600">+{self.diff.added}</span>&nbsp;&nbsp;'
            f'<span style="color:{color("error")}; font-weight:600">−{self.diff.removed}</span>&nbsp;&nbsp;'
            f'lines, in {places} place{"" if places == 1 else "s"} · '
            f'{len(old.splitlines())} → {len(new.splitlines())} lines' if old.strip()
            else f'<span style="color:{color("ok")}; font-weight:600">+{self.diff.added}</span>&nbsp;&nbsp;'
                 "lines: a new map popup for this layer")
        self.view_buttons = {}
        views = QButtonGroup(self)
        changes_row = QHBoxLayout()
        changes_row.addWidget(section_label("Changes"))
        changes_row.addWidget(self.counts)
        changes_row.addStretch(1)
        for key, text in (("changes", "Changes only"), ("whole", "Whole template")):
            button = QToolButton()
            button.setText(text)
            button.setCheckable(True)
            button.setStyleSheet(chip_style())
            button.clicked.connect(lambda _checked, k=key: self._show(k))
            views.addButton(button)
            self.view_buttons[key] = button
            changes_row.addWidget(button)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))

        note = muted_label("The server checks the template before saving it. "
                           "The map shows the new popup from the next click.")
        back = QPushButton("Back to Editing")
        back.clicked.connect(self.reject)
        self.replace_button = QPushButton("Replace on the server")
        self.replace_button.setDefault(True)
        self.replace_button.setStyleSheet(
            f"QPushButton {{ background: {brand.accent()}; color: white; border: none; border-radius: 4px;"
            " padding: 5px 16px; font-weight: 600; }")
        self.replace_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(back)
        buttons.addWidget(self.replace_button)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addLayout(changes_row)
        layout.addWidget(self.view, 1)
        layout.addWidget(note)
        layout.addLayout(buttons)
        self._show("changes")

    def _show(self, key):
        self.view_buttons[key].setChecked(True)
        rows = diff_lines(self.diff if key == "changes" else template_diff(self._old, self._new, context=None))
        self.view.setPlainText("\n".join(text for _kind, text in rows))
        dark = brand.is_dark()
        selections = []
        block = self.view.document().firstBlock()
        for kind, _text in rows:
            if kind in _BACKGROUNDS:
                selection = QTextEdit.ExtraSelection()
                fmt = QTextCharFormat()
                fmt.setBackground(QColor(_BACKGROUNDS[kind][dark]))
                fmt.setProperty(QTextFormat.Property.FullWidthSelection, True)
                selection.format = fmt
                cursor = QTextCursor(block)
                selection.cursor = cursor
                selections.append(selection)
            block = block.next()
        self.view.setExtraSelections(selections)
