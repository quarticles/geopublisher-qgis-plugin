"""Remove secrets from text shown to people or sent to support: errors, data paths, logs."""

import re

_SECRET_PATTERNS = (
    # key=value pairs whose name says it's a secret (AWS/Azure/GDAL options, URLs, connection strings)
    (re.compile(r"(?i)\b([A-Z0-9_]*(?:key|secret|token|password|passwd|sig|signature|credential)[A-Z0-9_]*)"
                r"(\s*[=:]\s*)([^\s&;|,'\"]+)"), r"\1\2***"),
    # query strings of URLs (SAS tokens, signed URLs)
    (re.compile(r"(https?://[^\s?]+)\?[^\s'\"]+"), r"\1?***"),
    # bearer tokens and JWTs
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"), "Bearer ***"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), "***"),
)


def redact(text):
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text
