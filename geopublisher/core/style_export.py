import math
import re
import tempfile
import os
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from qgis.core import Qgis

from . import sld_check

# How a QGIS colour ramp reads values, as a GeoServer ColorMap type.
COLOR_MAP_TYPES = {
    Qgis.ShaderInterpolationMethod.Linear: "ramp",
    Qgis.ShaderInterpolationMethod.Discrete: "intervals",
    Qgis.ShaderInterpolationMethod.Exact: "values",
}


def quantity(value):
    """A ColorMapEntry quantity Java reads back as the same double: the shortest repr, not a rounded
    "%.6g" (which turned 1234567 into 1.23457e+06). An infinite bound, which QGIS puts on the last
    discrete class, becomes the largest double, since GeoServer can't read "inf"."""
    value = float(value)
    if math.isinf(value):
        value = math.copysign(1.7976931348623157e308, value)
    return str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)


def attribute(text):
    """Text for an XML attribute in double quotes: QGIS's default class labels ("<= 10", "> 250")
    and labels with & or quotes otherwise break the SLD."""
    return escape(str(text), {'"': "&quot;"})


def entry_opacity(color):
    """A ColorMapEntry opacity from a QGIS class colour's alpha (the class's Opacity in the
    Symbology tab): "0" hides the class's pixels on Graph's map as in QGIS."""
    return f"{color.alphaF():.3g}" if hasattr(color, "alphaF") else "1"


def discrete_bound(value):
    """QGIS's Discrete class takes values <= its bound; GeoServer's intervals take values < the next
    entry's quantity. The next double up makes them agree on a value equal to the bound."""
    return value if math.isinf(value) else math.nextafter(value, math.inf)


class StyleExporter:

    @staticmethod
    def export(layer):
        """layer_to_sld, with the QGIS markers GeoServer can't draw swapped for the closest one it
        can. Returns (ok, sld or error, [(old marker, new marker), ...])."""
        ok, sld = StyleExporter.layer_to_sld(layer)
        if not ok:
            return ok, sld, []
        sld, replaced = sld_check.replace_marks(sld_check.declare_xlink(sld))
        return ok, sld, replaced

    @staticmethod
    def layer_to_sld(layer):
        """Export the current layer style to an SLD string.

        For raster layers: reads the QGIS renderer and builds a proper
        RasterSymbolizer SLD (Pseudocolor, Paletted, RGB, or Gray/Hillshade).

        For vector layers (in order of reliability):
        1. renderer.toSld() via QDomDocument — preserves colours exactly — then the labels.
        2. saveSldStyle() fallback — patch empty Fill/Stroke from renderer.
        Then lowercases all PropertyName values to match PostGIS columns.
        """
        from qgis.core import QgsRasterLayer
        if isinstance(layer, QgsRasterLayer):
            return StyleExporter._raster_to_sld(layer)

        sld = StyleExporter._renderer_to_sld(layer)
        if sld:
            sld = StyleExporter._lowercase_property_names(sld)
            return True, sld

        # Fallback: saveSldStyle + colour patch
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                suffix=".sld", delete=False, mode="w", encoding="utf-8"
            ) as tmp:
                tmp_path = tmp.name

            layer.saveSldStyle(tmp_path)

            if not os.path.exists(tmp_path):
                return False, "SLD export produced no output file"

            with open(tmp_path, "r", encoding="utf-8") as f:
                sld = f.read()

            if not sld.strip() or "StyledLayerDescriptor" not in sld:
                return False, "SLD export produced invalid output"

            sld = StyleExporter._patch_empty_symbolizers(sld, layer)
            sld = StyleExporter._lowercase_property_names(sld)
            return True, sld

        except Exception as e:
            return False, str(e)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass

    # ── Raster SLD generation ─────────────────────────────────────────────────

    @staticmethod
    def _raster_to_sld(layer):
        """Build a complete SLD 1.0.0 with RasterSymbolizer from a raster layer.

        Handles:
          QgsSingleBandPseudoColorRenderer  → ColorMap type="ramp", "intervals" (Discrete) or "values" (Exact)
          QgsPalettedRasterRenderer         → ColorMap type="values"
          QgsMultiBandColorRenderer         → ChannelSelection (RGB)
          QgsSingleBandGrayRenderer         → ChannelSelection + ContrastEnhancement
          QgsHillshadeRenderer              → same as Gray
          everything else                   → single-band gray fallback
        """
        try:
            from qgis.core import (
                QgsSingleBandGrayRenderer,
                QgsSingleBandPseudoColorRenderer,
                QgsMultiBandColorRenderer,
                QgsPalettedRasterRenderer,
                QgsHillshadeRenderer,
            )
            r = layer.renderer()
            opacity = getattr(r, "opacity", lambda: 1.0)()

            if isinstance(r, QgsSingleBandPseudoColorRenderer):
                sym = StyleExporter._pseudocolor_symbolizer(r, opacity)
            elif isinstance(r, QgsPalettedRasterRenderer):
                sym = StyleExporter._paletted_symbolizer(r, opacity)
            elif isinstance(r, QgsMultiBandColorRenderer):
                sym = StyleExporter._multiband_symbolizer(r, opacity)
            else:
                # Gray / Hillshade / unknown — single-band gray
                if isinstance(r, QgsSingleBandGrayRenderer):
                    band = r.inputBand()
                elif isinstance(r, QgsHillshadeRenderer):
                    band = r.band()
                else:
                    band = 1
                sym = StyleExporter._gray_symbolizer(band, opacity)

            sld = StyleExporter._raster_sld_wrap(escape(layer.name()), sym)
            try:
                ET.fromstring(sld.encode("utf-8"))      # never send Graph an SLD it can't read
            except ET.ParseError as e:
                return False, f"Raster SLD generation produced invalid XML: {e}"
            return True, sld

        except Exception as e:
            return False, f"Raster SLD generation failed: {e}"

    @staticmethod
    def _raster_sld_wrap(layer_name, symbolizer_xml):
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<StyledLayerDescriptor version="1.0.0"\n'
            '  xmlns="http://www.opengis.net/sld"\n'
            '  xmlns:ogc="http://www.opengis.net/ogc"\n'
            '  xmlns:xlink="http://www.w3.org/1999/xlink"\n'
            '  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"\n'
            '  xsi:schemaLocation="http://www.opengis.net/sld\n'
            '    http://schemas.opengis.net/sld/1.0.0/StyledLayerDescriptor.xsd">\n'
            '  <NamedLayer>\n'
            f'    <Name>{layer_name}</Name>\n'
            '    <UserStyle>\n'
            f'      <Title>{layer_name}</Title>\n'
            '      <FeatureTypeStyle>\n'
            '        <Rule>\n'
            f'{symbolizer_xml}\n'
            '        </Rule>\n'
            '      </FeatureTypeStyle>\n'
            '    </UserStyle>\n'
            '  </NamedLayer>\n'
            '</StyledLayerDescriptor>'
        )

    @staticmethod
    def _pseudocolor_symbolizer(r, opacity):
        band = r.band()
        entries = ""
        ramp_type = "ramp"
        shader = r.shader()
        if shader:
            fn = shader.rasterShaderFunction()
            if hasattr(fn, "colorRampItemList"):
                ramp_type = COLOR_MAP_TYPES.get(fn.colorRampType(), "ramp")
                for item in fn.colorRampItemList():
                    color = item.color.name() if hasattr(item.color, "name") else str(item.color)
                    label = attribute(item.label or quantity(item.value))
                    value = discrete_bound(item.value) if ramp_type == "intervals" else item.value
                    entries += (
                        f'              <ColorMapEntry color="{color}"'
                        f' quantity="{quantity(value)}"'
                        f' label="{label}" opacity="{entry_opacity(item.color)}"/>\n'
                    )
        if not entries:
            entries = (
                '              <ColorMapEntry color="#000000" quantity="0" label="Low" opacity="1"/>\n'
                '              <ColorMapEntry color="#ffffff" quantity="255" label="High" opacity="1"/>\n'
            )
        return (
            f'          <RasterSymbolizer>\n'
            f'            <Opacity>{opacity:.3g}</Opacity>\n'
            f'            <ChannelSelection>\n'
            f'              <GrayChannel>\n'
            f'                <SourceChannelName>{band}</SourceChannelName>\n'
            f'              </GrayChannel>\n'
            f'            </ChannelSelection>\n'
            f'            <ColorMap type="{ramp_type}">\n'
            f'{entries}'
            f'            </ColorMap>\n'
            f'          </RasterSymbolizer>'
        )

    @staticmethod
    def _paletted_symbolizer(r, opacity):
        entries = ""
        for cls in r.classes():
            color = cls.color.name() if hasattr(cls.color, "name") else str(cls.color)
            label = attribute(cls.label or quantity(cls.value))
            entries += (
                f'              <ColorMapEntry color="{color}"'
                f' quantity="{quantity(cls.value)}"'
                f' label="{label}" opacity="{entry_opacity(cls.color)}"/>\n'
            )
        if not entries:
            entries = '              <ColorMapEntry color="#808080" quantity="0" label="No data" opacity="0"/>\n'
        return (
            f'          <RasterSymbolizer>\n'
            f'            <Opacity>{opacity:.3g}</Opacity>\n'
            f'            <ColorMap type="values">\n'
            f'{entries}'
            f'            </ColorMap>\n'
            f'          </RasterSymbolizer>'
        )

    @staticmethod
    def _multiband_symbolizer(r, opacity):
        red   = r.redBand()
        green = r.greenBand()
        blue  = r.blueBand()
        return (
            f'          <RasterSymbolizer>\n'
            f'            <Opacity>{opacity:.3g}</Opacity>\n'
            f'            <ChannelSelection>\n'
            f'              <RedChannel>'
            f'<SourceChannelName>{red}</SourceChannelName>'
            f'</RedChannel>\n'
            f'              <GreenChannel>'
            f'<SourceChannelName>{green}</SourceChannelName>'
            f'</GreenChannel>\n'
            f'              <BlueChannel>'
            f'<SourceChannelName>{blue}</SourceChannelName>'
            f'</BlueChannel>\n'
            f'            </ChannelSelection>\n'
            f'          </RasterSymbolizer>'
        )

    @staticmethod
    def _gray_symbolizer(band, opacity):
        return (
            f'          <RasterSymbolizer>\n'
            f'            <Opacity>{opacity:.3g}</Opacity>\n'
            f'            <ChannelSelection>\n'
            f'              <GrayChannel>\n'
            f'                <SourceChannelName>{band}</SourceChannelName>\n'
            f'              </GrayChannel>\n'
            f'            </ChannelSelection>\n'
            f'            <ContrastEnhancement>\n'
            f'              <GammaValue>1.0</GammaValue>\n'
            f'            </ContrastEnhancement>\n'
            f'          </RasterSymbolizer>'
        )

    # ── Primary: renderer.toSld() via QDomDocument ────────────────────────────

    @staticmethod
    def _renderer_to_sld(layer):
        """Build a complete SLD 1.0.0 string using QGIS renderer.toSld().

        renderer.toSld() produces SE 1.1.0 markup (se: prefix, SvgParameter).
        We declare xmlns:se so the DOM is well-formed, then convert to SLD 1.0.0
        (sld: prefix, CssParameter) which GeoServer's REST endpoint expects.
        """
        try:
            from qgis.PyQt.QtXml import QDomDocument

            doc = QDomDocument()

            root = doc.createElement("StyledLayerDescriptor")
            root.setAttribute("version", "1.0.0")
            root.setAttribute("xmlns",     "http://www.opengis.net/sld")
            root.setAttribute("xmlns:sld", "http://www.opengis.net/sld")
            root.setAttribute("xmlns:se",  "http://www.opengis.net/se")
            root.setAttribute("xmlns:ogc", "http://www.opengis.net/ogc")
            root.setAttribute("xmlns:gml", "http://www.opengis.net/gml")
            root.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink")   # ExternalGraphic hrefs
            doc.appendChild(root)

            named_layer = doc.createElement("NamedLayer")
            root.appendChild(named_layer)
            name_el = doc.createElement("Name")
            name_el.appendChild(doc.createTextNode(layer.name()))
            named_layer.appendChild(name_el)

            user_style = doc.createElement("UserStyle")
            named_layer.appendChild(user_style)
            style_name = doc.createElement("Name")
            style_name.appendChild(doc.createTextNode(layer.name()))
            user_style.appendChild(style_name)

            fts = doc.createElement("FeatureTypeStyle")
            user_style.appendChild(fts)

            # QGIS 3.44+ (and 4.x) take a QgsSldExportContext; older versions a props dict.
            props = StyleExporter._layer_scale(layer)
            renderer = layer.renderer()
            try:
                renderer.toSld(doc, fts, StyleExporter._sld_context(props))
            except (ImportError, AttributeError, TypeError):
                renderer.toSld(doc, fts, props)
            StyleExporter._labels_to_sld(layer, fts, props)

            raw = doc.toString(2)
            if not raw or "Symbolizer" not in raw:
                return None

            # ── Convert SE 1.1.0 → SLD 1.0.0 ─────────────────────────────────
            sld = StyleExporter._se_to_sld10(raw)
            return sld

        except Exception:
            return None

    @staticmethod
    def _layer_scale(layer):
        """The layer's own scale range (Layer Properties → Rendering → Scale dependent visibility),
        as the props QGIS's Save as SLD gives the renderer and the labels: QGIS then puts it on
        every rule, keeping the part of a rule's own range inside it. Without it Graph's map drew
        the layer at every zoom. QGIS's minimum scale is the most zoomed-out one (SLD
        MaxScaleDenominator); 0 means no limit."""
        if not layer.hasScaleBasedVisibility():
            return {}
        props = {}
        if layer.maximumScale():
            props["scaleMinDenom"] = str(layer.maximumScale())
        if layer.minimumScale():
            props["scaleMaxDenom"] = str(layer.minimumScale())
        return props

    @staticmethod
    def _sld_context(props):
        from qgis.core import QgsSldExportContext
        context = QgsSldExportContext()
        context.setExtraProperties(props)
        return context

    @staticmethod
    def _labels_to_sld(layer, fts, props=None):
        """The layer's labels, as QGIS's own Save as SLD writes them: a Rule with a TextSymbolizer
        after the symbols (with the labels' scale range, rule filters, halo and placement). The
        renderer leaves them out, so without this Graph's map had no labels."""
        labeling = layer.labeling() if layer.labelsEnabled() else None
        if labeling is None:
            return
        if props and labeling.type() == "simple":
            # Simple labels ignore the layer's scale range; as a one-rule labeling they take it.
            from qgis.core import QgsPalLayerSettings, QgsRuleBasedLabeling
            root = QgsRuleBasedLabeling.Rule(None)
            root.appendChild(QgsRuleBasedLabeling.Rule(QgsPalLayerSettings(labeling.settings())))
            labeling = QgsRuleBasedLabeling(root)
        try:
            labeling.toSld(fts, StyleExporter._sld_context(props or {}))
        except (ImportError, AttributeError, TypeError):
            labeling.toSld(fts, dict(props or {}))

    @staticmethod
    def _se_to_sld10(sld_text):
        """Convert SE 1.1.0 markup to SLD 1.0.0 so GeoServer accepts it.

        Changes:
        - se:Foo  →  sld:Foo  (all SE-namespaced elements)
        - sld:SvgParameter  →  sld:CssParameter  (SE uses SvgParameter; SLD 1.0.0 uses CssParameter)
        - remove sld:Description blocks (not part of SLD 1.0.0)
        - drop the now-unused xmlns:se declaration
        """
        # se: prefix → sld:
        result = sld_text.replace('<se:', '<sld:').replace('</se:', '</sld:')
        # SvgParameter (SE) → CssParameter (SLD 1.0.0)
        result = result.replace('sld:SvgParameter', 'sld:CssParameter')
        # Strip Description blocks not supported in SLD 1.0.0
        result = re.sub(
            r'\s*<sld:Description>.*?</sld:Description>', '',
            result, flags=re.DOTALL
        )
        # Drop the se namespace declaration (no longer needed)
        result = re.sub(r'\s*xmlns:se="[^"]*"', '', result)
        return result

    # ── Fallback colour patch ─────────────────────────────────────────────────

    @staticmethod
    def _patch_empty_symbolizers(sld_text, layer):
        """Inject actual renderer colours into empty <Fill/> and <Stroke/>
        elements.  Used only when _renderer_to_sld() is unavailable."""
        try:
            renderer = layer.renderer()
            cat_map = {}
            fallback_colors = None

            # Build label → (fill, stroke, stroke_width) from renderer
            try:
                if hasattr(renderer, 'categories'):
                    for cat in renderer.categories():
                        try:
                            sym = cat.symbol()
                            if not (sym and sym.symbolLayerCount() > 0):
                                continue
                            sl = sym.symbolLayer(0)
                            fill = sl.color().name()
                            stroke = '#333333'
                            width = '0.26'
                            try:
                                stroke = sl.strokeColor().name()
                            except Exception:
                                pass
                            try:
                                width = str(round(sl.strokeWidth(), 3))
                            except Exception:
                                pass
                            entry = (fill, stroke, width)
                            cat_map[str(cat.label())] = entry
                            # also index by value for robustness
                            try:
                                v = str(cat.value())
                                if v and v not in cat_map:
                                    cat_map[v] = entry
                            except Exception:
                                pass
                            if fallback_colors is None:
                                fallback_colors = entry
                        except Exception:
                            continue

                elif hasattr(renderer, 'symbol'):
                    sym = renderer.symbol()
                    if sym and sym.symbolLayerCount() > 0:
                        sl = sym.symbolLayer(0)
                        fallback_colors = (
                            sl.color().name(),
                            sl.strokeColor().name() if hasattr(sl, 'strokeColor') else '#333333',
                            str(round(sl.strokeWidth(), 3)) if hasattr(sl, 'strokeWidth') else '0.26',
                        )
            except Exception:
                pass

            if not cat_map and not fallback_colors:
                return sld_text

            def patch_rule(m):
                block = m.group(0)
                name_m = re.search(
                    r'<(?:sld:)?Name>([^<]+)</(?:sld:)?Name>', block
                )
                rule_name = name_m.group(1).strip() if name_m else None
                colors = cat_map.get(rule_name) or fallback_colors
                if not colors:
                    return block

                fill_col, stroke_col, stroke_w = colors

                if re.search(r'<(?:sld:)?Fill\s*/>', block):
                    block = re.sub(
                        r'<(?:sld:)?Fill\s*/>',
                        (f'<sld:Fill>'
                         f'<sld:CssParameter name="fill">{fill_col}</sld:CssParameter>'
                         f'<sld:CssParameter name="fill-opacity">1</sld:CssParameter>'
                         f'</sld:Fill>'),
                        block,
                    )

                if re.search(r'<(?:sld:)?Stroke\s*/>', block):
                    block = re.sub(
                        r'<(?:sld:)?Stroke\s*/>',
                        (f'<sld:Stroke>'
                         f'<sld:CssParameter name="stroke">{stroke_col}</sld:CssParameter>'
                         f'<sld:CssParameter name="stroke-width">{stroke_w}</sld:CssParameter>'
                         f'</sld:Stroke>'),
                        block,
                    )
                return block

            return re.sub(
                r'<(?:sld:)?Rule>.*?</(?:sld:)?Rule>',
                patch_rule, sld_text, flags=re.DOTALL,
            )

        except Exception:
            return sld_text

    # ── Post-processing (always applied) ─────────────────────────────────────

    @staticmethod
    def _lowercase_property_names(sld_text):
        """Lowercase all <ogc:PropertyName> values to match PostGIS column names.

        ogr2ogr lowercases column names on import, so filters referencing
        e.g. TYPE must be rewritten to type to match the actual table.
        """
        return re.sub(
            r'(<(?:ogc:)?PropertyName>)([^<]+)(</(?:ogc:)?PropertyName>)',
            lambda m: m.group(1) + m.group(2).lower() + m.group(3),
            sld_text,
        )
