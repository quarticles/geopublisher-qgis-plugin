"""Hidden form rows take no space: the gap between the rows shown is the form's row spacing,
whichever rows are hidden (QGIS 3's Qt 5 kept the spacing of hidden rows)."""

import os
import tempfile
import unittest
from unittest import mock

from qgis_env import app, close_widget

app()

from qgis.core import QgsProject, QgsRasterLayer  # noqa: E402
from qgis.PyQt.QtCore import QRect  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from geopublisher.core import popup  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402
from geopublisher.ui.popup_template import PopupTemplateDialog  # noqa: E402
from geopublisher.ui.publish_tab import PublishTab  # noqa: E402
from test_publish import make_raster, make_vector_layer  # noqa: E402


SPACING = 10


def row_widgets(form):
    """The field of each row in the form, top to bottom (hidden ones too)."""
    items = (form.itemAt(row, form.ItemRole.FieldRole) for row in range(form.rowCount()))
    return [item.widget() for item in items if item is not None]


def row_gaps(form):
    """The vertical gap between each row shown and the next one, top to bottom."""
    QApplication.processEvents()
    rects = []
    for row in range(form.rowCount()):
        rect = QRect()
        for role in (form.ItemRole.LabelRole, form.ItemRole.FieldRole, form.ItemRole.SpanningRole):
            item = form.itemAt(row, role)
            widget = item.widget() if item is not None else None
            if widget is not None and not widget.isHidden():
                rect = rect.united(widget.geometry())
        if not rect.isNull():
            rects.append(rect)
    rects.sort(key=lambda r: r.top())
    return [below.top() - above.bottom() - 1 for above, below in zip(rects, rects[1:])]


class FormRowsTest(unittest.TestCase):

    def assertNoGaps(self, form):
        """The rows shown are one row spacing apart. The test style's spacing is 0, which would hide
        the gaps: the form gets a spacing of its own."""
        form.setVerticalSpacing(SPACING)
        gaps = row_gaps(form)
        self.assertGreater(len(gaps), 1)
        self.assertEqual(gaps, [SPACING] * len(gaps))


class PublishFormRowsTest(FormRowsTest):

    def setUp(self):
        session_module.SESSION = None
        folder = tempfile.mkdtemp()
        self.raster = QgsRasterLayer(make_raster(os.path.join(folder, "dem.tif")), "dem")
        QgsProject.instance().addMapLayers([make_vector_layer(), self.raster])
        self.addCleanup(QgsProject.instance().removeAllMapLayers)
        self.tab = PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, self.tab)
        self.tab.resize(900, 900)
        self.tab.show()

    def test_vector(self):
        self.tab._choose_kind("vector")
        self.assertTrue(self.tab.srs.isHidden() and self.tab.popup.isHidden())
        self.assertNoGaps(self.tab._core)
        self.assertNoGaps(self.tab._options)

    def test_raster(self):
        self.tab._choose_kind("raster")
        self.assertTrue(self.tab.epsg_row.isHidden() and self.tab.target_table.isHidden())
        self.assertNoGaps(self.tab._core)
        self.assertNoGaps(self.tab._options)

    def test_rows_come_back_in_place(self):
        """A row shown again is where it was, with its label."""
        def rows(form):
            return [(form.labelForField(widget), widget) for widget in row_widgets(form)]
        self.tab._choose_kind("vector")
        vector = rows(self.tab._core), rows(self.tab._options)
        self.tab._choose_kind("raster")
        self.assertIs(self.tab._core.labelForField(self.tab.srs), self.tab.srs_label)
        self.assertIs(self.tab._options.labelForField(self.tab.popup), self.tab.popup_label)
        self.tab._choose_kind("vector")
        self.assertEqual((rows(self.tab._core), rows(self.tab._options)), vector)
        self.assertIs(self.tab._core.labelForField(self.tab.epsg_row), self.tab.epsg_label)


class PopupFormRowsTest(FormRowsTest):

    def test_unit_and_decimals_hidden(self):
        dialog = PopupTemplateDialog(popup.PopupSettings(popup.GENERATE, type_name="Hazard"),
                                     popup.Classes(popup.VALUE), "Gust",
                                     {"nodata": None, "type": "Float32", "bands": 1, "min": None, "max": None}, [])
        self.addCleanup(close_widget, dialog)
        dialog.show()
        for kind in (popup.VALUE, popup.CLASSIFIED, popup.CATEGORICAL, popup.VALUE):
            dialog.kind.setCurrentIndex(dialog.kind.findData(kind))
            self.assertEqual(dialog.unit.isHidden(), kind != popup.VALUE)
            self.assertNoGaps(dialog._form)


if __name__ == "__main__":
    unittest.main()
