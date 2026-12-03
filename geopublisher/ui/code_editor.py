"""A plain-text editor for style and template bodies: fixed-width font, no wrapping (so the
indentation reads), and line numbers in a margin, so "line 32" in an error can be found."""

import re

from qgis.PyQt.QtCore import QRect, QSize, Qt
from qgis.PyQt.QtGui import QFontDatabase, QPainter, QPalette, QTextCursor
from qgis.PyQt.QtWidgets import QPlainTextEdit, QWidget

TAB_SPACES = 2
MARGIN_PADDING = 8           # either side of the line numbers
LINE_IN_ERROR = re.compile(r"\bline (\d+)", re.IGNORECASE)


class _LineNumbers(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_numbers_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    def __init__(self, placeholder="", parent=None):
        super().__init__(parent)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * TAB_SPACES)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText(placeholder)
        self._numbers = _LineNumbers(self)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._scroll_numbers)
        self._update_margin()

    # ── line numbers ────────────────────────────────────────────────────────

    def line_numbers_width(self):
        digits = len(str(max(1, self.blockCount())))
        return MARGIN_PADDING * 2 + self.fontMetrics().horizontalAdvance("9") * max(digits, 2)

    def _update_margin(self, *_):
        self.setViewportMargins(self.line_numbers_width(), 0, 0, 0)

    def _scroll_numbers(self, rect, dy):
        if dy:
            self._numbers.scroll(0, dy)
        else:
            self._numbers.update(0, rect.y(), self._numbers.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_margin()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        area = self.contentsRect()
        self._numbers.setGeometry(QRect(area.left(), area.top(), self.line_numbers_width(), area.height()))

    def paint_line_numbers(self, event):
        painter = QPainter(self._numbers)
        palette = self.palette()
        painter.fillRect(event.rect(), palette.color(QPalette.ColorRole.Window))      # set apart from the text
        painter.setPen(palette.color(QPalette.ColorRole.PlaceholderText))
        block = self.firstVisibleBlock()
        number = block.blockNumber() + 1
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        height = self.fontMetrics().height()
        width = self._numbers.width() - MARGIN_PADDING
        while block.isValid() and top <= event.rect().bottom():
            bottom = top + round(self.blockBoundingRect(block).height())
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(0, top, width, height, Qt.AlignmentFlag.AlignRight, str(number))
            block, top, number = block.next(), bottom, number + 1
        painter.end()

    # ── errors ──────────────────────────────────────────────────────────────

    def go_to_line(self, line):
        """Put the cursor at the start of a 1-based line and show it."""
        block = self.document().findBlockByNumber(max(line, 1) - 1)
        if not block.isValid():
            return False
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        # Selected from its end back to its start: the line stands out, and the view stays at the
        # start of the lines instead of scrolling to the end of a long one.
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        self.centerCursor()
        self.horizontalScrollBar().setValue(0)
        return True

    def show_error_line(self, message):
        """Go to the line an error names ("line 32", "line 4, column 7"), if it names one."""
        match = LINE_IN_ERROR.search(message or "")
        return bool(match) and self.go_to_line(int(match.group(1)))
