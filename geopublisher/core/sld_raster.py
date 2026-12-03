"""A raster SLD (RasterSymbolizer) as a QGIS raster renderer: QGIS doesn't read raster SLDs itself
("Layer type 1 not supported"). The inverse of style_export's raster writer, so a raster style the
plugin exports comes back the same:

  ColorMap type="ramp"                      → singleband pseudocolor, Linear
  ColorMap type="intervals"                 → singleband pseudocolor, Discrete (the bound one step back)
  ColorMap type="values", with a band       → singleband pseudocolor, Exact
  ColorMap type="values", no ChannelSelection → paletted / unique values
  Red, Green and Blue channels              → multiband color
  a gray channel or nothing                 → singleband gray (stretched to the band's min and max)

Each ColorMapEntry keeps its colour, label and opacity; Opacity is the renderer's opacity.
"""

import math
import re
from dataclasses import dataclass, field

from qgis.core import (
    Qgis,
    QgsColorRampShader,
    QgsContrastEnhancement,
    QgsMultiBandColorRenderer,
    QgsPalettedRasterRenderer,
    QgsRasterShader,
    QgsSingleBandGrayRenderer,
    QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt.QtGui import QColor

from .sld_check import element_text as _text
from .sld_check import local_name as _local

TYPES = {"ramp": Qgis.ShaderInterpolationMethod.Linear,
         "intervals": Qgis.ShaderInterpolationMethod.Discrete,
         "values": Qgis.ShaderInterpolationMethod.Exact}
LARGEST = 1.7976931348623157e308                 # what style_export writes for an infinite bound
STATS_SAMPLE = 250_000                           # pixels read for a gray or RGB stretch


def _child(element, name):
    return next((c for c in element if _local(c.tag) == name), None) if element is not None else None


def _band(channel, unread):
    """The band number of a channel's SourceChannelName ("1", "band_2", "Band3"); band 1, said so,
    for a name without a number ("red", "nir")."""
    name = _text(_child(channel, "sourcechannelname"))
    digits = re.findall(r"\d+", name)
    if digits:
        return int(digits[-1])
    if name:
        unread.append(f"the channel name “{name}”, which isn't a band number: band 1 is used")
    return 1


@dataclass
class RasterStyle:
    kind: str = "gray"                           # gray | rgb | pseudocolor | paletted
    bands: list = field(default_factory=lambda: [1])
    color_map: str = ""                          # ramp | intervals | values
    entries: list = field(default_factory=list)   # (quantity, QColor, label)
    opacity: float = 1.0
    unread: list = field(default_factory=list)   # what QGIS won't get

    def summary(self):
        if self.kind in ("pseudocolor", "paletted"):
            count = len(self.entries)
            what = {"ramp": "colour ramp", "intervals": "classes", "values": "values"}[self.color_map]
            return f"{what} · {count} entr{'y' if count == 1 else 'ies'} · band {self.bands[0]}"
        if self.kind == "rgb":
            return "red, green, blue: bands " + ", ".join(str(b) for b in self.bands)
        return f"gray · band {self.bands[0]}"


def read(symbolizer):
    """A RasterStyle from a RasterSymbolizer element."""
    style = RasterStyle()
    opacity = _text(_child(symbolizer, "opacity"))
    try:
        style.opacity = min(max(float(opacity), 0.0), 1.0) if opacity else 1.0
    except ValueError:
        style.unread.append(f"Opacity “{opacity}”")
    channels = _child(symbolizer, "channelselection")
    rgb = [_child(channels, c) for c in ("redchannel", "greenchannel", "bluechannel")]
    gray = _child(channels, "graychannel")
    color_map = _child(symbolizer, "colormap")
    if color_map is not None and any(_local(c.tag) in ("categorize", "interpolate") for c in color_map):
        style.unread.append("an SE 1.1 colour map (Categorize / Interpolate): drawn in gray")
        color_map = None
    if any(c is not None for c in rgb) and (color_map is not None or not all(c is not None for c in rgb)):
        style.unread.append("the red, green and blue channels: QGIS needs all three and no ColorMap")
    if color_map is not None:
        style.color_map = (color_map.get("type") or "ramp").lower()
        if style.color_map not in TYPES:
            style.unread.append(f"ColorMap type “{style.color_map}”, read as a ramp")
            style.color_map = "ramp"
        style.kind = "paletted" if style.color_map == "values" and channels is None else "pseudocolor"
        style.bands = [_band(gray, style.unread) if gray is not None else 1]
        for entry in color_map:
            if _local(entry.tag) != "colormapentry":
                continue
            try:
                value = float(entry.get("quantity", ""))
            except ValueError:
                style.unread.append(f"a ColorMapEntry without a number quantity ({entry.get('quantity')!r})")
                continue
            color = QColor(entry.get("color", "#000000"))
            try:
                color.setAlphaF(min(max(float(entry.get("opacity", "1")), 0.0), 1.0))
            except ValueError:
                pass
            style.entries.append((value, color, entry.get("label") or ""))
        style.entries.sort(key=lambda e: e[0])          # QGIS looks values up in ascending order
        if not style.entries:
            style.unread.append("an empty ColorMap: drawn in gray")
            style.kind, style.color_map = "gray", ""
    elif all(c is not None for c in rgb):
        style.kind, style.bands = "rgb", [_band(c, style.unread) for c in rgb]
    else:
        style.bands = [_band(gray, style.unread) if gray is not None else 1]
    if any(_local(c.tag) in ("normalize", "histogram") for c in symbolizer.iter()):   # on any channel too
        style.unread.append("ContrastEnhancement (Normalize / Histogram): QGIS stretches to the band's "
                            "minimum and maximum")
    for name, words in (("shadedrelief", "ShadedRelief"), ("imageoutline", "ImageOutline")):
        if _child(symbolizer, name) is not None:
            style.unread.append(words)
    if any(_local(c.tag) == "function" for c in symbolizer.iter()):
        style.unread.append("functions in the RasterSymbolizer")
    return style


def from_style(scope):
    """A RasterStyle from a style's first RasterSymbolizer, saying what else it leaves out: other
    raster symbolizers, and scale ranges (a QGIS raster style has none)."""
    symbolizers = [e for e in scope.iter() if _local(e.tag) == "rastersymbolizer"]
    style = read(symbolizers[0])
    if len(symbolizers) > 1:
        style.unread.append(f"{len(symbolizers) - 1} more raster symbolizer{'' if len(symbolizers) == 2 else 's'}: "
                            "only the first is used")
    if any(_local(e.tag) in ("minscaledenominator", "maxscaledenominator") for e in scope.iter()):
        style.unread.append("scale ranges: the raster is drawn at every scale")
    return style


def renderer(style, layer):
    """The QGIS renderer for `style` on the raster `layer`."""
    provider = layer.dataProvider()
    band = style.bands[0]
    if style.kind == "rgb":
        out = QgsMultiBandColorRenderer(provider, *style.bands)
        for setter, b in zip((out.setRedContrastEnhancement, out.setGreenContrastEnhancement,
                              out.setBlueContrastEnhancement), style.bands):
            setter(_stretch(provider, b))
    elif style.kind == "paletted":
        out = QgsPalettedRasterRenderer(provider, band, [
            QgsPalettedRasterRenderer.Class(value, color, label or _number(value))
            for value, color, label in style.entries])
    elif style.kind == "pseudocolor":
        method = TYPES[style.color_map]
        items = []
        for quantity, color, label in style.entries:
            value = quantity
            if abs(value) >= LARGEST:
                value = math.copysign(math.inf, value)
            elif method == Qgis.ShaderInterpolationMethod.Discrete:
                value = math.nextafter(value, -math.inf)      # style_export wrote the next double up
            items.append(QgsColorRampShader.ColorRampItem(value, color, label or _number(quantity)))
        finite = [i.value for i in items if math.isfinite(i.value)] or [0.0]
        ramp = QgsColorRampShader(min(finite), max(finite))
        ramp.setColorRampType(method)
        ramp.setColorRampItemList(items)
        shader = QgsRasterShader()
        shader.setRasterShaderFunction(ramp)
        out = QgsSingleBandPseudoColorRenderer(provider, band, shader)
        out.setClassificationMin(min(finite))
        out.setClassificationMax(max(finite))
    else:
        out = QgsSingleBandGrayRenderer(provider, band)
        out.setContrastEnhancement(_stretch(provider, band))
    out.setOpacity(style.opacity)
    return out


def _stretch(provider, band):
    contrast = QgsContrastEnhancement(provider.dataType(band))
    contrast.setContrastEnhancementAlgorithm(QgsContrastEnhancement.ContrastEnhancementAlgorithm.StretchToMinimumMaximum)
    stats = provider.bandStatistics(band, Qgis.RasterBandStatistic.Min | Qgis.RasterBandStatistic.Max,
                                    provider.extent(), STATS_SAMPLE)
    contrast.setMinimumValue(stats.minimumValue)
    contrast.setMaximumValue(stats.maximumValue)
    return contrast


def _number(value):
    return str(int(value)) if float(value).is_integer() and math.isfinite(value) else repr(value)

