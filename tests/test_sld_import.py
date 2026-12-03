"""Applying an SLD to a QGIS layer: what's checked first, what carries over (round trips through
the plugin's own export), the layer's style kept with Undo, and the Styles tab's button."""

import os
import unittest
from unittest import mock

from qgis_env import app

app()

from qgis.core import (  # noqa: E402
    QgsCategorizedSymbolRenderer,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsProject,
    QgsRasterLayer,
    QgsRendererCategory,
    QgsRuleBasedRenderer,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)

from geopublisher.core import sld_import  # noqa: E402
from geopublisher.core.style_export import StyleExporter  # noqa: E402
from test_publish import make_raster  # noqa: E402

HEAD = ('<?xml version="1.0" encoding="UTF-8"?><StyledLayerDescriptor version="1.0.0" '
        'xmlns="http://www.opengis.net/sld" xmlns:ogc="http://www.opengis.net/ogc" '
        'xmlns:xlink="http://www.w3.org/1999/xlink"><NamedLayer><Name>pois</Name><UserStyle><Name>pois</Name>'
        '<FeatureTypeStyle>')
TAIL = "</FeatureTypeStyle></UserStyle></NamedLayer></StyledLayerDescriptor>"


def sld(*rules):
    return HEAD + "".join(rules) + TAIL


def mark(name="circle", fill="#ff0000"):
    return (f"<PointSymbolizer><Graphic><Mark><WellKnownName>{name}</WellKnownName><Fill>"
            f'<CssParameter name="fill">{fill}</CssParameter></Fill></Mark><Size>8</Size></Graphic></PointSymbolizer>')


LINE = '<LineSymbolizer><Stroke><CssParameter name="stroke">#0000ff</CssParameter></Stroke></LineSymbolizer>'
AREA = '<PolygonSymbolizer><Fill><CssParameter name="fill">#00ff00</CssParameter></Fill></PolygonSymbolizer>'
LABEL = "<TextSymbolizer><Label><ogc:PropertyName>name</ogc:PropertyName></Label></TextSymbolizer>"
RASTER = ('<RasterSymbolizer><ColorMap><ColorMapEntry color="#000000" quantity="0"/>'
          '<ColorMapEntry color="#ffffff" quantity="10"/></ColorMap></RasterSymbolizer>')


def rule(*symbolizers, name="", filter_field="", value="", scale=0):
    out = "<Rule>" + (f"<Name>{name}</Name>" if name else "")
    if filter_field:
        out += (f"<ogc:Filter><ogc:PropertyIsEqualTo><ogc:PropertyName>{filter_field}</ogc:PropertyName>"
                f"<ogc:Literal>{value}</ogc:Literal></ogc:PropertyIsEqualTo></ogc:Filter>")
    if scale:
        out += f"<MaxScaleDenominator>{scale}</MaxScaleDenominator>"
    return out + "".join(symbolizers) + "</Rule>"


def layer(geometry="Point", fields="name:string&field=cat:string"):
    return QgsVectorLayer(f"{geometry}?crs=EPSG:3857&field={fields}", "pois", "memory")


class AnalyseTest(unittest.TestCase):
    def test_summary(self):
        info = sld_import.analyse(sld(rule(mark(), name="hospital", filter_field="cat", value="h"),
                                      rule(mark()), rule(LABEL, scale=100000)))
        self.assertTrue(info.valid)
        self.assertEqual(info.geometries, {sld_import.POINT})
        self.assertEqual((info.rules, info.drawing_rules), (3, 2))
        self.assertEqual(info.summary(), "points style · 3 rules · labels · fields: cat, name")

    def test_invalid(self):
        self.assertFalse(sld_import.analyse("<StyledLayerDescriptor").valid)
        self.assertIn("FeatureTypeStyle", sld_import.analyse(
            '<StyledLayerDescriptor version="1.0.0"><NamedLayer/></StyledLayerDescriptor>').errors[1])

    def test_which_layers_can_take_it(self):
        points, lines, areas = (sld_import.analyse(sld(rule(x))) for x in (mark(), LINE, AREA))
        why = sld_import.why_not
        self.assertEqual(why(points, layer()), "")
        self.assertEqual(why(points, layer("Polygon")), "")                     # at each centroid
        self.assertIn("points drawn at each centroid", sld_import.note(points, layer("Polygon")))
        self.assertEqual(why(points, layer("LineString")), "line layer · this style draws points")
        self.assertEqual(why(lines, layer()), "point layer · this style draws lines")   # QGIS fails silently
        self.assertEqual(why(lines, layer("Polygon")), "")                       # outlines
        self.assertEqual(why(areas, layer("LineString")), "line layer · this style draws areas")
        self.assertEqual(why(sld_import.analyse(sld(rule(LABEL))), layer("LineString")), "")    # labels only

    def test_rasters(self):
        raster = QgsRasterLayer(_raster(), "dem")
        points, raster_sld = sld_import.analyse(sld(rule(mark()))), sld_import.analyse(sld(rule(RASTER)))
        self.assertEqual(sld_import.why_not(points, raster), "raster layer · this is a vector style")
        self.assertEqual(sld_import.why_not(raster_sld, raster), "")
        self.assertEqual(sld_import.note(raster_sld, raster), "raster · 1 band")
        self.assertEqual(sld_import.why_not(raster_sld, layer()), "vector layer · this is a raster style")
        self.assertEqual(raster_sld.summary(), "raster style · colour ramp · 2 entries · band 1")
        rgb = sld_import.analyse(sld(rule("<RasterSymbolizer><ChannelSelection>" + "".join(
            f"<{c}Channel><SourceChannelName>{b}</SourceChannelName></{c}Channel>"
            for c, b in (("Red", 3), ("Green", 2), ("Blue", 1))) + "</ChannelSelection></RasterSymbolizer>")))
        self.assertEqual(sld_import.why_not(rgb, raster), "the style uses band 3; the raster has 1")
        generic = sld_import.analyse(sld(rule(RASTER), rule(mark())))         # GeoServer's “generic”
        self.assertEqual(sld_import.why_not(generic, layer()), "")
        wms = mock.MagicMock(spec=QgsRasterLayer)
        wms.providerType.return_value = "wms"
        self.assertEqual(sld_import.why_not(raster_sld, wms), "map service · can't be styled")

    def test_warnings(self):
        body = sld(rule(mark("shape://slash"), filter_field="landuse", value="x"),
                   rule(mark(fill='<ogc:Function name="Recode"><ogc:PropertyName>cat</ogc:PropertyName>'
                                  "</ogc:Function>")),
                   rule("<TextSymbolizer><Label>Name: <ogc:PropertyName>NAME</ogc:PropertyName></Label>"
                        "</TextSymbolizer>"),
                   rule('<PointSymbolizer><Graphic><ExternalGraphic><OnlineResource xlink:type="simple" '
                        'xlink:href="plane-3f2a9c1b.svg"/><Format>image/svg+xml</Format></ExternalGraphic>'
                        "</Graphic></PointSymbolizer>"))
        found = "\n".join(sld_import.warnings(sld_import.analyse(body), layer()))
        self.assertIn("no field landuse", found)
        self.assertNotIn("NAME", found)                                           # fields match without case
        self.assertIn("drawn as circles: shape://slash", found)
        self.assertIn("Recode", found)
        self.assertIn("keeps only the field", found)
        self.assertIn("plane-3f2a9c1b.svg", found)
        two = HEAD + rule(mark()) + "</FeatureTypeStyle></UserStyle><UserStyle><Name>night</Name><FeatureTypeStyle>" \
            + rule(mark()) + TAIL
        self.assertIn("QGIS uses the first, pois", "\n".join(sld_import.warnings(sld_import.analyse(two), layer())))
        mixed = sld_import.analyse(sld(rule(mark()), rule(AREA)))
        self.assertIn("can't show the style's areas", "\n".join(sld_import.warnings(mixed, layer())))

    def test_only_what_qgis_reads(self):
        """Code review: the geometry column isn't a field, ns:field is the field, and only the
        first style counts (QGIS reads that one)."""
        geometry = ("<PointSymbolizer><Geometry><ogc:PropertyName>the_geom</ogc:PropertyName></Geometry>"
                    "<Graphic><Mark><WellKnownName>circle</WellKnownName></Mark></Graphic></PointSymbolizer>")
        info = sld_import.analyse(sld(rule(geometry, filter_field="gs:cat", value="a")))
        self.assertEqual(info.fields, ["cat"])
        self.assertEqual(sld_import.warnings(info, layer()), [])
        two = HEAD + rule(AREA) + "</FeatureTypeStyle></UserStyle><UserStyle><Name>b</Name><FeatureTypeStyle>" \
            + rule(mark()) + rule(mark()) + TAIL
        info = sld_import.analyse(two)
        self.assertEqual((info.geometries, info.rules), ({sld_import.POLYGON}, 1))
        self.assertIn("this style draws areas", sld_import.why_not(info, layer()))

    def _tmp(self):
        import tempfile
        return tempfile.mkdtemp()


def _raster(bands=1):
    import tempfile
    path = os.path.join(tempfile.mkdtemp(), "dem.tif")
    make_raster(path, nodata=(None,) * bands, fill=tuple((10, 900) for _ in range(bands)))
    return path


class RasterApplyTest(unittest.TestCase):
    def _pseudocolor(self, layer, method):
        from qgis.core import Qgis, QgsColorRampShader, QgsRasterShader, QgsSingleBandPseudoColorRenderer
        from qgis.PyQt.QtGui import QColor
        clear = QColor("#2b83ba")
        clear.setAlpha(0)
        items = [QgsColorRampShader.ColorRampItem(0, clear, "none"),
                 QgsColorRampShader.ColorRampItem(250.5, QColor("#ffffbf"), "low"),
                 QgsColorRampShader.ColorRampItem(1000, QColor("#d7191c"), "high")]
        if method == Qgis.ShaderInterpolationMethod.Discrete:
            items.append(QgsColorRampShader.ColorRampItem(float("inf"), QColor("#000000"), "> 1000"))
        ramp = QgsColorRampShader(0, 1000)
        ramp.setColorRampType(method)
        ramp.setColorRampItemList(items)
        shader = QgsRasterShader()
        shader.setRasterShaderFunction(ramp)
        renderer = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
        renderer.setOpacity(0.8)
        layer.setRenderer(renderer)

    def test_round_trips(self):
        """A raster style exported by the plugin, applied to a fresh raster, exports the same."""
        from qgis.core import (Qgis, QgsMultiBandColorRenderer, QgsPalettedRasterRenderer,
                               QgsSingleBandGrayRenderer)
        from qgis.PyQt.QtGui import QColor
        path, rgb_path = _raster(), _raster(3)
        setups = {
            "ramp": (path, lambda lyr: self._pseudocolor(lyr, Qgis.ShaderInterpolationMethod.Linear)),
            "intervals": (path, lambda lyr: self._pseudocolor(lyr, Qgis.ShaderInterpolationMethod.Discrete)),
            "values": (path, lambda lyr: self._pseudocolor(lyr, Qgis.ShaderInterpolationMethod.Exact)),
            "paletted": (path, lambda lyr: lyr.setRenderer(QgsPalettedRasterRenderer(lyr.dataProvider(), 1, [
                QgsPalettedRasterRenderer.Class(10, QColor("#e41a1c"), "ten"),
                QgsPalettedRasterRenderer.Class(900, QColor("#377eb8"), "nine hundred")]))),
            "rgb": (rgb_path, lambda lyr: lyr.setRenderer(QgsMultiBandColorRenderer(lyr.dataProvider(), 3, 2, 1))),
            "gray": (path, lambda lyr: lyr.setRenderer(QgsSingleBandGrayRenderer(lyr.dataProvider(), 1))),
        }
        for name, (source_path, setup) in setups.items():
            with self.subTest(name):
                source = QgsRasterLayer(source_path, "dem")
                setup(source)
                ok, first = StyleExporter.export(source)[:2]
                self.assertTrue(ok, first)
                target = QgsRasterLayer(source_path, "dem")
                applied = sld_import.apply(target, first, sld_import.PASTED)
                self.assertEqual(StyleExporter.export(target)[1], first)
                self.assertEqual(target.styleManager().currentStyle(), sld_import.PASTED)
                self.assertEqual(applied.warnings, [])

    def test_geoserver_color_map(self):
        """A hand-written GeoServer style: ramp with transparent first entry and layer opacity."""
        target = QgsRasterLayer(_raster(), "dem")
        body = sld(rule('<RasterSymbolizer><Opacity>0.5</Opacity><ColorMap type="intervals">'
                        '<ColorMapEntry color="#2b83ba" quantity="100" label="low" opacity="0"/>'
                        '<ColorMapEntry color="#d7191c" quantity="1000" label="high"/></ColorMap>'
                        '<ContrastEnhancement><Normalize/></ContrastEnhancement></RasterSymbolizer>'))
        info = sld_import.analyse(body)
        self.assertIn("ContrastEnhancement", "\n".join(sld_import.warnings(info, target)))
        sld_import.apply(target, body, sld_import.PASTED)
        from qgis.core import Qgis
        renderer = target.renderer()
        self.assertEqual(renderer.type(), "singlebandpseudocolor")
        self.assertEqual(renderer.opacity(), 0.5)
        ramp = renderer.shader().rasterShaderFunction()
        self.assertEqual(ramp.colorRampType(), Qgis.ShaderInterpolationMethod.Discrete)
        low, _high = ramp.colorRampItemList()
        self.assertLess(low.value, 100)                                         # GeoServer: values < 100
        self.assertGreater(low.value, 99.9999)
        self.assertEqual((low.color.alpha(), low.label), (0, "low"))
        values = body.replace('type="intervals"', 'type="values"')            # no band given: classes
        sld_import.apply(target, values, sld_import.PASTED)
        self.assertEqual(target.renderer().type(), "paletted")

    def test_foreign_color_maps(self):
        """Code review: unlabelled intervals keep the SLD's number, entries out of order are sorted,
        and what's left out is said."""
        target = QgsRasterLayer(_raster(), "dem")
        body = sld(rule('<RasterSymbolizer><ColorMap type="intervals">'
                        '<ColorMapEntry color="#d7191c" quantity="1000"/>'
                        '<ColorMapEntry color="#2b83ba" quantity="10"/></ColorMap></RasterSymbolizer>'))
        sld_import.apply(target, body, sld_import.PASTED)
        items = target.renderer().shader().rasterShaderFunction().colorRampItemList()
        self.assertEqual([i.label for i in items], ["10", "1000"])
        self.assertLess(items[0].value, items[1].value)

        def unread(symbolizers, scale=0):
            info = sld_import.analyse(sld(rule(*symbolizers, scale=scale)))
            return info, "\n".join(sld_import.warnings(info, target))

        channel = lambda c, name: f"<{c}Channel><SourceChannelName>{name}</SourceChannelName></{c}Channel>"
        info, said = unread(["<RasterSymbolizer><ChannelSelection>" + channel("Gray", "nir")
                             + "</ChannelSelection></RasterSymbolizer>"])
        self.assertIn("“nir”, which isn't a band number", said)
        info, said = unread(["<RasterSymbolizer><ChannelSelection>" + channel("Red", 1) + channel("Green", 1)
                             + "</ChannelSelection></RasterSymbolizer>"])
        self.assertIn("QGIS needs all three", said)
        info, said = unread([RASTER, RASTER], scale=50000)
        self.assertIn("1 more raster symbolizer", said)
        self.assertIn("scale ranges", said)
        info, said = unread(["<RasterSymbolizer><ChannelSelection><RedChannel><SourceChannelName>1"
                             "</SourceChannelName><ContrastEnhancement><Normalize/></ContrastEnhancement>"
                             "</RedChannel>" + channel("Green", 1) + channel("Blue", 1)
                             + "</ChannelSelection></RasterSymbolizer>"])
        self.assertIn("ContrastEnhancement", said)
        info, said = unread(['<RasterSymbolizer><ColorMap><Categorize fallbackValue="#000000"/></ColorMap>'
                             "</RasterSymbolizer>"])
        self.assertIn("SE 1.1 colour map", said)
        self.assertNotIn("empty ColorMap", said)
        info, _ = unread(["<RasterSymbolizer><ChannelSelection>" + channel("Gray", 0)
                          + "</ChannelSelection></RasterSymbolizer>"])
        self.assertEqual(sld_import.why_not(info, target), "the style uses band 0; the raster has 1")

    def test_undo(self):
        target = QgsRasterLayer(_raster(), "dem")
        before = target.renderer().type()
        applied = sld_import.apply(target, sld(rule(RASTER)), sld_import.PASTED)
        self.assertEqual(target.renderer().type(), "singlebandpseudocolor")
        self.assertTrue(sld_import.undo(target, applied))
        self.assertEqual(target.renderer().type(), before)
        self.assertEqual(target.styleManager().styles(), ["default"])

    def test_applied_graph_style(self):
        """The Graph style applied is remembered while the raster draws it as applied: switching to
        another style and back keeps it, a change in QGIS doesn't."""
        target = QgsRasterLayer(_raster(), "dem")
        sld_import.apply(target, sld(rule(RASTER)), sld_import.style_name("dem-ramp"), graph_style="dem-ramp")
        self.assertEqual(sld_import.applied_style(target), ("dem-ramp", True))
        target.styleManager().setCurrentStyle("default")                  # the note goes with the style
        self.assertFalse(sld_import.applied_style(target)[1])
        target.styleManager().setCurrentStyle("GeoPublisher: dem-ramp")
        self.assertEqual(sld_import.applied_style(target), ("dem-ramp", True))
        target.renderer().setOpacity(0.5)
        self.assertEqual(sld_import.applied_style(target), ("dem-ramp", False))
        sld_import.apply(target, sld(rule(RASTER)), sld_import.PASTED)      # a pasted SLD replaces it
        self.assertEqual(sld_import.applied_style(target), ("", False))

    def test_applied_style_workspace_and_body(self):
        target = QgsRasterLayer(_raster(), "dem")
        body = sld(rule(RASTER))
        sld_import.apply(target, body, sld_import.style_name("dem-ramp"), graph_style="dem-ramp", workspace="WS")
        self.assertEqual(sld_import.applied_style(target, "WS", body), ("dem-ramp", True))
        self.assertEqual(sld_import.applied_style(target, "OTHER"), ("", False))
        self.assertEqual(sld_import.applied_style(target, "WS", body.replace("#ffffff", "#eeeeee")),
                         ("dem-ramp", False))
        target.setCustomProperty(sld_import.APPLIED, "dem-ramp\nnot json")   # unreadable: nothing applied
        self.assertEqual(sld_import.applied_style(target), ("", False))

    def test_body_hash_ignores_formatting(self):
        body = sld(rule(mark()))
        self.assertEqual(sld_import.body_hash(body), sld_import.body_hash(body.replace("><", ">\r\n  <")))
        self.assertEqual(sld_import.body_hash(body),
                         sld_import.body_hash(body.replace('version="1.0.0" xmlns=', 'xmlns=').replace(
                             '<StyledLayerDescriptor ', '<StyledLayerDescriptor version="1.0.0" ')))
        self.assertNotEqual(sld_import.body_hash(body), sld_import.body_hash(sld(rule(mark("square")))))
        self.assertTrue(sld_import.body_hash("not <xml"))

    def test_canonical_is_the_same_in_any_attribute_order(self):
        """Qt5 writes a style's attributes in an order that changes with each QGIS session."""
        one = '<qgis version="3.44" a="1" b="2"><s id="{0a1b2c3d-0000-0000-0000-000000000000}" x="&lt;s p=&quot;1&quot; q=&quot;2&quot;/&gt;"/></qgis>'
        two = '<qgis b="2" a="1" version="4.2"><s x="&lt;s q=&quot;2&quot; p=&quot;1&quot;/&gt;" id="{ffffffff-0000-0000-0000-000000000000}"/></qgis>'
        self.assertEqual(sld_import.canonical(one), sld_import.canonical(two))
        self.assertNotEqual(sld_import.canonical(one), sld_import.canonical(one.replace('b="2"', 'b="3"')))

    def test_only_what_draws_the_layer_changes_the_fingerprint(self):
        from qgis.core import QgsEditorWidgetSetup
        target = layer()
        before = sld_import.fingerprint(target)
        target.setFieldAlias(0, "Name")
        target.setEditorWidgetSetup(1, QgsEditorWidgetSetup("Hidden", {}))
        target.setMapTipTemplate("[% name %]")
        target.setCustomProperty("something", "else")
        self.assertEqual(sld_import.fingerprint(target), before)
        target.setScaleBasedVisibility(True)
        target.setMinimumScale(100000)
        self.assertNotEqual(sld_import.fingerprint(target), before)

    def test_applied_style_survives_saving_and_reopening_the_project(self):
        """In a new QGIS session, as after a restart: Qt5 writes the XML differently each time."""
        import subprocess
        import sys
        import tempfile
        folder = tempfile.mkdtemp(prefix="graph-applied-")
        gpkg = os.path.join(folder, "pois.gpkg")
        source = layer()
        from qgis.core import QgsVectorFileWriter
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GPKG"
        QgsVectorFileWriter.writeAsVectorFormatV3(source, gpkg, QgsProject.instance().transformContext(), options)
        target = QgsVectorLayer(gpkg, "pois", "ogr")
        target.setLabeling(QgsVectorLayerSimpleLabeling(QgsPalLayerSettings()))   # a callout symbol inside
        body = sld(rule(mark(), name="hospital", filter_field="cat", value="h", scale=500000), rule(LABEL))
        sld_import.apply(target, body, sld_import.style_name("pois-icons"), graph_style="pois-icons", workspace="WS")
        project = QgsProject()
        project.addMapLayer(target)
        path = os.path.join(folder, "project.qgz")
        self.assertTrue(project.write(path))
        script = os.path.join(folder, "reopen.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write("import sys\n"
                    f"sys.path[:0] = [{os.path.dirname(__file__)!r}, {os.path.dirname(os.path.dirname(os.path.abspath(__file__)))!r}]\n"
                    "from qgis_env import app\napp()\n"
                    "from qgis.core import QgsProject\n"
                    "from geopublisher.core import sld_import\n"
                    f"project = QgsProject()\nassert project.read({path!r})\n"
                    "layer = next(iter(project.mapLayers().values()))\n"
                    f"print('APPLIED', sld_import.applied_style(layer, 'WS', {body!r}))\n")
        out = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=120)
        self.assertIn("APPLIED ('pois-icons', True)", out.stdout, out.stdout + out.stderr)


class ApplyTest(unittest.TestCase):
    def test_rules_scales_and_labels(self):
        target = layer()
        body = sld(rule(mark(), name="hospital", filter_field="cat", value="h", scale=500000),
                   rule(mark("square"), name="other") .replace("<Name>other</Name>", "<Name>other</Name><ElseFilter/>"),
                   rule(LABEL, scale=100000))
        applied = sld_import.apply(target, body, sld_import.PASTED)
        renderer = target.renderer()
        self.assertEqual(renderer.type(), "RuleRenderer")
        hospital, other = renderer.rootRule().children()
        self.assertEqual((hospital.label(), hospital.minimumScale()), ("hospital", 500000))
        self.assertTrue(other.isElse())
        self.assertTrue(target.labelsEnabled())
        self.assertEqual(applied.warnings, [])
        self.assertEqual(target.styleManager().currentStyle(), "Pasted SLD")

    def test_style_kept_and_undo(self):
        target = layer()
        manager = target.styleManager()
        default = manager.currentStyle()
        target.renderer().symbol().setColor(QgsMarkerSymbol.createSimple({"color": "#123456"}).color())
        applied = sld_import.apply(target, sld(rule(mark(fill="#ff0000"))), sld_import.style_name("pois-icons"))
        self.assertCountEqual(manager.styles(), [default, "GeoPublisher: pois-icons"])
        self.assertEqual(target.renderer().symbol().color().name(), "#ff0000")
        again = sld_import.apply(target, sld(rule(mark(fill="#00ff00"))), "GeoPublisher: pois-icons")
        self.assertEqual(len(manager.styles()), 2)                                # replaced, not piled up
        sld_import.undo(target, again)
        self.assertEqual(target.renderer().symbol().color().name(), "#ff0000")
        sld_import.undo(target, applied)
        self.assertEqual(manager.currentStyle(), default)
        self.assertEqual(manager.styles(), [default])
        self.assertEqual(target.renderer().symbol().color().name(), "#123456")

    def test_refused_leaves_the_layer(self):
        target = layer()
        with self.assertRaisesRegex(sld_import.ApplyError, "this style draws lines"):
            sld_import.apply(target, sld(rule(LINE)), sld_import.PASTED)
        self.assertEqual(len(target.styleManager().styles()), 1)
        with mock.patch.object(QgsVectorLayer, "loadSldStyle", return_value=("Loading failed because: bad", False)):
            with self.assertRaisesRegex(sld_import.ApplyError, "couldn't read the style: bad"):
                sld_import.apply(target, sld(rule(mark())), sld_import.PASTED)
        self.assertEqual(len(target.styleManager().styles()), 1)

    def test_declared_encoding(self):
        target = layer()
        body = sld(rule(mark(), filter_field="cat", value="Zürich"), rule(mark("square"))) \
            .replace('encoding="UTF-8"', 'encoding="ISO-8859-1"')
        sld_import.apply(target, body, sld_import.PASTED)
        self.assertIn("'Zürich'", target.renderer().rootRule().children()[0].filterExpression())

    def test_undo_when_the_old_style_is_gone(self):
        target = layer()
        manager = target.styleManager()
        default = manager.currentStyle()
        applied = sld_import.apply(target, sld(rule(mark())), sld_import.PASTED)
        manager.renameStyle(default, "mine")                                   # in Layer Properties
        self.assertFalse(sld_import.undo(target, applied))
        self.assertEqual(manager.currentStyle(), sld_import.PASTED)             # left as it is

    def test_labels_lost_are_reported(self):
        target = layer()
        body = sld(rule(mark()), rule("<TextSymbolizer><Label><ogc:Function name=\"Concatenate\">"
                                      "<ogc:PropertyName>name</ogc:PropertyName></ogc:Function></Label>"
                                      "</TextSymbolizer>"))
        applied = sld_import.apply(target, body, sld_import.PASTED)
        self.assertIn("didn't make any", "\n".join(applied.warnings))

    def test_round_trip(self):
        """A QGIS style, exported by the plugin and applied to a fresh layer, exports the same."""
        def categorized(source):
            categories = [QgsRendererCategory(v, QgsMarkerSymbol.createSimple({"color": c, "size": "3"}), v)
                          for v, c in (("a", "#e41a1c"), ("b", "#377eb8"))]
            source.setRenderer(QgsCategorizedSymbolRenderer("cat", categories))

        def rules(source):
            root = QgsRuleBasedRenderer.Rule(None)
            root.appendChild(QgsRuleBasedRenderer.Rule(QgsMarkerSymbol.createSimple({"color": "#ff7f00"}),
                                                       1000, 250000, "\"cat\" = 'a'", "a"))
            root.appendChild(QgsRuleBasedRenderer.Rule(QgsMarkerSymbol.createSimple({"name": "square"}),
                                                       0, 0, "", "rest", "", True))
            source.setRenderer(QgsRuleBasedRenderer(root))

        def labels(source):
            settings = QgsPalLayerSettings()
            settings.fieldName = "name"
            source.setLabeling(QgsVectorLayerSimpleLabeling(settings))
            source.setLabelsEnabled(True)

        for setup in (categorized, rules, labels):
            with self.subTest(setup.__name__):
                source = layer()
                setup(source)
                first = StyleExporter.export(source)[1]
                target = layer()
                sld_import.apply(target, first, sld_import.PASTED)
                self.assertEqual(StyleExporter.export(target)[1], first)


class StylesTabTest(unittest.TestCase):
    def setUp(self):
        from fake_graph import FakeGraph
        from geopublisher.ui import session as session_module
        from geopublisher.ui.styles_tab import StylesTab
        self.graph = FakeGraph()
        self.addCleanup(self.graph.close)
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)
        self.points, self.lines = layer(), layer("LineString")
        self.points.setName("pois")
        self.lines.setName("roads")
        QgsProject.instance().addMapLayers([self.points, self.lines])
        self.addCleanup(QgsProject.instance().removeAllMapLayers)
        self.tab = StylesTab()
        self.addCleanup(self.tab.detach)

    def _menu(self):
        self.tab.apply_new.menu().aboutToShow.emit()
        return {a.text(): a for a in self.tab.apply_new.menu().actions() if a.text()}

    def test_menu(self):
        self.tab.start_create()
        self.assertFalse(self.tab.apply_new.isEnabled())                       # nothing to apply yet
        self.tab.new_body.setPlainText(sld(rule(mark())))
        self.assertTrue(self.tab.apply_new.isEnabled())
        self.assertTrue(self.tab.summary_timer.isActive())                    # once typing pauses
        self.tab.summary_timer.timeout.emit()
        self.assertIn("points style", self.tab.new_summary.text())
        actions = self._menu()
        texts = list(actions)
        self.assertEqual(texts[0], "pois  ·  point")                             # the ones that fit first
        self.assertTrue(actions[texts[0]].isEnabled())
        roads = next(a for t, a in actions.items() if t.startswith("roads"))
        self.assertFalse(roads.isEnabled())
        self.assertIn("this style draws points", roads.text())

    def test_apply_and_undo(self):
        from geopublisher.ui import apply_style
        self.tab.start_create()
        self.tab.new_body.setPlainText(sld(rule(mark(fill="#ff0000"))))
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 0):
            self.tab.apply_to(self.points, self.tab.new_body)                   # Cancel: nothing changes
        self.assertEqual(len(self.points.styleManager().styles()), 1)
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(self.points, self.tab.new_body)
        self.assertEqual(self.points.styleManager().currentStyle(), "Pasted SLD")
        self.assertIn("Applied to pois", self.tab.create_message.text())
        self.tab.undo_apply()
        self.assertEqual(len(self.points.styleManager().styles()), 1)
        self.assertIn("Undone", self.tab.create_message.text())

    def test_only_the_last_apply_has_undo(self):
        from geopublisher.ui import apply_style
        self.graph.styles.add("pois-icons")
        self.graph.style_bodies["pois-icons"] = sld(rule(mark()))
        self.tab.start_create()
        self.tab.new_body.setPlainText(sld(rule(mark())))
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(self.points, self.tab.new_body)
            self.tab.open_style("pois-icons")
            self.tab.apply_to(self.points, self.tab.body)
        self.assertTrue(self.tab.create_message.isHidden())                    # its Undo is gone
        self.tab.undo_apply()
        self.assertEqual(self.points.styleManager().currentStyle(), sld_import.PASTED)
        self.assertIn("Undone", self.tab.save_message.text())

    def test_graph_style_is_named_after_it(self):
        from geopublisher.ui import apply_style
        self.graph.styles.add("pois-icons")
        self.graph.style_bodies["pois-icons"] = sld(rule(mark()))
        self.tab.open_style("pois-icons")
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(self.points, self.tab.body)
        self.assertEqual(self.points.styleManager().currentStyle(), "GeoPublisher: pois-icons")
        self.assertIn("Applied to pois", self.tab.save_message.text())

    def test_publish_uses_the_applied_graph_style(self):
        """A Graph style applied to a layer is the Style Publish chooses, so no new style is made,
        until the layer's style changes in QGIS; a style chosen by hand stays."""
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtGui import QColor
        from geopublisher.ui import apply_style
        from geopublisher.ui import session as session_module
        from geopublisher.ui.publish_tab import PublishTab
        self.graph.styles.add("pois-icons")
        self.graph.style_bodies["pois-icons"] = sld(rule(mark()))
        session_module.session().refresh_styles()
        publish = PublishTab(mock.MagicMock())
        self.addCleanup(publish.detach)
        self.tab.open_style("pois-icons")
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(self.points, self.tab.body)
        publish.select_layer(self.points)
        self.assertEqual(publish.style_combo.currentData(), "pois-icons")
        self.assertIn("no new style is made", publish.style_hint.text())
        self.assertEqual(publish.style_hint.textFormat(), Qt.TextFormat.RichText)   # not "&nbsp;" shown

        publish.select_layer(self.lines)                                     # nothing applied there
        self.assertEqual(publish.style_combo.currentData(), "")
        publish.select_layer(self.points)
        self._choose(publish, "")                                           # by hand: stays
        publish._recheck()
        self.assertEqual(publish.style_combo.currentData(), "")

        publish.select_layer(self.lines)
        publish.select_layer(self.points)
        self.assertEqual(publish.style_combo.currentData(), "pois-icons")
        self.points.renderer().symbol().setColor(QColor("blue"))            # changed in QGIS
        self.points.emitStyleChanged()                                      # as Symbology's Apply does
        publish._on_style_changed()
        self.assertEqual(publish.style_combo.currentData(), "")
        self.assertIn("its style has changed since", publish.style_hint.text())

    def _publish_tab(self, *styles):
        """A Publish tab, and pois with the Graph style pois-icons applied from the Styles tab."""
        from geopublisher.ui import apply_style
        from geopublisher.ui import session as session_module
        from geopublisher.ui.publish_tab import PublishTab
        for style in ("pois-icons",) + styles:
            self.graph.styles.add(style)
            self.graph.style_bodies[style] = sld(rule(mark()))
        session_module.session().refresh_styles()
        publish = PublishTab(mock.MagicMock())
        self.addCleanup(publish.detach)
        self.tab.open_style("pois-icons")
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(self.points, self.tab.body)
        publish.select_layer(self.points)
        self.assertEqual(publish.style_combo.currentData(), "pois-icons")
        return publish

    @staticmethod
    def _choose(publish, style):
        """Choose a Style as a user does (activated is only sent for a choice by hand)."""
        index = publish.style_combo.findData(style)
        publish.style_combo.setCurrentIndex(index)
        publish.style_combo.activated.emit(index)

    def test_a_style_chosen_by_hand_stays_when_the_layer_changes(self):
        from qgis.PyQt.QtGui import QColor
        publish = self._publish_tab("pois-v2")
        self._choose(publish, "pois-v2")
        self.points.renderer().symbol().setColor(QColor("blue"))
        self.points.emitStyleChanged()
        publish._on_style_changed()
        self.assertEqual(publish.style_combo.currentData(), "pois-v2")
        self.points.renderer().symbol().setColor(QColor("#ff0000"))         # drawn as applied again
        self.points.emitStyleChanged()
        publish._on_style_changed()
        self.assertEqual(publish.style_combo.currentData(), "pois-v2")

    def test_another_style_in_the_layers_style_list_is_noticed(self):
        publish = self._publish_tab()
        self.points.styleManager().setCurrentStyle("default")              # no styleChanged needed
        self.assertTrue(publish._style_timer.isActive())
        publish._on_style_changed()
        self.assertEqual(publish.style_combo.currentData(), "")
        self.points.styleManager().setCurrentStyle("GeoPublisher: pois-icons")
        publish._on_style_changed()
        self.assertEqual(publish.style_combo.currentData(), "pois-icons")

    def test_a_graph_style_saved_since_isnt_chosen(self):
        """Saved on Graph after it was applied (from the Styles tab, Graph's own editor, or by
        someone else): the layer doesn't draw it any more, so its QGIS style is published."""
        publish = self._publish_tab()
        self.graph.style_bodies["pois-icons"] = sld(rule(mark("square")))
        publish.hide()
        publish.show()                                                      # back from the Styles tab
        self.assertEqual(publish.style_combo.currentData(), "")
        self.assertIn("it has changed on the server since", publish.style_hint.text())
        self.graph.style_bodies["pois-icons"] = "\n  " + sld(rule(mark())).replace("><", ">\n  <") + "\n"
        publish.hide()
        publish.show()                                                      # only reformatted: the same style
        self.assertEqual(publish.style_combo.currentData(), "pois-icons")
        publish.hide()

    def test_a_style_applied_from_another_workspace_isnt_chosen(self):
        from geopublisher.ui import session as session_module
        publish = self._publish_tab()
        session_module.session().client.workspace = "OTHER"                 # same style name there
        publish._forget_graph_bodies()
        publish._recheck()
        self.assertEqual(publish.style_combo.currentData(), "")
        self.assertEqual(publish.style_hint.text(), "")

    def test_the_fingerprint_isnt_made_on_each_selection_change(self):
        publish = self._publish_tab()
        with mock.patch.object(sld_import, "fingerprint", wraps=sld_import.fingerprint) as made:
            for _ in range(3):
                publish._recheck()                                          # as a selection change does
            self.assertEqual(made.call_count, 0)
            self.points.emitStyleChanged()
            publish._on_style_changed()
            self.assertEqual(made.call_count, 1)
        self.assertEqual(publish.style_combo.currentData(), "pois-icons")

    def test_applying_again_keeps_the_earlier_copy_for_undo(self):
        """The Graph style applied again replaces its earlier copy in the layer's style list (maybe
        changed in QGIS since); Undo, or an apply QGIS fails, puts that copy back."""
        from qgis.PyQt.QtGui import QColor
        from geopublisher.ui import apply_style
        self.graph.styles.add("pois-icons")
        self.graph.style_bodies["pois-icons"] = sld(rule(mark()))
        self.tab.open_style("pois-icons")
        manager = self.points.styleManager()
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(self.points, self.tab.body)
            self.points.renderer().symbol().setColor(QColor("blue"))        # tweaked in QGIS
            manager.setCurrentStyle("default")
            with mock.patch.object(QgsVectorLayer, "loadSldStyle", return_value=("failed because: bad", False)):
                self.assertFalse(self.tab.apply_to(self.points, self.tab.body))
            self.assertIn("GeoPublisher: pois-icons", manager.styles())
            self.tab.apply_to(self.points, self.tab.body)
            self.assertEqual(self.points.renderer().symbol().color().name(), "#ff0000")
            self.tab.undo_apply()
        self.assertEqual(manager.currentStyle(), "default")
        manager.setCurrentStyle("GeoPublisher: pois-icons")
        self.assertEqual(self.points.renderer().symbol().color().name(), "#0000ff")

    def test_unsaved_edits_and_undo_forget_the_graph_style(self):
        from geopublisher.ui import apply_style
        self.graph.styles.add("pois-icons")
        self.graph.style_bodies["pois-icons"] = sld(rule(mark()))
        self.tab.open_style("pois-icons")
        with mock.patch.object(apply_style.ApplyStyleDialog, "exec", lambda _d: 1):
            self.tab.apply_to(self.points, self.tab.body)
            self.assertEqual(sld_import.applied_style(self.points), ("pois-icons", True))
            self.tab.undo_apply()
            self.assertEqual(sld_import.applied_style(self.points), ("", False))
            self.tab.body.setPlainText(sld(rule(mark("square"))))           # not saved to Graph
            self.tab.apply_to(self.points, self.tab.body)
        self.assertEqual(sld_import.applied_style(self.points), ("", False))


if __name__ == "__main__":
    unittest.main()
