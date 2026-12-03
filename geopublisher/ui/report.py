"""Report an issue by email, with the technical details filled in.

Never included: passwords, tokens, cloud credentials or full data source paths (an S3
key or Azure URL can carry a SAS token). Layers are described by type and location only,
and anything that looks like a secret in an error message is masked.
"""

import platform
from urllib.parse import quote

from qgis.core import Qgis
from qgis.PyQt.QtCore import QT_VERSION_STR, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QGuiApplication
from qgis.PyQt.QtWidgets import QMessageBox

from ..core.client import recent_problems
from ..core.redact import redact
from . import brand

LOG_HEADING = "\n— publish log —\n"
# Mail apps cut a longer mailto: link (Outlook and Windows at about 2,000 characters), so a long
# report goes to the clipboard in full and the email gets what fits.
MAX_MAILTO = 1800
CLIPPED_NOTE = ("[The full report, with the whole publish log, was copied to the clipboard: "
                "paste it here.]")


def environment(session):
    lines = [f"Plugin {brand.version()} · QGIS {Qgis.version()} · Qt {QT_VERSION_STR} · "
             f"{platform.system()} {platform.release()}"]
    client = session.client if session else None
    if client:
        host = client.server_url.split("://", 1)[-1]
        lines.insert(0, f"Server: {host} · user {client.username} · workspace {client.workspace}")
    return lines


def build(session, error="", step="", layer="", log=""):
    """(subject, body) for an email to support."""
    if error:
        subject = f"{brand.PRODUCT}: could not publish {layer.split(' ', 1)[0] or 'a layer'}"
    else:
        subject = f"{brand.PRODUCT}: issue report"
    details = []
    if error:
        details.append(f"Error: {redact(error)}")
    if step:
        details.append(f"Step: {step}")
    if layer:
        details.append(f"Layer: {redact(layer)}")
    details += environment(session)
    problems = recent_problems()
    if problems:
        details += ["Recent problems:"] + [f"  {redact(line)}" for line in problems]
    body = "What happened:\n\n\n\n— details —\n" + "\n".join(details) + "\n"
    if log:
        body += LOG_HEADING + redact(log) + "\n"
    return subject, body


def mailto_url(subject, body):
    return (f"mailto:{brand.CONTACT}?subject={quote(subject)}&body={quote(body)}")


def fit(subject, body, limit=MAX_MAILTO):
    """The body for the email link: all of it when the link stays under `limit`, otherwise the
    details with the clipboard note and as many of the log's last lines as fit. Returns
    (body, clipped)."""
    if len(mailto_url(subject, body)) <= limit:
        return body, False
    head, _, log = body.partition(LOG_HEADING)
    head = head.rstrip("\n") + "\n\n" + CLIPPED_NOTE + "\n"
    while len(mailto_url(subject, head)) > limit and len(head) > len(CLIPPED_NOTE) + 40:
        cut = head[:-len(CLIPPED_NOTE) - 3]                 # a very long error: shorten the details
        head = cut[:int(len(cut) * 0.8)].rstrip() + "…\n\n" + CLIPPED_NOTE + "\n"
    lines = log.rstrip("\n").splitlines()
    kept = []
    heading = "\n— publish log, last lines —\n"
    while lines:
        trial = head + heading + "\n".join([lines[-1]] + kept) + "\n"
        if len(mailto_url(subject, trial)) > limit:
            break
        kept.insert(0, lines.pop())
    return (head + heading + "\n".join(kept) + "\n" if kept else head), True


def copy_details(subject, body):
    QGuiApplication.clipboard().setText(
        f"To: {brand.CONTACT}\nSubject: {subject}\n\n{body}")


def send(parent, subject, body):
    """Open the user's email app; if there is none, copy the report and say where to send it.
    A report too long for an email link is copied in full first, and the email says to paste it."""
    short, clipped = fit(subject, body)
    if clipped:
        copy_details(subject, body)
    if QDesktopServices.openUrl(QUrl(mailto_url(subject, short))):
        return True
    copy_details(subject, body)
    QMessageBox.information(
        parent, brand.PRODUCT,
        f"No email app opened, so the report was copied to the clipboard.\n\n"
        f"Paste it into an email to {brand.CONTACT}.")
    return False
