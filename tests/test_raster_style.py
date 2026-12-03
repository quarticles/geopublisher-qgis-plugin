"""A QGIS raster style exported for GeoServer reads values the way QGIS does."""

import math
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET

from qgis_env import app

app()

from osgeo import gdal  # noqa: E402
from qgis.core import Qgis, QgsColorRampShader, QgsPalettedRasterRenderer, QgsRasterLayer, QgsRasterShader  # noqa: E402
from qgis.core import QgsSingleBandPseudoColorRenderer  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402

from geopublisher.core.style_export import StyleExporter, quantity  # noqa: E402
from test_publish import make_raster  # noqa: E402


def styled_raster(method, stops):
    path = make_raster(os.path.join(tempfile.mkdtemp(), "gust.tif"), dtype=gdal.GDT_Float32)
    layer = QgsRasterLayer(path, "Wind gust")
    shader = QgsColorRampShader(0, 100)
    shader.setColorRampType(method)
    shader.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, QColor("red"), label) for v, label in stops])
    raster_shader = QgsRasterShader()
    raster_shader.setRasterShaderFunction(shader)
    layer.setRenderer(QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, raster_shader))
    return layer


def quantities(sld):
    return [float(q) for q in re.findall(r'quantity="([^"]+)"', sld)]


class RasterStyleTest(unittest.TestCase):
    def test_discrete_classes_are_intervals_with_qgis_bounds(self):
        """QGIS's Discrete class takes values <= its bound; GeoServer's intervals take values < the
        next quantity. The next double up makes a value on a bound fall in the same class."""
        layer = styled_raster(Qgis.ShaderInterpolationMethod.Discrete,
                              [(20, "Low"), (40, "Moderate"), (float("inf"), "High")])
        ok, sld, _ = StyleExporter.export(layer)
        self.assertTrue(ok)
        self.assertIn('<ColorMap type="intervals">', sld)
        bounds = quantities(sld)
        self.assertEqual(bounds[:2], [math.nextafter(20, math.inf), math.nextafter(40, math.inf)])
        self.assertIn('quantity="1.7976931348623157e+308"', sld)      # QGIS's open last class, not "inf"
        geoserver = lambda v: next(i for i, q in enumerate(bounds) if v < q)
        self.assertEqual([geoserver(v) for v in (19.5, 20, 20.5, 40, 41)], [0, 0, 1, 1, 2])
        self.assertIn('label="Low"', sld)

    def test_exact_and_linear_ramps(self):
        self.assertIn('<ColorMap type="values">', StyleExporter.export(styled_raster(
            Qgis.ShaderInterpolationMethod.Exact, [(20, "20 years"), (100, "100 years")]))[1])
        sld = StyleExporter.export(styled_raster(
            Qgis.ShaderInterpolationMethod.Linear, [(0.1234567, "a"), (1234567, "b")]))[1]
        self.assertIn('<ColorMap type="ramp">', sld)
        self.assertEqual(quantities(sld), [0.1234567, 1234567])     # was 0.123457 and 1.23457e+06

    def test_labels_and_names_are_escaped(self):
        """QGIS's default Discrete labels start with <= and >; a layer name can hold & or <."""
        layer = styled_raster(Qgis.ShaderInterpolationMethod.Discrete,
                              [(10, "<= 10 days"), (250, 'Days "dry" & hot'), (float("inf"), "> 250 days")])
        layer.setName("Drought <CDD> & heat")
        ok, sld, _ = StyleExporter.export(layer)
        self.assertTrue(ok, sld)
        root = ET.fromstring(sld.encode("utf-8"))                   # well-formed
        labels = [e.get("label") for e in root.iter() if e.tag.endswith("ColorMapEntry")]
        self.assertEqual(labels, ["<= 10 days", 'Days "dry" & hot', "> 250 days"])   # kept as written
        self.assertEqual(root.find(".//{http://www.opengis.net/sld}Name").text, "Drought <CDD> & heat")
        palette = QgsPalettedRasterRenderer(layer.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(1, QColor("red"), "< 1 & rare")])
        layer.setRenderer(palette)
        ok, sld, _ = StyleExporter.export(layer)
        self.assertTrue(ok, sld)
        self.assertEqual([e.get("label") for e in ET.fromstring(sld.encode("utf-8")).iter()
                          if e.tag.endswith("ColorMapEntry")], ["< 1 & rare"])

    def test_class_opacity_follows_qgis(self):
        """A class set transparent in QGIS's Symbology tab (its colour's alpha) stays transparent."""
        layer = styled_raster(Qgis.ShaderInterpolationMethod.Linear, [(0, "0"), (50, "50"), (100, "100")])
        fn = layer.renderer().shader().rasterShaderFunction()
        items = fn.colorRampItemList()
        items[0].color = QColor(43, 131, 186, 0)
        items[1].color = QColor(255, 0, 0, 128)
        fn.setColorRampItemList(items)
        sld = StyleExporter.export(layer)[1]
        self.assertEqual(re.findall(r'opacity="([^"]+)"', sld), ["0", "0.502", "1"])
        palette = QgsPalettedRasterRenderer(layer.dataProvider(), 1, [
            QgsPalettedRasterRenderer.Class(0, QColor(0, 0, 0, 0), "No data"),
            QgsPalettedRasterRenderer.Class(1, QColor("red"), "Flood")])
        layer.setRenderer(palette)
        self.assertEqual(re.findall(r'opacity="([^"]+)"', StyleExporter.export(layer)[1]), ["0", "1"])

    def test_quantity(self):
        self.assertEqual([quantity(v) for v in (20, 20.5, -9999.0, 1e20, float("-inf"))],
                         ["20", "20.5", "-9999", "1e+20", "-1.7976931348623157e+308"])


if __name__ == "__main__":
    unittest.main()
