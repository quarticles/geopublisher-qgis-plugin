"""Reading XML safely: SLDs, SVG icons, QGIS styles and WMS capabilities, from the user's files
and from the server.

The only XML reader in the plugin. It gives the same tree and the same canonical text as
xml.etree.ElementTree did, built on Python's expat parser, and refuses what defusedxml refuses:

- entity declarations that point outside the document (external and unparsed entities: XXE);
- entity expansion bombs ("billion laughs"), stopped by expat's own limits (expat 2.4.1 and
  later; with an older expat every entity declaration is refused).

Internal entities stay readable: SVG editors (Illustrator) declare namespaces as entities.
"""

import pyexpat
from xml.parsers import expat

XML_NS = "http://www.w3.org/XML/1998/namespace"
# The prefixes xml.etree knows by heart (ElementTree._namespace_map), used the same way here.
KNOWN_PREFIXES = {
    XML_NS: "xml",
    "http://www.w3.org/1999/xhtml": "html",
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#": "rdf",
    "http://schemas.xmlsoap.org/wsdl/": "wsdl",
    "http://www.w3.org/2001/XMLSchema": "xs",
    "http://www.w3.org/2001/XMLSchema-instance": "xsi",
    "http://purl.org/dc/elements/1.1/": "dc",
}
EXPAT_LIMITS_EXPANSION = pyexpat.version_info >= (2, 4, 1)


class ParseError(ValueError):
    """XML that can't be read, or that is refused. str() is expat's message, as ElementTree's."""

    def __init__(self, message, position=None):
        super().__init__(message)
        self.position = position


class Element:
    """An element as ElementTree has it: tag ("{namespace}name"), attrib, text, tail, children."""

    def __init__(self, tag, attrib=None):
        self.tag = tag
        self.attrib = attrib if attrib is not None else {}
        self.text = None
        self.tail = None
        self._children = []

    def __iter__(self):
        return iter(self._children)

    def __len__(self):
        return len(self._children)

    def __getitem__(self, index):
        return self._children[index]

    def append(self, child):
        self._children.append(child)

    def get(self, key, default=None):
        return self.attrib.get(key, default)

    def set(self, key, value):
        self.attrib[key] = value

    def items(self):
        return self.attrib.items()

    def iter(self, tag=None):
        """This element and every element inside it, in document order."""
        if tag is None or self.tag == tag:
            yield self
        for child in self._children:
            yield from child.iter(tag)

    def itertext(self):
        """The text inside this element, in document order (its own tail left out)."""
        if self.text:
            yield self.text
        for child in self._children:
            yield from child.itertext()
            if child.tail:
                yield child.tail

    def __repr__(self):
        return f"<Element {self.tag!r}>"


def escape(text, quote=False, apostrophe=False):
    """&, < and > as entities (xml.sax.saxutils.escape); with quote, " too, and with apostrophe, '."""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if quote:
        text = text.replace('"', "&quot;")
    if apostrophe:
        text = text.replace("'", "&apos;")
    return text


def _clark(name):
    """expat's "namespace}name" as "{namespace}name"."""
    return "{" + name if "}" in name else name


def _parse(data, start, end, text, start_ns=None, pi=None):
    """Run expat over data (str or bytes) with these handlers, refusing the attacks above."""
    parser = expat.ParserCreate(None, "}")
    parser.buffer_text = True
    parser.ordered_attributes = True

    def refuse(*_):
        raise ParseError(f"external entities are not allowed: line {parser.CurrentLineNumber}, "
                         f"column {parser.CurrentColumnNumber}", (parser.CurrentLineNumber, parser.CurrentColumnNumber))

    def entity_declared(_name, _is_parameter, value, _base, system_id, public_id, notation):
        if value is None or system_id or public_id or notation or not EXPAT_LIMITS_EXPANSION:
            refuse()

    def default(data):
        # As ElementTree: an entity reference expat leaves to us is one nobody declared.
        if data[:1] == "&":
            line, column = parser.ErrorLineNumber, parser.ErrorColumnNumber
            raise ParseError(f"undefined entity {data}: line {line}, column {column}", (line, column))

    parser.EntityDeclHandler = entity_declared
    parser.UnparsedEntityDeclHandler = refuse
    parser.ExternalEntityRefHandler = refuse
    parser.DefaultHandlerExpand = default
    parser.StartElementHandler = lambda tag, attrs: start(
        _clark(tag), {_clark(attrs[i]): attrs[i + 1] for i in range(0, len(attrs), 2)})
    parser.EndElementHandler = lambda tag: end(_clark(tag))
    parser.CharacterDataHandler = text
    if start_ns is not None:
        parser.StartNamespaceDeclHandler = lambda prefix, uri: start_ns(prefix or "", uri or "")
    if pi is not None:
        parser.ProcessingInstructionHandler = pi
    try:
        parser.Parse(data, False)
        parser.Parse(b"", True)
    except expat.ExpatError as e:
        raise ParseError(str(e), (e.lineno, e.offset)) from None


def fromstring(data):
    """The root Element of an XML document (str or bytes), as ElementTree.fromstring gives it:
    comments and processing instructions left out."""
    stack, done, pending = [], [], []
    last, in_tail = [None], [False]

    def flush():
        if pending:
            if last[0] is not None:
                value = "".join(pending)
                if in_tail[0]:
                    last[0].tail = value
                else:
                    last[0].text = value
            pending.clear()

    def start(tag, attrib):
        flush()
        element = Element(tag, attrib)
        if stack:
            stack[-1].append(element)
        stack.append(element)
        last[0], in_tail[0] = element, False

    def end(_tag):
        flush()
        last[0], in_tail[0] = stack.pop(), True
        if not stack:
            done.append(last[0])

    _parse(data, start, end, pending.append)
    flush()
    return done[0]


class _Canonical:
    """Canonical XML (C14N 2.0) of a stream of parse events, as ElementTree.canonicalize writes
    it with its default options: no comments, prefixes kept, attributes sorted by namespace and
    name, namespace declarations only where first used, optionally whitespace around text stripped
    (except inside xml:space="preserve")."""

    def __init__(self, strip_text):
        self.out = []
        self.strip_text = strip_text
        self.pending = []
        self.declared = [[(XML_NS, "xml")]]          # (uri, prefix) written so far, per element
        self.in_scope = [list(KNOWN_PREFIXES.items()), []]   # (uri, prefix) the input declared
        self.preserve = [False]
        self.root_seen = False
        self.root_done = False

    @staticmethod
    def _scopes(stack):
        for level in reversed(stack):
            yield from level

    def _qname(self, name):
        uri, local = name[1:].rsplit("}", 1) if name[:1] == "{" else ("", name)
        seen = set()
        for u, prefix in self._scopes(self.declared):
            if u == uri and prefix not in seen:
                return (f"{prefix}:{local}" if prefix else local), local, uri
            seen.add(prefix)
        if not uri and "" not in seen:
            return local, local, uri
        for u, prefix in self._scopes(self.in_scope):
            if u == uri:
                self.declared[-1].append((uri, prefix))
                return (f"{prefix}:{local}" if prefix else local), local, uri
        if not uri:
            return local, local, uri
        raise ParseError(f'Namespace "{uri}" is not declared in scope')

    def _flush(self):
        value = "".join(self.pending)
        self.pending.clear()
        if self.strip_text and not self.preserve[-1]:
            value = value.strip()
        if value and self.root_seen:
            self.out.append(_cdata(value))

    def text(self, value):
        self.pending.append(value)

    def start_ns(self, prefix, uri):
        if self.pending:
            self._flush()
        self.in_scope[-1].append((uri, prefix))

    def start(self, tag, attrib):
        if self.pending:
            self._flush()
        new = []
        self.declared.append(new)
        names = {name: self._qname(name) for name in sorted({tag, *attrib}, key=lambda n: n.split("}", 1))}
        written = sorted(("xmlns:" + prefix if prefix else "xmlns", uri) for uri, prefix in new)
        for key, value in sorted(attrib.items()):
            qname, local, uri = names[key]
            written.append((qname if uri else local, value))
        space = attrib.get("{%s}space" % XML_NS)
        self.preserve.append(space == "preserve" if space else self.preserve[-1])
        self.out.append("<" + names[tag][0] + "".join(f' {k}="{_attribute(v)}"' for k, v in written) + ">")
        self.root_seen = True
        self.in_scope.append([])

    def end(self, tag):
        if self.pending:
            self._flush()
        self.out.append(f"</{self._qname(tag)[0]}>")
        self.preserve.pop()
        self.root_done = len(self.preserve) == 1
        self.declared.pop()
        self.in_scope.pop()

    def pi(self, target, data):
        if self.root_done:
            self.out.append("\n")
        elif self.root_seen and self.pending:
            self._flush()
        self.out.append(f"<?{target} {_cdata(data)}?>" if data else f"<?{target}?>")
        if not self.root_seen:
            self.out.append("\n")


def _cdata(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#xD;")


def _attribute(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
            .replace("\t", "&#x9;").replace("\n", "&#xA;").replace("\r", "&#xD;"))


def canonicalize(data, strip_text=False):
    """The canonical text (C14N 2.0) of an XML document, as ElementTree.canonicalize gives it."""
    writer = _Canonical(strip_text)
    _parse(data, writer.start, writer.end, writer.text, writer.start_ns, writer.pi)
    return "".join(writer.out)


def canonical(root, strip_text=False):
    """The canonical text of an Element tree, as ElementTree.canonicalize(ElementTree.tostring(root))
    gives it: namespaces get the prefixes tostring would give them (ns0, ns1, …)."""
    prefixes = {}
    for element in root.iter():
        for name in (element.tag, *element.attrib):
            if name[:1] == "{":
                uri = name[1:].rsplit("}", 1)[0]
                if uri not in prefixes:
                    prefix = KNOWN_PREFIXES.get(uri) or f"ns{len(prefixes)}"
                    if prefix != "xml":
                        prefixes[uri] = prefix
    writer = _Canonical(strip_text)
    for uri, prefix in sorted(prefixes.items(), key=lambda item: item[1]):
        writer.start_ns(prefix, uri)

    def lines(value):
        # tostring writes text as it is, and reading it back makes every line end a "\n".
        return value.replace("\r\n", "\n").replace("\r", "\n")

    def walk(element):
        writer.start(element.tag, element.attrib)
        if element.text:
            writer.text(lines(element.text))
        for child in element:
            walk(child)
            if child.tail:
                writer.text(lines(child.tail))
        writer.end(element.tag)

    walk(root)
    return "".join(writer.out)
