"""A publish's log: every step, every request to Graph and Graph's answers, timestamped.

Shown on the Publish tab (with Copy), written to QGIS's Log Messages panel (tab "GeoPublisher"),
and added to issue reports. Lines are redacted when they're written: no token, password, signed
URL or cloud key ever reaches the log.
"""

import threading
import time
from datetime import datetime

from qgis.core import Qgis, QgsMessageLog

from .redact import redact

LOG_TAB = "GeoPublisher"
_LEVELS = {"info": Qgis.MessageLevel.Info, "warning": Qgis.MessageLevel.Warning,
           "error": Qgis.MessageLevel.Critical}


def ignored(what, error):
    """An error the plugin carries on after (tidying up, an optional detail), written to the
    GeoPublisher log tab instead of being dropped silently."""
    QgsMessageLog.logMessage(redact(f"{what}: {type(error).__name__}: {error}"), LOG_TAB,
                             Qgis.MessageLevel.Info, notifyUser=False)


class PublishLog:
    """Lines are added from the publish task's thread and read from the main thread."""

    def __init__(self, title=""):
        self._lines = []
        self._lock = threading.Lock()
        self.started = time.monotonic()
        if title:
            self.add(title)

    def add(self, text, level="info"):
        line = f"{datetime.now().strftime('%H:%M:%S.%f')[:-3]}  {redact(str(text))}"
        with self._lock:
            self._lines.append(line)
        QgsMessageLog.logMessage(line, LOG_TAB, _LEVELS.get(level, Qgis.MessageLevel.Info), notifyUser=False)

    def lines(self):
        with self._lock:
            return list(self._lines)

    def text(self):
        return "\n".join(self.lines())

    def elapsed(self):
        return time.monotonic() - self.started


def duration(seconds):
    """"0.4 s", "12 s", "2 min 05 s", "1 h 02 min"."""
    if seconds < 10:
        return f"{seconds:.1f} s"
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {seconds:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"
