"""The test QGIS keeps its network cache in the run's throw-away profile, not the developer's."""

import os
import tempfile
import threading
import unittest

import qgis_env
from qgis_env import app

app()

from fake_graph import RangeFileServer  # noqa: E402
from geopublisher.core.http import qgis_transport  # noqa: E402


def cached_files(folder, url):
    """The files under `folder` that hold a cache entry for `url`."""
    found = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            with open(os.path.join(root, name), "rb") as f:
                if url.encode() in f.read():
                    found.append(os.path.join(root, name))
    return found


class NetworkCacheTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        with open(os.path.join(folder, "file.txt"), "wb") as f:
            f.write(b"cached")
        self.server = RangeFileServer(folder)
        self.addCleanup(self.server.close)

    def test_cache_directory_is_in_the_throw_away_profile(self):
        self.assertTrue(qgis_env.NETWORK_CACHE.startswith(tempfile.gettempdir()))
        self.assertTrue(qgis_env.NETWORK_CACHE.startswith(qgis_env.PROFILE))

    def test_main_thread_requests_are_cached_in_the_test_cache(self):
        url = self.server.url + "/file.txt?main"
        self.assertEqual(qgis_transport("GET", url, {}).status, 200)
        self.assertTrue(cached_files(qgis_env.NETWORK_CACHE, url))

    def test_worker_thread_requests_are_cached_in_the_test_cache(self):
        url = self.server.url + "/file.txt?worker"
        statuses = []
        worker = threading.Thread(target=lambda: statuses.append(qgis_transport("GET", url, {}).status))
        worker.start()
        worker.join()
        self.assertEqual(statuses, [200])
        self.assertTrue(cached_files(qgis_env.NETWORK_CACHE, url))


if __name__ == "__main__":
    unittest.main()
