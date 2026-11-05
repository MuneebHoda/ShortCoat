"""Strict text-only pypdf extraction inside the disposable worker."""

import base64
import zlib
from io import BytesIO

from pypdf import PdfReader, apply_configuration
from pypdf.errors import LimitReachedError
from pypdf.generic import ArrayObject, DictionaryObject, EncodedStreamObject, IndirectObject

from .errors import fail_cv
from .limits import MAX_PDF_PAGES, MAX_TEXT_BYTES
from .parser import Extraction

_UNSAFE_KEYS = {
    "/OpenAction",
    "/AA",
    "/JavaScript",
    "/JS",
    "/EmbeddedFiles",
    "/EF",
    "/Launch",
    "/RichMedia",
    "/XFA",
}
_UNSAFE_ACTIONS = {
    "/JavaScript",
    "/Launch",
    "/URI",
    "/GoToR",
    "/SubmitForm",
    "/ImportData",
    "/Rendition",
    "/Movie",
    "/Sound",
}


def _strict_flate(stream: EncodedStreamObject) -> None:
    filters = stream.get("/Filter")
    chain = list(filters) if isinstance(filters, ArrayObject) else [filters]
    if "/FlateDecode" not in chain and "/Fl" not in chain:
        return
    encoded = stream._data
    for filter in chain:
        if filter in {"/FlateDecode", "/Fl"}:
            decoder = zlib.decompressobj()
            decoded = decoder.decompress(encoded, 8 * 1024 * 1024 + 1)
            if len(decoded) > 8 * 1024 * 1024 or decoder.unconsumed_tail:
                fail_cv("resource_limit")
            # pypdf deliberately recovers malformed/truncated Flate data. Our
            # ingestion boundary requires complete streams, before that recovery.
            if not decoder.eof or decoder.unused_data:
                fail_cv("malformed_document")
            encoded = decoded
        elif filter in {"/ASCII85Decode", "/A85"}:
            encoded = base64.a85decode(encoded, adobe=True)
        elif filter in {"/ASCIIHexDecode", "/AHx"}:
            encoded = bytes.fromhex(encoded.rstrip().removesuffix(b">").decode("ascii"))
        else:
            fail_cv("unsupported_format")


def _safe_objects(reader: PdfReader) -> None:
    pending: list[object] = [reader.trailer]
    # Include unreferenced objects: hidden attachments/actions are still unsupported.
    pending.extend(
        IndirectObject(identifier, generation, reader)
        for generation, entries in reader.xref.items()
        for identifier in entries
        if identifier and generation != 65535
    )
    pending.extend(IndirectObject(identifier, 0, reader) for identifier in reader.xref_objStm)
    visited: set[tuple[int, int]] = set()
    steps = 0
    while pending:
        steps += 1
        if steps > 20000:
            fail_cv("resource_limit")
        value = pending.pop()
        if isinstance(value, IndirectObject):
            key = (value.idnum, value.generation)
            if key in visited:
                continue
            visited.add(key)
            if len(visited) > 10000:
                fail_cv("resource_limit")
            pending.append(value.get_object())
        elif isinstance(value, DictionaryObject):
            if isinstance(value, EncodedStreamObject):
                _strict_flate(value)
            if _UNSAFE_KEYS.intersection(value) or value.get("/S") in _UNSAFE_ACTIONS:
                fail_cv("unsafe_document")
            if value.get("/Type") in {"/Filespec", "/EmbeddedFile"}:
                fail_cv("unsafe_document")
            pending.extend(value.values())
        elif isinstance(value, ArrayObject):
            pending.extend(value)


def extract_pdf(data: bytes) -> Extraction:
    if not data.startswith(b"%PDF-"):
        fail_cv("unsupported_format")
    parts: list[str] = []
    length = 0

    def append(text: str, *_ignored: object) -> None:
        nonlocal length
        length += len(text.encode("utf-8"))
        if length > MAX_TEXT_BYTES:
            fail_cv("resource_limit")
        parts.append(text)

    try:
        with apply_configuration(
            maximum_declared_stream_length=8 * 1024 * 1024,
            array_based_stream_maximum_output_length=8 * 1024 * 1024,
            zlib_maximum_output_length=8 * 1024 * 1024,
            lzw_maximum_output_length=8 * 1024 * 1024,
            run_length_maximum_output_length=8 * 1024 * 1024,
            brotli_maximum_output_length=8 * 1024 * 1024,
            jbig2_maximum_output_length=8 * 1024 * 1024,
            zlib_maximum_recovery_input_length=1024 * 1024,
            stream_decoding_work_maximum_length=16 * 1024 * 1024,
            stream_parsing_work_maximum_count=100000,
            stream_filters_maximum_length=4,
            array_maximum_element_count=10000,
            dictionary_maximum_element_count=10000,
            page_tree_maximum_entries=1000,
            page_tree_maximum_depth=20,
            page_tree_maximum_page_entries=10000,
            xform_maximum_invocations_per_extraction=100,
            jbig2dec_binary=None,
        ):
            with PdfReader(
                BytesIO(data),
                strict=True,
                root_object_recovery_limit=100,
                xref_stream_maximum_entries=10000,
            ) as reader:
                if reader.is_encrypted:
                    fail_cv("encrypted_pdf")
                if (
                    sum(len(group) for group in reader.xref.values()) + len(reader.xref_objStm)
                    > 10000
                ):
                    fail_cv("resource_limit")
                _safe_objects(reader)
                page_count = len(reader.pages)
                if page_count > MAX_PDF_PAGES:
                    fail_cv("resource_limit")
                for page in reader.pages:
                    page.extract_text(visitor_text=append)
                    append("\n")
    except LimitReachedError:
        fail_cv("resource_limit")
    text = "".join(parts).strip()
    return Extraction("pdf", text, page_count, "text" if len(text) >= 300 else "insufficient_text")
