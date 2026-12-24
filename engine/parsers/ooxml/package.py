"""Office Open XML packages (DOCX, XLSX): safe reading and faithful rewriting.

Reading untrusted archives:

* limits on entry count, per-part and total uncompressed size, and compression ratio
  (zip bombs); encrypted entries and duplicate names are refused;
* XML is parsed without DTDs, entity expansion or network access, and a document that
  declares a DOCTYPE is refused (OOXML never has one).

Rewriting: the output archive has the same entries in the same order, with the same
compression and timestamps. Parts that were not changed are copied with byte-identical
content; changed XML parts are serialized once, with their original XML declaration
kept byte for byte (lxml cannot tell a missing ``standalone`` from ``standalone="no"``).
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass, field

from lxml import etree

from engine.parsers.base import DocumentError

__all__ = [
    "CT_NS",
    "REL_NS",
    "OoxmlPackage",
    "Relationship",
    "parse_xml",
    "serialize_xml",
]

CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CONTENT_TYPES = "[Content_Types].xml"

MAX_ENTRIES = 10_000
MAX_PART_BYTES = 256 * 2**20
MAX_TOTAL_BYTES = 512 * 2**20
# Ratio above which a large part is treated as a zip bomb. Repetitive XML compresses
# about 10-30x; 200x on a part over 1 MiB is not a document.
MAX_RATIO = 200
_RATIO_MIN_BYTES = 2**20

_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    load_dtd=False,
    dtd_validation=False,
    huge_tree=False,
    remove_blank_text=False,
)


def parse_xml(data: bytes, name: str) -> etree._ElementTree:
    try:
        tree = etree.parse(io.BytesIO(data), _PARSER)
    except etree.XMLSyntaxError as error:
        raise DocumentError(f"part {name} is not well-formed XML") from error
    if tree.docinfo.doctype:
        raise DocumentError(f"part {name} declares a DOCTYPE, which OOXML never does")
    return tree


_DECLARATION = re.compile(rb"(?:\xef\xbb\xbf)?<\?xml\s[^>]*\?>\s*")
_DEFAULT_DECLARATION = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'


def xml_declaration(data: bytes) -> bytes:
    """The part's XML declaration as written, reusable when the part is UTF-8."""
    match = _DECLARATION.match(data)
    if match is None:
        return b""
    declaration = match.group(0)
    encoding = re.search(rb"encoding\s*=\s*[\"']([^\"']+)", declaration)
    if encoding is not None and encoding.group(1).lower() not in (b"utf-8", b"utf8"):
        return _DEFAULT_DECLARATION  # re-encoded as UTF-8
    return declaration


def serialize_xml(tree: etree._ElementTree, declaration: bytes = _DEFAULT_DECLARATION) -> bytes:
    return declaration + etree.tostring(tree, encoding="UTF-8", xml_declaration=False)


@dataclass(frozen=True, slots=True)
class Relationship:
    id: str
    type: str
    target: str  # resolved part name, or the raw target when external
    external: bool


@dataclass
class OoxmlPackage:
    data: bytes = field(repr=False)
    infos: list[zipfile.ZipInfo]
    content_types: dict[str, str]  # part name (no leading "/") -> content type
    _archive: zipfile.ZipFile = field(repr=False)
    _trees: dict[str, etree._ElementTree] = field(default_factory=dict, repr=False)
    _declarations: dict[str, bytes] = field(default_factory=dict, repr=False)

    @classmethod
    def open(cls, data: bytes) -> OoxmlPackage:
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as error:
            raise DocumentError("file is not a valid ZIP archive") from error
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            raise DocumentError(f"archive has more than {MAX_ENTRIES} entries")
        names = [info.filename for info in infos]
        if len(set(names)) != len(names):
            raise DocumentError("archive has duplicate entry names")
        total = 0
        for info in infos:
            if info.flag_bits & 0x1:
                raise DocumentError("archive has encrypted entries")
            if info.file_size > MAX_PART_BYTES:
                raise DocumentError(f"part {info.filename} is too large")
            if info.file_size > _RATIO_MIN_BYTES and info.file_size > MAX_RATIO * max(
                info.compress_size, 1
            ):
                raise DocumentError(f"part {info.filename} is suspiciously compressed")
            total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise DocumentError(f"archive expands to more than {MAX_TOTAL_BYTES // 2**20} MiB")
        package = cls(data=data, infos=infos, content_types={}, _archive=archive)
        package.content_types = package._read_content_types()
        return package

    # --- reading ---------------------------------------------------------------------

    @property
    def names(self) -> list[str]:
        return [info.filename for info in self.infos if not info.is_dir()]

    def read(self, name: str) -> bytes:
        info = self._archive.getinfo(name)
        try:
            with self._archive.open(info) as handle:
                data = handle.read(info.file_size + 1)
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, OSError) as error:
            # A damaged entry, a wrong checksum, an unknown compression (found by the
            # hostile-document tests, ADR 0023).
            raise DocumentError(f"part {name} cannot be read from the archive") from error
        if len(data) != info.file_size:  # the header lied about the size
            raise DocumentError(f"part {name} does not match its declared size")
        return data

    def xml(self, name: str) -> etree._ElementTree:
        """Parsed XML part, cached: edits to the tree are what :meth:`rebuild` writes."""
        if name not in self._trees:
            data = self.read(name)
            self._trees[name] = parse_xml(data, name)
            self._declarations[name] = xml_declaration(data)
        return self._trees[name]

    def has(self, name: str) -> bool:
        return name in self._archive.NameToInfo

    def content_type(self, name: str) -> str:
        return self.content_types.get(name, "")

    def is_xml(self, name: str) -> bool:
        content_type = self.content_type(name)
        return content_type.endswith("+xml") or content_type in (
            "application/xml",
            "text/xml",
        )

    def _read_content_types(self) -> dict[str, str]:
        if not self.has(CONTENT_TYPES):
            raise DocumentError("not an Office Open XML package (no content types)")
        root = parse_xml(self.read(CONTENT_TYPES), CONTENT_TYPES).getroot()
        defaults: dict[str, str] = {}
        overrides: dict[str, str] = {}
        for element in root:
            if element.tag == f"{{{CT_NS}}}Default":
                defaults[element.get("Extension", "").lower()] = element.get("ContentType", "")
            elif element.tag == f"{{{CT_NS}}}Override":
                part = element.get("PartName", "").lstrip("/")
                overrides[part] = element.get("ContentType", "")
        result: dict[str, str] = {}
        for name in self.names:
            if name in overrides:
                result[name] = overrides[name]
            else:
                extension = posixpath.splitext(name)[1].lstrip(".").lower()
                result[name] = defaults.get(extension, "")
        return result

    def relationships(self, source: str) -> list[Relationship]:
        """Relationships of part ``source`` ("" for the package itself)."""
        directory, base = posixpath.split(source)
        rels_name = posixpath.join(directory, "_rels", f"{base}.rels")
        if not self.has(rels_name):
            return []
        result = []
        for element in self.xml(rels_name).getroot():
            if element.tag != f"{{{REL_NS}}}Relationship":
                continue
            target = element.get("Target", "")
            external = element.get("TargetMode") == "External"
            if not external:
                if target.startswith("/"):
                    target = target.lstrip("/")
                else:
                    target = posixpath.normpath(posixpath.join(directory, target))
            result.append(
                Relationship(element.get("Id", ""), element.get("Type", ""), target, external)
            )
        return result

    @staticmethod
    def rels_part(source: str) -> str:
        directory, base = posixpath.split(source)
        return posixpath.join(directory, "_rels", f"{base}.rels")

    # --- writing ---------------------------------------------------------------------

    def rebuild(
        self,
        changed: set[str],
        removed: frozenset[str] = frozenset(),
        replaced: dict[str, bytes] | None = None,
    ) -> bytes:
        """The package with the cached trees of ``changed`` parts serialized anew and the
        ``replaced`` binary parts written with their new bytes."""
        replaced = replaced or {}
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            for info in self.infos:
                if info.filename in removed:
                    continue
                if info.filename in replaced:
                    data = replaced[info.filename]
                elif info.filename in changed:
                    data = serialize_xml(
                        self._trees[info.filename], self._declarations[info.filename]
                    )
                else:
                    data = self.read(info.filename)
                copy = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                copy.compress_type = info.compress_type
                copy.external_attr = info.external_attr
                copy.create_system = info.create_system
                archive.writestr(copy, data)
        return output.getvalue()
