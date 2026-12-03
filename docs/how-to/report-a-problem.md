# Report a problem

## When publishing fails

The Publish tab shows the step that failed and the error, with two buttons:

- **Report this problem** opens an email to the Quarticle team (contact@quarticle.ch), already
  filled in with:
  the error, the step that failed, the layer type and where its data comes from, the server,
  your username and workspace, and the plugin, QGIS, Qt and operating system versions. Add
  what you were doing and send it.
- **Copy details** copies the same text, with the address to send it to, for webmail users.
  It's also copied automatically when no email app opens.
- **A long publish log** (a slow import checked for many minutes) doesn't fit in the email that
  opens: mail apps cut it. The whole report, with the full log, is then copied to the clipboard,
  and the email has the details, the log's last lines and *[The full report … was copied to the
  clipboard: paste it here.]*. Paste it in place of that line.

If you had closed the panel, QGIS shows the error in the message bar with a **Report**
button.

## When signing in fails

Click **Report this problem…** under the message. The email has the message, the server's answer
behind it (for example *GET /geopublisher/styles/workspace → 403: Insufficient rights …*) and the
right that's missing, so support can tell what to change.

## Anything else

Open the account menu (your username, top right of the GeoPublisher panel) → **Report an
issue…**. It opens the same email with your environment filled in.

Every report also lists the **recent problems**: the technical reason behind the last few
messages (the call, its status, the server's answer). A message only says what to do, such as
*Ask your administrator for help.*; the reason stays in the report.

## What is never included

Passwords, tokens, cloud credentials and full data paths are never put in a report. Paths are
reduced to the kind of source (for example *GeoTIFF on S3*).
