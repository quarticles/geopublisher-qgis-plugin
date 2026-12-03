"""Report an issue: the email carries the details needed, and never a secret."""

import os
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from qgis_env import app, close_widget

app()

from qgis.core import QgsProject, QgsRasterLayer  # noqa: E402
from qgis.PyQt.QtCore import QUrl  # noqa: E402

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import publisher  # noqa: E402
from geopublisher.ui import report  # noqa: E402
from geopublisher.ui import session as session_module  # noqa: E402
from geopublisher.ui.publish_tab import PublishTab  # noqa: E402
from test_publish import make_raster, make_vector_layer  # noqa: E402


class RedactTest(unittest.TestCase):
    def test_secrets_are_masked(self):
        text = ("open /vsiaz/geopublisher/a.tif failed: AZURE_STORAGE_ACCESS_KEY=abc123== "
                "https://acct.blob.core.windows.net/c/a.tif?sv=2024&sig=SECRETSIG "
                "Authorization: Bearer eyJhbGciOi.eyJleHAi.c2ln password=hunter2 "
                "DefaultEndpointsProtocol=https;AccountName=geo;AccountKey=XYZ==;")
        out = report.redact(text)
        for secret in ("abc123", "SECRETSIG", "eyJhbGciOi", "hunter2", "XYZ=="):
            self.assertNotIn(secret, out)
        self.assertIn("/vsiaz/geopublisher/a.tif", out)
        self.assertIn("https://acct.blob.core.windows.net/c/a.tif?***", out)

    def test_mailto(self):
        subject, body = report.build(None, error="boom", step="Upload data", layer="dem (raster · GeoTIFF on S3)")
        url = urlparse(report.mailto_url(subject, body))
        self.assertEqual(url.path, "contact@quarticle.ch")
        self.assertNotIn("bcc", parse_qs(url.query))                 # reports go to the contact only
        q = parse_qs(url.query)
        self.assertEqual(q["subject"][0], "GeoPublisher: could not publish dem")
        self.assertIn("Error: boom", q["body"][0])
        self.assertIn("Step: Upload data", q["body"][0])
        self.assertIn("QGIS ", q["body"][0])


class LongReportTest(unittest.TestCase):
    """Mail apps cut a long mailto: link, so a long publish log goes to the clipboard in full."""

    def test_a_short_report_is_sent_whole(self):
        subject, body = report.build(None, error="boom", log="12:00:01 Upload data\n12:00:02 Done")
        self.assertEqual(report.fit(subject, body), (body, False))

    def test_a_long_log_is_clipped_to_its_last_lines(self):
        log = "\n".join(f"12:{i // 60:02d}:{i % 60:02d} GET /layers/dem → 200 Importing" for i in range(600))
        subject, body = report.build(None, error="boom", step="Layer ready", layer="dem (raster)", log=log)
        short, clipped = report.fit(subject, body)
        self.assertTrue(clipped)
        self.assertLessEqual(len(report.mailto_url(subject, short)), report.MAX_MAILTO)
        self.assertIn("Error: boom", short)                         # the details stay
        self.assertIn(report.CLIPPED_NOTE, short)
        self.assertIn(log.splitlines()[-1], short)                  # the end of the log, where it failed
        self.assertNotIn(log.splitlines()[0], short)

        with mock.patch.object(report.QDesktopServices, "openUrl", return_value=True) as open_url:
            self.assertTrue(report.send(None, subject, body))
        url = open_url.call_args[0][0].toString(QUrl.ComponentFormattingOption.FullyEncoded)
        self.assertLessEqual(len(url), report.MAX_MAILTO + 50)     # QUrl may encode a few more
        from qgis.PyQt.QtGui import QGuiApplication
        copied = QGuiApplication.clipboard().text()
        self.assertIn(log.splitlines()[0], copied)                  # the whole report, ready to paste
        self.assertIn(log.splitlines()[-1], copied)

    def test_a_very_long_error_still_fits(self):
        subject, body = report.build(None, error="x" * 5000, log="one line")
        short, clipped = report.fit(subject, body)
        self.assertTrue(clipped)
        self.assertLessEqual(len(report.mailto_url(subject, short)), report.MAX_MAILTO)
        self.assertIn(report.CLIPPED_NOTE, short)


class DialogReportTest(unittest.TestCase):
    def setUp(self):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        self.graph = FakeGraph()
        session_module.SESSION = None
        session_module.session().sign_in(self.graph.url, "analyst1", "secret", remember=False)

    def tearDown(self):
        QgsProject.instance().removeAllMapLayers()
        self.graph.close()

    def test_failed_publish_offers_report(self):
        self.graph.import_steps = ["Importing", "Failed"]
        layer = make_vector_layer(False)
        QgsProject.instance().addMapLayer(layer)
        dialog = PublishTab(mock.MagicMock())
        self.addCleanup(close_widget, dialog)
        dialog.select_layer(layer)
        dialog.show()
        with mock.patch.object(PublishTab, "_confirm", return_value=True), \
                mock.patch("geopublisher.ui.publish_tab.QgsApplication.taskManager"):
            dialog._publish()            # task not started in the background; run it here instead
        task = dialog.task
        task.run()                      # run synchronously, then deliver the result like QGIS does
        dialog._on_finished(False)
        self.assertFalse(dialog.report_button.isHidden())
        self.assertFalse(dialog.copy_button.isHidden())

        with mock.patch.object(report.QDesktopServices, "openUrl", return_value=True) as open_url:
            dialog._report_failure()
        url = open_url.call_args[0][0].toString()
        q = parse_qs(urlparse(url).query)
        body = q["body"][0]
        self.assertIn("ogr2ogr exited with code 1", body)
        self.assertIn("Step: Publishing", body)
        self.assertIn("vector · memory · 1 features · EPSG:4326", body)
        self.assertIn("user analyst1 · workspace GRAPHVECTOR", body)
        self.assertNotIn("secret", body)

    def test_no_email_app_copies_report(self):
        with mock.patch.object(report.QDesktopServices, "openUrl", return_value=False), \
                mock.patch.object(report.QMessageBox, "information") as info:
            report.send(None, *report.build(session_module.session()))
        from qgis.PyQt.QtGui import QGuiApplication
        copied = QGuiApplication.clipboard().text()
        self.assertTrue(copied.startswith("To: contact@quarticle.ch\nSubject: "), copied[:80])
        self.assertNotIn("Bcc", copied)
        self.assertNotIn("Bcc", info.call_args[0][2])
        self.assertIn("GeoPublisher: issue report", copied)
        self.assertIn("copied to the clipboard", info.call_args[0][2])

    def test_raster_summary_has_no_path(self):
        path = make_raster(os.path.join(tempfile.mkdtemp(), "secret-location-dem.tif"))
        layer = QgsRasterLayer(path, "dem")
        job = publisher.PublishJob.from_layer(layer, "dem", "DEM", [])
        summary = PublishTab._describe(layer, job)
        self.assertNotIn("secret-location", summary)
        self.assertIn("GeoTIFF on disk", summary)


if __name__ == "__main__":
    unittest.main()
