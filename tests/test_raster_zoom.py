"""A raster upload tells Graph how deep to cache its tiles: down to the raster's resolution."""

import os
import tempfile
import unittest

from qgis_env import app

app()

from qgis.core import QgsRasterLayer  # noqa: E402

from fake_graph import FakeGraph  # noqa: E402
from geopublisher.core import publisher  # noqa: E402
from geopublisher.core.client import GraphClient  # noqa: E402
from geopublisher.core.publisher import PublishJob, PublishTask, zoom_for  # noqa: E402
from test_publish import make_raster  # noqa: E402


def raster(epsg, pixel, origin=(0.0, 0.0), size=100):
    path = make_raster(os.path.join(tempfile.mkdtemp(), "r.tif"), epsg=epsg, size=size,
                       transform=[origin[0], pixel, 0, origin[1], 0, -pixel])
    return QgsRasterLayer(path, "r")


class ZoomTest(unittest.TestCase):
    def test_tile_cache_depth_follows_the_resolution(self):
        self.assertEqual(zoom_for(raster(3857, 29644.8, (-20037508.34, 6.2e6))), 3)   # GLB_HS_RP5's pixels
        self.assertEqual(zoom_for(raster(4326, 0.001, (24.0, 46.0))), 11)          # ~80 m at 46° N
        self.assertEqual(zoom_for(raster(3844, 5.0, (134006.0, 531065.0))), 12)    # timis.tif: capped

    def test_zoom_stop_is_sent_with_uploads(self):
        publisher.POLL_INTERVAL_S = publisher.READY_INTERVAL_S = 0
        graph = FakeGraph()
        self.addCleanup(graph.close)
        client = GraphClient(graph.url, "analyst1", "secret")
        client.sign_in()
        layer = raster(3857, 29644.8, (-20037508.34, 6.2e6))
        job = PublishJob.from_layer(layer, "heat", "Heat", [])
        self.assertEqual(job.zoom_stop, 3)
        task = PublishTask(client, job)
        self.assertTrue(task.run(), task.error)
        fields = dict(graph.last_upload["fields"])
        self.assertEqual((fields["zoom_start"], fields["zoom_stop"]), ("0", "3"))
        self.assertEqual(PublishJob.from_layer(layer, "heat2", "Heat", [], azure_key="rasters/x.tif").zoom_stop, 0)


if __name__ == "__main__":
    unittest.main()
