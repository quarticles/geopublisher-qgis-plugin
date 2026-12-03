"""Small HTTP layer on top of QGIS networking (proxy, SSL and timeout settings apply).

Everything above this module talks to a `transport(method, url, headers, body, timeout_s)`
callable that returns a Response, so tests can swap it out.
"""

import json
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field

from qgis.core import QgsBlockingNetworkRequest, QgsNetworkAccessManager
from qgis.PyQt.QtCore import QByteArray, QEventLoop, Qt, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: dict = field(default_factory=dict)
    network_error: str = ""

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8") or "null")
        except (ValueError, UnicodeDecodeError):
            return None

    def message(self):
        """Graph answers errors as {"message": "..."}; fall back to the raw text."""
        data = self.json()
        if isinstance(data, dict) and data.get("message"):
            return str(data["message"])
        text = self.body.decode("utf-8", "replace").strip()
        return text[:300] or self.network_error or f"HTTP {self.status}"


_context = threading.local()


@contextmanager
def task_context(feedback=None, log=None):
    """For the requests this thread makes inside the block: cancel them with `feedback` (a
    QgsFeedback; Stop in the Publish tab) and record them in `log` (a PublishLog). Requests made
    elsewhere (the windows) are unaffected."""
    previous = getattr(_context, "value", (None, None))
    _context.value = (feedback, log)
    try:
        yield
    finally:
        _context.value = previous


@contextmanager
def watch_upload(on_sent):
    """Call `on_sent(url)` once a request this thread makes inside the block has sent its whole
    body: from then on the server may act on it even if its answer never arrives (Stop)."""
    previous = getattr(_context, "on_sent", None)
    _context.on_sent = on_sent
    try:
        yield
    finally:
        _context.on_sent = previous


def current_on_sent():
    return getattr(_context, "on_sent", None)


def current_feedback():
    return getattr(_context, "value", (None, None))[0]


def current_log():
    return getattr(_context, "value", (None, None))[1]


def qgis_transport(method, url, headers, body=None, timeout_s=60, authcfg=""):
    request = QNetworkRequest(QUrl(url))
    for key, value in headers.items():
        request.setRawHeader(key.encode("utf-8"), value.encode("utf-8"))
    if hasattr(request, "setTransferTimeout"):
        request.setTransferTimeout(int(timeout_s * 1000))

    if method == "PATCH":
        return _custom_request(request, method, body)

    # QgsBlockingNetworkRequest keeps every answer in QGIS's network cache (on disk, shared by all
    # of QGIS) and answers a failed request with the cached answer to the same URL: an earlier
    # 200 and its body, instead of the error. Graph's API is only read live.
    cache = QgsNetworkAccessManager.instance().cache()
    if cache is not None:
        cache.remove(QUrl(url))
    blocking = QgsBlockingNetworkRequest()
    if authcfg:
        blocking.setAuthCfg(authcfg)
    on_sent = current_on_sent()
    if on_sent is not None and method in ("POST", "PUT"):
        # Direct: the signal comes from QGIS's network thread, and this thread may have no event loop.
        blocking.uploadProgress.connect(lambda done, total: on_sent(url) if 0 < total <= done else None,
                                        Qt.ConnectionType.DirectConnection)
    feedback = current_feedback()            # Stop cancels the request at once, not at its timeout
    if method == "GET":
        error = blocking.get(request, True, feedback)
    elif method == "POST":
        error = blocking.post(request, QByteArray(body or b""), True, feedback)
    elif method == "PUT":
        error = blocking.put(request, QByteArray(body or b""), feedback)
    elif method == "DELETE":
        error = blocking.deleteResource(request, feedback)
    else:
        raise ValueError(f"unsupported method {method}")

    reply = blocking.reply()
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    content = bytes(reply.content())
    network_error = ""
    if error != QgsBlockingNetworkRequest.ErrorCode.NoError and not status:
        network_error = blocking.errorMessage() or "Network error"
    return Response(status=int(status or 0), body=content, network_error=network_error)


def _custom_request(request, method, body):
    """A verb QgsBlockingNetworkRequest lacks (PATCH), sent through QGIS's network manager and
    waited for in a local event loop, so proxy and SSL settings still apply. Clicks and typing
    wait until the answer is in, as for the other requests, which keep QGIS waiting: otherwise
    the window that sent it changes under it (another layer selected, the dock closed)."""
    reply = QgsNetworkAccessManager.instance().sendCustomRequest(
        request, QByteArray(method.encode("ascii")), QByteArray(body or b""))
    if not reply.isFinished():
        loop = QEventLoop()
        reply.finished.connect(loop.quit)
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    content = bytes(reply.readAll())
    network_error = "" if status else (reply.errorString() or "Network error")
    reply.deleteLater()
    return Response(status=int(status or 0), body=content, network_error=network_error)


def encode_multipart(fields, files):
    """Build a multipart/form-data body.

    fields: list of (name, value) pairs; repeat a name to send a repeated field.
    files:  list of (name, filename, bytes, content_type).
    """
    boundary = "----geopublisher" + uuid.uuid4().hex
    parts = []
    for name, value in fields:
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
            + str(value).encode("utf-8") + b"\r\n"
        )
    for name, filename, data, content_type in files:
        parts.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
            + data + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"
