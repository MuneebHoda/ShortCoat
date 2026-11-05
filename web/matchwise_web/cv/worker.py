"""One extraction per process; document bytes travel only through bounded pipes."""

import json
import logging
import os
import resource
import sys

from .docx import extract_docx
from .errors import CvError, fail_cv
from .limits import (
    MAX_FILE_BYTES,
    WORKER_ADDRESS_BYTES,
    WORKER_CPU_SECONDS,
    WORKER_GROWTH_BYTES,
)
from .parser import MAX_RESULT_BYTES, _darwin_memory
from .pdf import extract_pdf


def _audit(event: str, args: tuple[object, ...]) -> None:
    if event == "open":
        flags = args[2] if len(args) > 2 else 0
        if isinstance(flags, int) and flags & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        ):
            fail_cv("unsafe_document")
    if event in {
        "socket.__new__",
        "subprocess.Popen",
        "os.system",
        "os.posix_spawn",
        "os.fork",
        "os.remove",
        "os.rename",
        "os.mkdir",
        "os.rmdir",
        "os.symlink",
        "os.link",
        "os.truncate",
        "os.chmod",
        "os.chown",
    }:
        fail_cv("unsafe_document")


def _limits() -> None:
    maximum = WORKER_ADDRESS_BYTES
    if sys.platform == "darwin":
        virtual, _resident = _darwin_memory(os.getpid())
        maximum = virtual + WORKER_GROWTH_BYTES
    elif not sys.platform.startswith("linux"):
        fail_cv("unavailable")
    resource.setrlimit(resource.RLIMIT_AS, (maximum, maximum))
    resource.setrlimit(resource.RLIMIT_CPU, (WORKER_CPU_SECONDS, WORKER_CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def main() -> None:
    logging.disable(logging.CRITICAL)
    result: dict[str, object]
    try:
        _limits()
        sys.addaudithook(_audit)
        if len(sys.argv) != 2 or sys.argv[1] not in {"pdf", "docx"}:
            fail_cv("unsupported_format")
        data = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
        if not data:
            fail_cv("empty_file")
        if len(data) > MAX_FILE_BYTES:
            fail_cv("file_too_large")
        extraction = extract_pdf(data) if sys.argv[1] == "pdf" else extract_docx(data)
        result = {
            "format": extraction.format,
            "text": extraction.text,
            "page_count": extraction.page_count,
            "outcome": extraction.outcome,
        }
        del data, extraction
    except CvError as error:
        result = {"error": error.code}
    except MemoryError:
        result = {"error": "resource_limit"}
    except Exception:
        result = {"error": "malformed_document"}
    output = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(output) > MAX_RESULT_BYTES:
        output = b'{"error":"resource_limit"}'
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
