"""Graph look, Quarticle credit: marks, names, links and version, adapted to light/dark themes."""

import configparser
import os

from qgis.PyQt.QtCore import QByteArray, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QIcon, QImage, QPainter, QPalette, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer
from qgis.PyQt.QtWidgets import QApplication

PRODUCT = "GeoPublisher"
WEBSITE = "https://quarticle.ch"
WEBSITE_LABEL = "quarticle.ch"
CONTACT = "contact@quarticle.ch"

_ICONS = os.path.join(os.path.dirname(os.path.dirname(__file__)), "icons")
_GRAPH_MARK_COLOR = "#0c1d3a"


def version():
    parser = configparser.ConfigParser()
    parser.read(os.path.join(os.path.dirname(_ICONS), "metadata.txt"), encoding="utf-8")
    return parser.get("general", "version", fallback="")


def is_dark():
    palette = QApplication.palette()
    return palette.color(QPalette.ColorRole.Window).lightness() < 128


def text_color():
    return QApplication.palette().color(QPalette.ColorRole.WindowText).name()


def accent():
    """Quarticle blue, lightened on dark themes so links and the Publish button stay readable."""
    return "#5c9bff" if is_dark() else "#0058f8"


def can_render(svg_bytes):
    """Whether Qt can draw this SVG."""
    return QSvgRenderer(QByteArray(svg_bytes)).isValid()


def _render(svg_bytes, size):
    """The SVG drawn at `size`, centred and keeping its proportions. One Qt can't draw, or with an
    empty view box (viewBox="0 0 0 10"), gives a transparent pixmap or fills the size."""
    renderer = QSvgRenderer(QByteArray(svg_bytes))
    ratio = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
    image = QImage(int(size.width() * ratio), int(size.height() * ratio), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    if renderer.isValid():
        painter = QPainter(image)
        view = renderer.viewBoxF()
        if view.width() <= 0 or view.height() <= 0:
            default = renderer.defaultSize()
            view = QRectF(0, 0, default.width(), default.height())
        if view.width() > 0 and view.height() > 0:
            scale = min(image.width() / view.width(), image.height() / view.height())
            w, h = view.width() * scale, view.height() * scale
            renderer.render(painter, QRectF((image.width() - w) / 2, (image.height() - h) / 2, w, h))
        else:
            renderer.render(painter, QRectF(0, 0, image.width(), image.height()))
        painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def graph_mark(size=20, color=None):
    """The Graph mark in the theme's text colour (navy on light themes, light on dark ones),
    or in `color`."""
    with open(os.path.join(_ICONS, "graph-mark.svg"), "rb") as f:
        svg = f.read().replace(_GRAPH_MARK_COLOR.encode(), (color or text_color()).encode())
    return _render(svg, QSize(size, size))


def graph_icon():
    icon = QIcon()
    for size in (16, 24, 32, 48):
        icon.addPixmap(graph_mark(size))
    return icon


def quarticle_mark(size=32):
    with open(os.path.join(_ICONS, "quarticle-mark.svg"), "rb") as f:
        return _render(f.read(), QSize(size, size))


def link(url, label):
    return f'<a href="{url}" style="color:{accent()}; text-decoration:none;">{label}</a>'
