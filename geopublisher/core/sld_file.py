"""An SLD file from this computer, for the Styles tab: its text in the encoding it declares (said
UTF-8 from then on, as it's sent). The SLD is kept as written: SVG icons named by a path relative
to the file are found beside it when the style is checked and created (icons.collect's base_dir)."""

import codecs
import math
import os
import re

MAX_BYTES = 10 * 1024 * 1024                     # an SLD with embedded images is still far smaller
_DECLARED = re.compile(r"""^\s*<\?xml[^>]*?\bencoding\s*=\s*["']([A-Za-z0-9._-]+)["']""")
_DECLARATION = re.compile(r"""^(\s*<\?xml[^>]*?\bencoding\s*=\s*)(["'])[^"']*\2""")

# Byte order marks, longest first: the UTF-32 LE mark starts with the UTF-16 LE one.
_BOMS = ((codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"), (codecs.BOM_UTF8, "utf-8"),
         (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be"))


class SldFileError(Exception):
    pass


def read(path):
    """The SLD's text. Raises SldFileError with the reason."""
    name = os.path.basename(path)
    try:
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            # Rounded up, so a file just over the limit doesn't read "10.0 MB; at most 10 MB".
            mb = math.ceil(size / 1024 / 1024 * 10) / 10
            raise SldFileError(f"{name} is {mb:.1f} MB; an SLD can be at most {MAX_BYTES // 1024 // 1024} MB.")
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        raise SldFileError(f"Couldn't read {name}: {e.strerror or e}") from e
    text = decode(data, name)
    return _DECLARATION.sub(r"\1\2UTF-8\2", text, count=1)


def _sniff(data):
    """The encoding of an XML file without a byte order mark, from where its first character's
    zero bytes are (XML 1.0, appendix F): UTF-32 or UTF-16, big or little endian; else None (an
    encoding that writes "<?xml" one byte per character, named by the declaration)."""
    head = data[:4]
    if len(head) < 4:
        return None
    zero = [b == 0 for b in head]
    if zero == [True, True, True, False]:
        return "utf-32-be"
    if zero == [False, True, True, True]:
        return "utf-32-le"
    if zero == [True, False, True, False]:
        return "utf-16-be"
    if zero == [False, True, False, True]:
        return "utf-16-le"
    return None


def decode(data, name="the file"):
    """The text of an XML file: by its byte order mark, else by the zero bytes UTF-16 and UTF-32
    write, else in the encoding its declaration names, else UTF-8."""
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            return _decode(data[len(bom):], encoding, name)
    sniffed = _sniff(data)
    if sniffed:
        return _decode(data, sniffed, name)
    declared = _DECLARED.match(data[:200].decode("latin-1"))
    encoding = declared.group(1) if declared else "utf-8"
    if re.match(r"(?i)^(utf|ucs)-?(16|32|2|4)\b", encoding):
        encoding = "utf-8"        # says UTF-16/32 but is written one byte per character: as UTF-8
    return _decode(data, encoding, name)


def _decode(data, encoding, name):
    try:
        text = data.decode(encoding)
    except LookupError as e:
        raise SldFileError(f"{name} declares the encoding “{encoding}”, which isn't known.") from e
    except UnicodeDecodeError as e:
        raise SldFileError(f"{name} isn't {encoding.upper()} text (byte {e.start + 1}); "
                           "is it an SLD?") from e
    if "\x00" in text:
        raise SldFileError(f"{name} isn't a text file; is it an SLD?")
    return text
