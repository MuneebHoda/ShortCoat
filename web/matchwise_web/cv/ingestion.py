"""Bounded ASGI ingestion; framework form/file objects never own private bytes."""

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from matchwise_core.schemas.cv import SetupConfiguration
from python_multipart import MultipartParser
from starlette.requests import Request

from .errors import CvError, fail_cv
from .limits import (
    INGEST_TIMEOUT_SECONDS,
    MAX_FILE_BYTES,
    MAX_FILENAME_BYTES,
    MAX_FRAMES,
    MAX_FRAMING_BYTES,
    MAX_HEADER_BYTES,
    MAX_HEADERS,
    MAX_PARTS,
    MAX_REQUEST_BYTES,
    MAX_TEXT_BYTES,
)

DocumentFormat = Literal["pdf", "docx"]
_PDF_MIME = b"application/pdf"
_DOCX_MIME = b"application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_TOKEN = rb"[A-Za-z0-9!#$%&'*+.^_`|~-]+"
_PARAMETER = re.compile(
    rb"\s*;\s*(" + _TOKEN + rb')\s*=\s*("(?:[^"\\\r\n]|\\["\\])*"|' + _TOKEN + rb")"
)
_BOUNDARY = re.compile(rb"[A-Za-z0-9'()+_,./:=?-]{1,70}")
_FIELD_NAMES = {b"cv", b"personalStatement", b"personalStatementText", b"configuration"}
_READ_PIECE_BYTES = 65536


@dataclass(frozen=True, slots=True, repr=False)
class UploadedDocument:
    data: bytes
    format: DocumentFormat


@dataclass(frozen=True, slots=True, repr=False)
class IngestedDocuments:
    cv: UploadedDocument | None = None
    personal_statement: UploadedDocument | None = None
    personal_statement_text: str | None = None
    configuration: SetupConfiguration | None = None


def _configuration(data: bytes | bytearray | dict[str, object]) -> SetupConfiguration:
    return SetupConfiguration.parse(bytes(data) if isinstance(data, bytearray) else data)


def _parameters(value: bytes) -> tuple[bytes, dict[bytes, bytes]]:
    if len(value) > MAX_HEADER_BYTES or any(c < 32 or c == 127 for c in value):
        fail_cv("invalid_request")
    first, separator, _rest = value.partition(b";")
    parameters: dict[bytes, bytes] = {}
    offset = len(first)
    if not first.strip():
        fail_cv("invalid_request")
    while separator and offset < len(value):
        match = _PARAMETER.match(value, offset)
        if match is None:
            fail_cv("invalid_request")
        key, item = match.groups()
        key = key.lower()
        if key in parameters:
            fail_cv("invalid_request")
        if item.startswith(b'"'):
            item = item[1:-1].replace(b'\\"', b'"').replace(b"\\\\", b"\\")
        parameters[key] = item
        offset = match.end()
    return first.strip().lower(), parameters


def _text(data: bytes | bytearray) -> str:
    if len(data) > MAX_TEXT_BYTES:
        fail_cv("resource_limit")
    failed = False
    try:
        value = data.decode("utf-8")
        if "\x00" in value:
            raise ValueError
    except Exception:
        failed = True
    if failed:
        fail_cv("invalid_request")
    if not value.strip():
        fail_cv("empty_file")
    return value


def _format(filename: bytes, content_type: bytes | None) -> DocumentFormat:
    if (
        not filename
        or len(filename) > MAX_FILENAME_BYTES
        or any(c < 32 or c == 127 for c in filename)
        or any(c in filename for c in (b"/", b"\\", b":"))
    ):
        fail_cv("invalid_request")
    failed = False
    try:
        filename.decode("utf-8")
    except Exception:
        failed = True
    if failed:
        fail_cv("invalid_request")
    name, separator, extension = filename.rpartition(b".")
    if not name or not separator or content_type is None:
        fail_cv("unsupported_format")
    media_type, parameters = _parameters(content_type)
    if parameters:
        fail_cv("unsupported_format")
    if extension.lower() == b"pdf" and media_type == _PDF_MIME:
        return "pdf"
    if extension.lower() == b"docx" and media_type == _DOCX_MIME:
        return "docx"
    fail_cv("unsupported_format")


def _signature(data: bytearray, format: DocumentFormat) -> None:
    if not data:
        fail_cv("empty_file")
    prefix = b"%PDF-" if format == "pdf" else b"PK\x03\x04"
    if not data.startswith(prefix):
        fail_cv("unsupported_format")


class _Multipart:
    def __init__(self, boundary: bytes) -> None:
        self.boundary = boundary
        self.parts = 0
        self.finished = False
        self.headers: dict[bytes, bytes] = {}
        self.header_field = bytearray()
        self.header_value = bytearray()
        self.header_size = 0
        self.field_name: bytes | None = None
        self.format: DocumentFormat | None = None
        self.body = bytearray()
        self.values: dict[bytes, UploadedDocument | str | SetupConfiguration] = {}
        self.data_size = 0
        self.received_size = 0
        self.tail = b""
        self.end_suffix = b""
        self.parser = MultipartParser(
            boundary,
            callbacks={
                "on_part_begin": self.begin,
                "on_header_field": self.header_name,
                "on_header_value": self.header_data,
                "on_header_end": self.header_end,
                "on_headers_finished": self.headers_end,
                "on_part_data": self.data,
                "on_part_end": self.part_end,
                "on_end": self.end,
            },
            max_size=MAX_REQUEST_BYTES,
            max_header_count=MAX_HEADERS,
            max_header_size=MAX_HEADER_BYTES,
        )
        # Own a silent logger; the library may otherwise log malformed input.
        self.parser.logger = logging.Logger("cv.multipart", level=logging.CRITICAL + 1)

    def begin(self) -> None:
        self.parts += 1
        if self.parts > MAX_PARTS:
            fail_cv("resource_limit")
        self.headers.clear()
        self.header_size = 0
        self.field_name = None
        self.format = None
        self.body.clear()

    def _header_piece(self, target: bytearray, data: bytes, start: int, end: int) -> None:
        self.header_size += end - start
        if self.header_size > MAX_HEADER_BYTES:
            fail_cv("resource_limit")
        target.extend(memoryview(data)[start:end])

    def header_name(self, data: bytes, start: int, end: int) -> None:
        self._header_piece(self.header_field, data, start, end)

    def header_data(self, data: bytes, start: int, end: int) -> None:
        self._header_piece(self.header_value, data, start, end)

    def header_end(self) -> None:
        self.header_size += 4
        name = bytes(self.header_field).lower()
        if (
            self.header_size > MAX_HEADER_BYTES
            or len(self.headers) >= MAX_HEADERS
            or name in self.headers
            or name not in {b"content-disposition", b"content-type"}
        ):
            fail_cv("invalid_request")
        self.headers[name] = bytes(self.header_value)
        self.header_field.clear()
        self.header_value.clear()

    def headers_end(self) -> None:
        disposition, parameters = _parameters(self.headers.get(b"content-disposition", b""))
        if disposition != b"form-data" or parameters.keys() - {b"name", b"filename"}:
            fail_cv("invalid_request")
        name = parameters.get(b"name")
        if name not in _FIELD_NAMES or name in self.values:
            fail_cv("invalid_request")
        if name in {b"personalStatementText", b"configuration"}:
            if b"filename" in parameters or (
                name == b"personalStatementText" and b"personalStatement" in self.values
            ):
                fail_cv("invalid_request")
            content_type = self.headers.get(b"content-type")
            if content_type is not None:
                media_type, options = _parameters(content_type)
                expected = b"application/json" if name == b"configuration" else b"text/plain"
                if media_type != expected or options not in ({}, {b"charset": b"utf-8"}):
                    fail_cv("unsupported_format")
        else:
            if name == b"personalStatement" and b"personalStatementText" in self.values:
                fail_cv("invalid_request")
            self.format = _format(
                parameters.get(b"filename", b""), self.headers.get(b"content-type")
            )
        self.field_name = name

    def data(self, data: bytes, start: int, end: int) -> None:
        if self.field_name is None:
            fail_cv("invalid_request")
        size = end - start
        limit = MAX_FILE_BYTES if self.format is not None else MAX_TEXT_BYTES
        if len(self.body) + size > limit:
            fail_cv("file_too_large" if self.format is not None else "resource_limit")
        self.body.extend(memoryview(data)[start:end])
        self.data_size += size

    def part_end(self) -> None:
        if self.field_name is None:
            fail_cv("invalid_request")
        if self.format is None:
            value: UploadedDocument | str | SetupConfiguration = (
                _configuration(self.body)
                if self.field_name == b"configuration"
                else _text(self.body)
            )
        else:
            _signature(self.body, self.format)
            value = UploadedDocument(bytes(self.body), self.format)
        self.values[self.field_name] = value
        self.body.clear()
        self.field_name = None

    def end(self) -> None:
        self.finished = True

    def write(self, data: bytes) -> None:
        was_finished = self.finished
        window = self.tail + data
        self.received_size += len(data)
        self.parser.write(data)
        if was_finished:
            suffix = data
        elif self.finished:
            delimiter = (b"\r\n" if self.parts else b"") + b"--" + self.boundary + b"--"
            position = window.find(delimiter)
            if position < 0:
                fail_cv("invalid_request")
            suffix = window[position + len(delimiter) :]
        else:
            suffix = b""
        if was_finished or self.finished:
            self.end_suffix += suffix
            if self.end_suffix not in {b"", b"\r", b"\r\n"}:
                fail_cv("invalid_request")
        if self.received_size - self.data_size > MAX_FRAMING_BYTES:
            fail_cv("resource_limit")
        self.tail = window[-(len(self.boundary) + 7) :]

    def finish(self) -> IngestedDocuments:
        self.parser.finalize()
        if not self.finished or self.field_name is not None or self.end_suffix == b"\r":
            fail_cv("invalid_request")
        cv = self.values.get(b"cv")
        statement = self.values.get(b"personalStatement")
        text = self.values.get(b"personalStatementText")
        configuration = self.values.get(b"configuration")
        assert cv is None or isinstance(cv, UploadedDocument)
        assert statement is None or isinstance(statement, UploadedDocument)
        assert text is None or isinstance(text, str)
        assert configuration is None or isinstance(configuration, SetupConfiguration)
        return IngestedDocuments(cv, statement, text, configuration)

    def clear(self) -> None:
        self.body.clear()
        self.header_field.clear()
        self.header_value.clear()
        self.headers.clear()
        self.values.clear()
        self.tail = self.end_suffix = b""
        self.field_name = None
        self.parser.callbacks = {}


def _request_headers(request: Request) -> tuple[bytes, dict[bytes, bytes], int | None]:
    headers = request.scope.get("headers", [])
    if (
        len(headers) > 64
        or sum(len(key) + len(value) for key, value in headers) > 2 * MAX_HEADER_BYTES
    ):
        fail_cv("resource_limit")
    content_types = request.headers.getlist("content-type")
    lengths = request.headers.getlist("content-length")
    encodings = request.headers.getlist("content-encoding")
    if len(content_types) != 1 or len(lengths) > 1 or encodings:
        fail_cv("invalid_request")
    media_type, parameters = _parameters(content_types[0].encode("latin-1"))
    length: int | None = None
    if lengths:
        if not re.fullmatch(r"[0-9]{1,20}", lengths[0]):
            fail_cv("invalid_request")
        length = int(lengths[0])
        if length > MAX_REQUEST_BYTES:
            fail_cv("resource_limit")
    return media_type, parameters, length


async def _receive(request: Request, write: Callable[[bytes], None], maximum: int) -> int:
    received = 0
    for _frame in range(MAX_FRAMES):
        message = await request.receive()
        if message["type"] != "http.request":
            fail_cv("invalid_request")
        data = message.get("body", b"")
        more = message.get("more_body", False)
        if type(data) is not bytes or type(more) is not bool:
            fail_cv("invalid_request")
        if received + len(data) > maximum:
            fail_cv("resource_limit")
        received += len(data)
        for start in range(0, len(data), _READ_PIECE_BYTES):
            write(data[start : start + _READ_PIECE_BYTES])
        if not more:
            return received
    fail_cv("resource_limit")


def _json(data: bytearray) -> IngestedDocuments:
    # One text field and one bounded setup object; reject expansion before decoding.
    quoted = escaped = False
    depth = colons = framing = 0
    for character in data:
        if quoted:
            if escaped:
                escaped = False
            elif character == 92:
                escaped = True
            elif character == 34:
                quoted = False
        else:
            framing += 1
            if framing > MAX_FRAMING_BYTES:
                fail_cv("resource_limit")
            if character == 34:
                quoted = True
            elif character in (123, 91):
                depth += 1
                if depth > 3:
                    fail_cv("invalid_request")
            elif character in (125, 93):
                depth -= 1
            elif character == 58:
                colons += 1
                if colons > 16:
                    fail_cv("invalid_request")

    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                fail_cv("invalid_request")
            result[key] = value
        return result

    value = json.loads(data, object_pairs_hook=unique)
    if not isinstance(value, dict) or value.keys() - {"personalStatementText", "configuration"}:
        fail_cv("invalid_request")
    text = value.get("personalStatementText")
    if "personalStatementText" in value and type(text) is not str:
        fail_cv("invalid_request")
    configuration = _configuration(value["configuration"]) if "configuration" in value else None
    return IngestedDocuments(
        personal_statement_text=_text(text.encode("utf-8")) if isinstance(text, str) else None,
        configuration=configuration,
    )


async def read_documents(request: Request) -> IngestedDocuments:
    """Authenticate before calling. Consume raw ASGI frames without body caching."""
    multipart: _Multipart | None = None
    raw = bytearray()
    failure = "invalid_request"
    try:
        media_type, parameters, length = _request_headers(request)
        if media_type == b"multipart/form-data":
            boundary = parameters.get(b"boundary", b"")
            if parameters.keys() != {b"boundary"} or _BOUNDARY.fullmatch(boundary) is None:
                fail_cv("invalid_request")
            multipart = _Multipart(boundary)
            write: Callable[[bytes], None] = multipart.write
            maximum = MAX_REQUEST_BYTES
        elif media_type == b"application/json" and parameters in ({}, {b"charset": b"utf-8"}):
            write = raw.extend
            maximum = 6 * MAX_TEXT_BYTES + MAX_FRAMING_BYTES
        else:
            fail_cv("unsupported_format")
        if length is not None and length > maximum:
            fail_cv("resource_limit")
        async with asyncio.timeout(INGEST_TIMEOUT_SECONDS):
            received = await _receive(request, write, maximum)
        if length is not None and length != received:
            fail_cv("invalid_request")
        return multipart.finish() if multipart is not None else _json(raw)
    except CvError as error:
        failure = error.code
    except TimeoutError:
        failure = "resource_limit"
    except Exception:
        pass
    finally:
        raw.clear()
        if multipart is not None:
            multipart.clear()
    fail_cv(failure)
