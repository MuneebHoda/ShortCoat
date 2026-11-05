"""Bounded ZIP/XML preflight before python-docx sees an in-memory package."""

import posixpath
from io import BytesIO
from typing import cast
from xml.etree import ElementTree
from xml.parsers import expat
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from docx import Document
from docx.oxml.text.paragraph import CT_P
from docx.text.paragraph import Paragraph

from .errors import fail_cv
from .limits import (
    MAX_COMPRESSION_RATIO,
    MAX_TEXT_BYTES,
    MAX_XML_DEPTH,
    MAX_XML_ELEMENTS,
    MAX_ZIP_EXPANDED_BYTES,
    MAX_ZIP_MEMBER_BYTES,
    MAX_ZIP_MEMBERS,
)
from .parser import Extraction

_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE_DOCUMENT = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
)
_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_PARAGRAPH = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"


def _reject_xml(*_args: object) -> int:
    fail_cv("unsafe_document")


def _xml(data: bytes) -> ElementTree.Element:
    depth = 0
    count = 0

    def start(_name: str, _attrs: dict[str, str]) -> None:
        nonlocal depth, count
        depth += 1
        count += 1
        if depth > MAX_XML_DEPTH or count > MAX_XML_ELEMENTS:
            fail_cv("resource_limit")

    def end(_name: str) -> None:
        nonlocal depth
        depth -= 1

    parser = expat.ParserCreate()
    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.StartDoctypeDeclHandler = _reject_xml
    parser.EntityDeclHandler = _reject_xml
    parser.ExternalEntityRefHandler = _reject_xml
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.Parse(data, True)
    return ElementTree.fromstring(data)


def _name(info: ZipInfo) -> str:
    name = info.filename
    path = name[:-1] if info.is_dir() else name
    if (
        not path
        or len(name.encode("utf-8")) > 512
        or "\\" in name
        or "\0" in name
        or name.startswith("/")
        or ":" in name
        or posixpath.normpath(path) != path
        or ".." in path.split("/")
        or (info.is_dir() and info.file_size != 0)
    ):
        fail_cv("unsafe_document")
    lower = name.lower()
    if (
        "embeddings/" in lower
        or "activex/" in lower
        or "vbaproject" in lower
        or lower.endswith((".bin", ".zip", ".docm", ".dotm", ".exe", ".js", ".vbs"))
        or ((info.external_attr >> 16) & 0o170000) == 0o120000
        or info.flag_bits & 1
        or info.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
    ):
        fail_cv("unsafe_document")
    if (
        info.file_size > MAX_ZIP_MEMBER_BYTES
        or info.file_size > max(1, info.compress_size) * MAX_COMPRESSION_RATIO
    ):
        fail_cv("resource_limit")
    return name


def _member(archive: ZipFile, info: ZipInfo) -> bytes:
    data = bytearray()
    with archive.open(info) as stream:
        while chunk := stream.read(65536):
            if len(data) + len(chunk) > MAX_ZIP_MEMBER_BYTES:
                fail_cv("resource_limit")
            data.extend(chunk)
    if len(data) != info.file_size:
        fail_cv("malformed_document")
    return bytes(data)


def _rels(root: ElementTree.Element, name: str, names: set[str]) -> bool:
    if root.tag != f"{{{_RELATIONSHIPS}}}Relationships":
        fail_cv("malformed_document")
    ids: set[str] = set()
    main = False
    base = "" if name == "_rels/.rels" else posixpath.dirname(posixpath.dirname(name))
    for rel in root:
        if rel.tag != f"{{{_RELATIONSHIPS}}}Relationship":
            fail_cv("malformed_document")
        identifier, target, kind = rel.get("Id"), rel.get("Target", ""), rel.get("Type", "")
        if not identifier or identifier in ids or not target or not kind:
            fail_cv("malformed_document")
        ids.add(identifier)
        if rel.get("TargetMode", "Internal") != "Internal":
            fail_cv("unsafe_document")
        if (
            ":" in target
            or "\\" in target
            or target.startswith("/")
            or "?" in target
            or "#" in target
        ):
            fail_cv("unsafe_document")
        resolved = posixpath.normpath(posixpath.join(base, target))
        if resolved.startswith("../") or resolved not in names:
            fail_cv("malformed_document")
        if kind == _OFFICE_DOCUMENT:
            if name != "_rels/.rels" or resolved != "word/document.xml" or main:
                fail_cv("malformed_document")
            main = True
    return main


def _content_types(root: ElementTree.Element) -> tuple[dict[str, str], dict[str, str]]:
    if root.tag != f"{{{_CONTENT_TYPES}}}Types":
        fail_cv("malformed_document")
    defaults: dict[str, str] = {}
    overrides: dict[str, str] = {}
    for item in root:
        content_type = item.get("ContentType", "").lower()
        if not content_type:
            fail_cv("malformed_document")
        if any(word in content_type for word in ("macro", "vba", "oleobject", "activex")):
            fail_cv("unsafe_document")
        if item.tag == f"{{{_CONTENT_TYPES}}}Default":
            key, target = item.get("Extension", "").casefold(), defaults
        elif item.tag == f"{{{_CONTENT_TYPES}}}Override":
            part = item.get("PartName", "")
            if not part.startswith("/"):
                fail_cv("malformed_document")
            key, target = part[1:].casefold(), overrides
        else:
            fail_cv("malformed_document")
        if not key or key in target:
            fail_cv("malformed_document")
        target[key] = content_type
    if overrides.get("word/document.xml") != _MAIN_TYPE:
        fail_cv("unsupported_format")
    return defaults, overrides


def _passive_image(name: str, data: bytes, content_type: str) -> None:
    lower = name.casefold()
    if not (
        (lower.startswith("word/media/") and lower.count("/") == 2)
        or (lower.startswith("docprops/thumbnail.") and lower.count("/") == 1)
    ):
        fail_cv("unsafe_document")
    extension = lower.rsplit(".", 1)[-1]
    valid = False
    if extension == "png" and content_type == "image/png":
        valid = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif extension in {"jpg", "jpeg"} and content_type in {"image/jpeg", "image/jpg"}:
        valid = data.startswith(b"\xff\xd8\xff") and data.rstrip(b"\x00 \r\n\t").endswith(
            b"\xff\xd9"
        )
    elif extension == "gif" and content_type == "image/gif":
        valid = data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b";")
    elif extension == "bmp" and content_type in {"image/bmp", "image/x-ms-bmp"}:
        valid = (
            len(data) >= 14
            and data.startswith(b"BM")
            and int.from_bytes(data[2:6], "little") == len(data)
        )
    elif extension in {"tif", "tiff"} and content_type == "image/tiff":
        valid = len(data) >= 8 and data.startswith((b"II*\x00", b"MM\x00*"))
    if not valid:
        fail_cv("unsafe_document")


def _preflight(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        fail_cv("unsupported_format")
    with ZipFile(BytesIO(data)) as archive:
        infos = archive.infolist()
        if len(infos) > MAX_ZIP_MEMBERS:
            fail_cv("resource_limit")
        names = {_name(info) for info in infos}
        if len(names) != len(infos) or len({name.casefold() for name in names}) != len(names):
            fail_cv("malformed_document")
        if not {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}.issubset(names):
            fail_cv("malformed_document")
        if sum(info.file_size for info in infos) > MAX_ZIP_EXPANDED_BYTES:
            fail_cv("resource_limit")
        defaults, overrides = _content_types(
            _xml(_member(archive, archive.getinfo("[Content_Types].xml")))
        )
        total = 0
        has_main = False
        for info in infos:
            blob = _member(archive, info)
            total += len(blob)
            if total > MAX_ZIP_EXPANDED_BYTES:
                fail_cv("resource_limit")
            if blob.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
                fail_cv("unsafe_document")
            if info.is_dir():
                continue
            lower = info.filename.casefold()
            xml_part = lower.endswith((".xml", ".rels"))
            # A renamed XML part still gets the same DTD/entity checks before
            # rejection; signature inspection is not a substitute for XML parsing.
            looks_xml = (
                blob[:256]
                .replace(b"\x00", b"")
                .lstrip(b"\xef\xbb\xbf\xff\xfe \r\n\t")
                .startswith(b"<")
            )
            content_type = overrides.get(lower, defaults.get(lower.rsplit(".", 1)[-1], ""))
            if xml_part or looks_xml:
                root = _xml(blob)
                if not xml_part:
                    fail_cv("unsafe_document")
                if lower != "[content_types].xml" and not (
                    content_type.endswith("+xml") or content_type in {"application/xml", "text/xml"}
                ):
                    fail_cv("unsafe_document")
                if lower.endswith(".rels"):
                    found = _rels(root, info.filename, names)
                    has_main = has_main or found
                del root
            else:
                _passive_image(info.filename, blob, content_type)
            del blob
        if not has_main:
            fail_cv("malformed_document")


def extract_docx(data: bytes) -> Extraction:
    _preflight(data)
    document = Document(BytesIO(data))
    parts: list[str] = []
    length = 0
    # Walk real paragraphs once, including nested tables; do not expand merged-cell grids.
    for element in document.element.iter(_PARAGRAPH):
        text = Paragraph(cast(CT_P, element), document).text
        length += len(text.encode("utf-8")) + 1
        if length > MAX_TEXT_BYTES:
            fail_cv("resource_limit")
        parts.append(text)
    text = "\n".join(parts).strip()
    return Extraction("docx", text, None, "text" if text else "insufficient_text")
