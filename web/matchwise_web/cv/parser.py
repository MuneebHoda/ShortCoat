"""Bounded, pipe-only ownership of a disposable document extraction process."""

import asyncio
import ctypes
import json
import sys
from dataclasses import dataclass
from typing import Literal

from .errors import CvError, fail_cv
from .limits import (
    MAX_FILE_BYTES,
    MAX_PDF_PAGES,
    MAX_TEXT_BYTES,
    WORKER_RSS_BYTES,
    WORKER_TIMEOUT_SECONDS,
)

DocumentFormat = Literal["pdf", "docx"]
ExtractionOutcome = Literal["text", "insufficient_text"]
MAX_RESULT_BYTES = MAX_TEXT_BYTES * 6 + 1024


@dataclass(frozen=True, slots=True, repr=False)
class Extraction:
    format: DocumentFormat
    text: str
    page_count: int | None
    outcome: ExtractionOutcome


class _TaskInfo(ctypes.Structure):
    # Apple's public proc_taskinfo ABI: virtual/resident, four counters, twelve ints.
    _fields_ = [
        (name, ctypes.c_uint64) for name in ("virtual", "resident", "u", "s", "tu", "ts")
    ] + [(f"counter{index}", ctypes.c_int32) for index in range(12)]


def _darwin_memory(pid: int) -> tuple[int, int]:
    library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    query = library.proc_pidinfo
    query.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    query.restype = ctypes.c_int
    info = _TaskInfo()
    size = query(pid, 4, 0, ctypes.byref(info), ctypes.sizeof(info))
    if size != ctypes.sizeof(info):
        fail_cv("resource_limit")
    return info.virtual, info.resident


def _command(format: DocumentFormat) -> tuple[str, ...]:
    return (sys.executable, "-I", "-B", "-m", "matchwise_web.cv.worker", format)


async def _read_result(stream: asyncio.StreamReader) -> bytes:
    data = bytearray()
    while chunk := await stream.read(65536):
        if len(data) + len(chunk) > MAX_RESULT_BYTES:
            fail_cv("resource_limit")
        data.extend(chunk)
    return bytes(data)


async def _monitor(process: asyncio.subprocess.Process) -> None:
    if sys.platform != "darwin":
        await process.wait()
        return
    while process.returncode is None:
        try:
            _virtual, resident = _darwin_memory(process.pid)
        except CvError:
            # A process can exit between the returncode check and the native query.
            try:
                await asyncio.wait_for(asyncio.shield(process.wait()), timeout=0.02)
                return
            except TimeoutError:
                fail_cv("resource_limit")
        if resident > WORKER_RSS_BYTES:
            fail_cv("resource_limit")
        await asyncio.sleep(0.005)


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    await process.wait()


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _result(raw: bytes, format: DocumentFormat) -> Extraction:
    failed = False
    error_code: str | None = None
    value: object = None
    try:
        value = json.loads(raw, object_pairs_hook=_unique)
        if type(value) is not dict:
            raise ValueError
        if set(value) == {"error"} and type(value["error"]) is str:
            error_code = value["error"]
        else:
            if set(value) != {"format", "text", "page_count", "outcome"}:
                raise ValueError
            if (
                value["format"] != format
                or type(value["text"]) is not str
                or len(value["text"].encode("utf-8")) > MAX_TEXT_BYTES
                or value["outcome"] not in {"text", "insufficient_text"}
                or (
                    format == "pdf"
                    and (
                        type(value["page_count"]) is not int
                        or not 0 <= value["page_count"] <= MAX_PDF_PAGES
                    )
                )
                or (format == "docx" and value["page_count"] is not None)
            ):
                raise ValueError
            result = Extraction(format, value["text"], value["page_count"], value["outcome"])
    except Exception:
        failed = True
    raw, value = b"", None
    if failed:
        fail_cv("malformed_document")
    if error_code is not None:
        error_code = CvError(error_code).code
        fail_cv(error_code)
    return result


class DocumentParser:
    def __init__(self) -> None:
        self._slots = asyncio.Semaphore(2)

    async def extract(self, data: bytes, format: DocumentFormat) -> Extraction:
        if type(data) is not bytes or type(format) is not str or format not in {"pdf", "docx"}:
            data, format = b"", "pdf"
            fail_cv("unsupported_format")
        if not data:
            fail_cv("empty_file")
        if len(data) > MAX_FILE_BYTES:
            data = b""
            fail_cv("file_too_large")
        process: asyncio.subprocess.Process | None = None
        tasks: list[asyncio.Task[object]] = []
        code = "resource_limit"
        cancelled = False
        result: Extraction | None = None
        output: asyncio.Task[bytes] | None = None
        writer: asyncio.Task[None] | None = None
        monitor: asyncio.Task[None] | None = None
        try:
            async with asyncio.timeout(WORKER_TIMEOUT_SECONDS), self._slots:
                process = await asyncio.create_subprocess_exec(
                    *_command(format),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env={"LANG": "C.UTF-8"},
                    limit=65536,
                )
                if process.stdin is None or process.stdout is None:
                    fail_cv("unavailable")

                async def send() -> None:
                    assert process is not None and process.stdin is not None
                    try:
                        process.stdin.write(data)
                        await process.stdin.drain()
                    finally:
                        process.stdin.close()
                        await process.stdin.wait_closed()

                output = asyncio.create_task(_read_result(process.stdout))
                writer = asyncio.create_task(send())
                monitor = asyncio.create_task(_monitor(process))
                tasks.extend((output, writer, monitor))
                await asyncio.gather(*tasks)
                if process.returncode != 0:
                    fail_cv("resource_limit")
                result = _result(output.result(), format)
        except asyncio.CancelledError:
            cancelled = True
        except CvError as error:
            code = error.code
        except Exception:
            pass
        finally:
            if process is not None:
                # Killing/joining also closes the last child's private buffer ownership.
                async def close() -> None:
                    assert process is not None
                    try:
                        await _stop(process)
                    finally:
                        for task in tasks:
                            task.cancel()
                        if tasks:
                            await asyncio.gather(*tasks, return_exceptions=True)
                        tasks.clear()

                cleanup = asyncio.create_task(close())
                while not cleanup.done():
                    try:
                        await asyncio.shield(cleanup)
                    except asyncio.CancelledError:
                        cancelled = True
                        continue
                    except Exception:
                        code, result = "resource_limit", None
                        break
                if cleanup.done() and not cleanup.cancelled():
                    if cleanup.exception() is not None:
                        code, result = "resource_limit", None
            data = b""
            output = writer = monitor = process = None
        if cancelled:
            result = None
            raise asyncio.CancelledError from None
        if result is not None:
            return result
        fail_cv(code)
