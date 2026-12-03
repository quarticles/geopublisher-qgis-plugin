"""“Apply Style?”: what an SLD brings to a QGIS layer before it's applied. A card like Commit
Publish: the style and the layer on top, what carries over, what QGIS can't read, and a note that
the layer's own style is kept."""

from html import escape

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QFontDatabase
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout

from ..core import sld_import
from . import brand
from .style import chip, color, line, muted_label, section_label


def rows(info, layer):
    """(label, value) rows for what carries over."""
    if info.raster:
        raster = info.raster_style
        out = [("Colours", raster.summary())]
        if raster.kind in ("pseudocolor", "paletted"):
            labels = [label for _value, _color, label in raster.entries if label]
            if labels:
                out.append(("Classes", ", ".join(labels[:5]) + ("…" if len(labels) > 5 else "")))
            hidden = sum(1 for _value, color, _label in raster.entries if color.alpha() == 0)
            if hidden:
                out.append(("Transparent", f"{hidden} entr{'y' if hidden == 1 else 'ies'}"))
        if raster.opacity < 1:
            out.append(("Opacity", f"{raster.opacity:.0%}"))
        return out
    out = []
    names = ", ".join(info.rule_names[:4]) + ("…" if len(info.rule_names) > 4 else "")
    if info.drawing_rules:
        out.append(("Rules", f"{info.drawing_rules}" + (f" · {names}" if names else "")))
    if info.scaled_rules:
        out.append(("Scale ranges", f"on {info.scaled_rules} rule{'' if info.scaled_rules == 1 else 's'}"))
    out.append(("Labels", "Yes" if info.labels else "None"))
    if info.fields:
        have = {f.name().lower() for f in layer.fields()}
        missing = [f for f in info.fields if f.lower() not in have]
        out.append(("Fields", ", ".join(info.fields) + (": all on the layer" if not missing
                                                         else f" · not on the layer: {', '.join(missing)}")))
    return out


class ApplyStyleDialog(QDialog):
    def __init__(self, title, layer, info, warnings, name, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Apply Style?")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        style = QLabel(title)
        style.setTextFormat(Qt.TextFormat.PlainText)
        style.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        style.setStyleSheet("font-size: 15px; font-weight: 700;")
        header.addWidget(style, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(muted_label("→"), 0, Qt.AlignmentFlag.AlignVCenter)
        target = QLabel(layer.name())
        target.setTextFormat(Qt.TextFormat.PlainText)
        target.setStyleSheet("font-size: 15px; font-weight: 700;")
        header.addWidget(target, 0, Qt.AlignmentFlag.AlignVCenter)
        geometry = sld_import.LAYER_WORDS.get(sld_import.layer_geometry(layer), "")
        if geometry or info.raster:
            header.addWidget(chip(geometry.capitalize() or "Raster"), 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("applyCard")
        card.setStyleSheet("#applyCard { background: palette(alternate-base); border: 1px solid palette(mid);"
                           " border-radius: 8px; }")
        body = QVBoxLayout(card)
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(8)
        body.addWidget(section_label("Carries over"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.setColumnMinimumWidth(0, 100)
        grid.setColumnStretch(1, 1)
        self.rows = rows(info, layer)
        for r, (label, value) in enumerate(self.rows):
            caption = muted_label(label)
            caption.setWordWrap(False)
            grid.addWidget(caption, r, 0, Qt.AlignmentFlag.AlignTop)
            text = QLabel(value)
            text.setTextFormat(Qt.TextFormat.PlainText)
            text.setWordWrap(True)
            grid.addWidget(text, r, 1)
        body.addLayout(grid)
        layout.addWidget(card)

        if warnings:
            count = f"QGIS can't read all of it ({len(warnings)})"
            self.warnings = QLabel(f"<b>{escape(count)}</b><br>" + "<br>".join(line("warning", w) for w in warnings))
            self.warnings.setWordWrap(True)
            self.warnings.setStyleSheet(f"border: 1px solid {color('warning')}; border-radius: 8px; padding: 8px;")
            layout.addWidget(self.warnings)
        else:
            self.warnings = None

        self.note = muted_label(
            f"The style is added to {layer.name()} as “{name}” and made current. Its style now stays in the "
            "layer's style list (Layer Properties → Style), and Undo puts it back. Nothing is sent to the server.")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.note)

        buttons = QDialogButtonBox()
        buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        self.apply_button = buttons.addButton("Apply Style", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setDefault(True)
        self.apply_button.setStyleSheet(
            f"QPushButton {{ background: {brand.accent()}; color: white; border: none; border-radius: 4px;"
            " padding: 5px 16px; font-weight: 600; }")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
