"""Run all tests inside a QGIS Python:

    /Applications/QGIS.app/Contents/MacOS/python tests/run.py
    /Applications/QGIS-final-4_2_2.app/Contents/MacOS/python tests/run.py
"""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import qgis_env  # noqa: E402

qgis_env.app()

from qgis.core import Qgis  # noqa: E402
from qgis.PyQt.QtCore import QT_VERSION_STR  # noqa: E402

print(f"QGIS {Qgis.version()} · Qt {QT_VERSION_STR}")
suite = unittest.defaultTestLoader.discover(HERE, pattern="test_*.py")
result = unittest.TextTestRunner(verbosity=1).run(suite)
# Exit with the result now: Python's teardown of a QGIS 4 (Qt6) app can segfault after the
# tests are done (the Docker image, exit 139), which would fail CI for nothing. That skips atexit,
# so remove the throw-away profile here.
qgis_env.remove_profile()
sys.stdout.flush()
sys.stderr.flush()
os._exit(0 if result.wasSuccessful() else 1)
