"""Shared look: plain text marks instead of icons, colours that read on light and dark themes."""

from html import escape

from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import QFormLayout, QFrame, QLabel, QSizePolicy

from .brand import accent, is_dark

MARKS = {"error": "✕", "warning": "!", "ok": "✓", "info": "•", "running": "…", "done": "✓", "failed": "✕",
         "pending": "○"}

_LIGHT = {"error": "#c62828", "warning": "#a15c00", "ok": "#2e7d32", "done": "#2e7d32", "failed": "#c62828"}
_DARK = {"error": "#ff7b7b", "warning": "#f0b44c", "ok": "#7ccf83", "done": "#7ccf83", "failed": "#ff7b7b"}


def color(level):
    return (_DARK if is_dark() else _LIGHT).get(level, "")


def muted_style():
    """Secondary text: the theme's placeholder colour (grey on light, light grey on dark)."""
    from qgis.PyQt.QtGui import QPalette
    from qgis.PyQt.QtWidgets import QApplication
    return f"color: {QApplication.palette().color(QPalette.ColorRole.PlaceholderText).name()};"


def line(level, text):
    """One line of rich text: a coloured mark followed by the (escaped) text."""
    c = color(level)
    mark = escape(MARKS.get(level, "•"))
    mark_html = f'<span style="color:{c}">{mark}</span>' if c else mark
    return f"{mark_html}&nbsp;&nbsp;{escape(text)}"


def lines(items):
    return "<br>".join(line(level, text) for level, text in items)


def error_label():
    label = QLabel()
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {color('error')};")
    label.hide()
    return label


def muted_label(text=""):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(muted_style())
    return label


def divider():
    frame = QFrame()
    frame.setFrameShape(QFrame.Shape.HLine)
    frame.setFrameShadow(QFrame.Shadow.Sunken)
    return frame


# Layer status and availability, coloured like Graph's status pills (green / amber / red / grey).
STATUS_LEVEL = {"Ready": "ok", "Pending": "warning", "Failed": "error", "Unknown": "",
                "Available": "ok", "Unavailable": "error"}


def status_color(label):
    """Colour of a status or availability label; the muted text colour for Unknown."""
    return color(STATUS_LEVEL.get(label, "")) or muted_style()[len("color: "):-1]


def dot_icon(hex_color, size=10):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(hex_color))
    painter.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    painter.end()
    return QIcon(pixmap)


def chip_style():
    """Graph's legend chips: rounded, outlined, accent colour when selected."""
    return ("QToolButton { border: 1px solid palette(mid); border-radius: 10px; padding: 1px 6px; }"
            f"QToolButton:checked {{ border-color: {accent()}; color: {accent()}; }}")


def section_label(text):
    """Small upper-case caption in front of a group of chips ("STATUS", "AVAILABILITY")."""
    label = QLabel(text.upper())
    label.setStyleSheet(muted_style() + " font-size: 10px; font-weight: 600;")
    return label


def chip(text, border="palette(mid)", background="transparent", foreground="", mono=False):
    """A rounded label with an outline, as Graph shows a workspace, a layer kind or a use case."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setStyleSheet(f"border: 1px solid {border}; background: {background}; border-radius: 9px;"
                       f" padding: 1px 7px; font-weight: 600;" + (f" color: {foreground};" if foreground else ""))
    if mono:
        label.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)     # its text's size, not the row's
    return label



def set_row_visible(form, field, visible):
    """Show or hide the row of `form` (a QFormLayout) that holds `field`, with its label.

    A hidden row takes no space. Qt 6.4+ does this with setRowVisible; Qt 5 (QGIS 3) keeps a hidden
    row's spacing, so there the row is taken out of the form and put back where it was. The form
    remembers its rows' order on the first call, so the caller keeps a reference to it."""
    if hasattr(form, "setRowVisible"):
        form.setRowVisible(field, visible)
        return
    rows = getattr(form, "_rows_in_order", None)
    if rows is None:                    # the first call: every row is still in the form
        rows = form._rows_in_order = [(form.labelForField(widget), widget) for widget in _row_widgets(form)]
    at = next(i for i, (_label, widget) in enumerate(rows) if widget is field)
    label = rows[at][0]
    in_form = form.indexOf(field) >= 0
    if visible and not in_form:
        above = [widget for _label, widget in rows[:at] if form.indexOf(widget) >= 0]
        form.insertRow(form.getWidgetPosition(above[-1])[0] + 1 if above else 0, label, field)
    elif not visible and in_form:
        form.takeRow(field)
    for widget in (label, field):
        if widget is not None:
            widget.setVisible(visible)


def _row_widgets(form):
    """The widget of each of the form's rows (its field, or the widget spanning the row)."""
    for row in range(form.rowCount()):
        item = form.itemAt(row, QFormLayout.ItemRole.FieldRole) or form.itemAt(row, QFormLayout.ItemRole.SpanningRole)
        if item is not None and item.widget() is not None:
            yield item.widget()
