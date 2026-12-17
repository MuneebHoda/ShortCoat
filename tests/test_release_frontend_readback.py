"""Hosted UI evidence uses local fixtures and a mocked direct TLS connection only."""

from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.release import frontend_readback as ui
from scripts.release.common import ReleaseError

ORIGIN = "https://pilot.example.test"
SCRIPT = "/assets/index-AbCd1234.js"
MODEL = "/assets/model-AbCd1234.task"
PUBLISHED = {
    "/": ("text/html", b"home"),
    "/privacy.html": ("text/html", b"privacy"),
    "/site.css": ("text/css", b"style"),
    "/practice.svg": ("image/svg+xml", b"illustration"),
    "/favicon.svg": ("image/svg+xml", b"public icon"),
    "/sign-in": ("text/html", f'<script src="{SCRIPT}"></script>'.encode()),
    SCRIPT: ("text/javascript", b"application"),
    MODEL: ("application/octet-stream", b"x" * 140000),
}


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "public-site").mkdir(parents=True)
    (root / "assets").mkdir()
    (root / "favicon.svg").write_bytes(b"shadowed icon")
    for route, (_, data) in PUBLISHED.items():
        if route == "/sign-in":
            path = root / "index.html"
        elif route.startswith("/assets/"):
            path = root / route[1:]
        else:
            path = root / "public-site" / (route[1:] or "index.html")
        path.write_bytes(data)
    return root


def _reply(response: MagicMock, headers: dict[str, str], data: bytes) -> None:
    stream = BytesIO(data)

    def read(amount: int) -> bytes:
        assert 0 < amount <= 65536
        return stream.read(amount)

    response.status = 200
    response.getheader.side_effect = headers.get
    response.read.side_effect = read


@pytest.mark.parametrize("stale", [None, *PUBLISHED])
def test_anonymous_reads_detect_stale_ui_even_with_unchanged_api(
    dist: Path, stale: str | None
) -> None:
    seen: list[str] = []

    def request(method: str, route: str, *, headers: dict[str, str]) -> None:
        assert method == "GET"
        assert headers == {"Cache-Control": "no-cache", "Accept-Encoding": "identity"}
        seen.append(route)
        mime, data = PUBLISHED[route]
        if route == stale:
            data = data[:-1] + b"!"
        metadata = {"Content-Type": mime + "; charset=utf-8", "X-ShortCoat-Revision": "a" * 40}
        _reply(response, metadata, data)

    with patch.object(ui, "HTTPSConnection") as tls:
        connection = tls.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        connection.request.side_effect = request
        if stale:
            with pytest.raises(ReleaseError, match="frontend_content_mismatch"):
                ui.check_frontend(ORIGIN, dist)
        else:
            ui.check_frontend(ORIGIN, dist)
            assert sorted(seen) == sorted(PUBLISHED)
        assert tls.call_count == connection.close.call_count == len(seen)
        for call in tls.call_args_list:
            assert call.args == ("pilot.example.test",)
            assert call.kwargs == {"timeout": 10}


@pytest.mark.parametrize("fault", ["redirect", "length", "type", "encoding", "short", "long", "io"])
def test_rejects_invalid_serving_evidence_without_echo(dist: Path, fault: str) -> None:
    with patch.object(ui, "HTTPSConnection") as tls:
        connection = tls.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        mime, data = PUBLISHED["/sign-in"]
        headers = {"Content-Type": mime, "Content-Length": str(len(data))}
        if fault == "length":
            headers["Content-Length"] = "1"
        elif fault == "type":
            headers["Content-Type"] = "application/json"
        elif fault == "encoding":
            headers["Content-Encoding"] = "gzip"
        elif fault == "short":
            data = data[:-1]
        elif fault == "long":
            data += b"private"
        _reply(response, headers, data)
        if fault == "redirect":
            response.status = 302
            headers["Location"] = "https://private.example.test/"
        if fault == "io":
            connection.request.side_effect = OSError("private")
        with pytest.raises(ReleaseError) as failure:
            ui.check_frontend(ORIGIN, dist)
        assert "private" not in str(failure.value)
        assert tls.call_count == connection.request.call_count == connection.close.call_count == 1


@pytest.mark.parametrize(
    "origin",
    [
        "http://pilot.example.test",
        ORIGIN + "/",
        ORIGIN + ":443",
        ORIGIN + "\n",
        "https://other@pilot.example.test",
        "https://pilot.internal",
        ORIGIN + "?debug",
    ],
)
def test_bad_target_never_connects(dist: Path, origin: str) -> None:
    with patch.object(ui, "HTTPSConnection") as tls, pytest.raises(ReleaseError):
        ui.check_frontend(origin, dist)
    tls.assert_not_called()


@pytest.mark.parametrize(
    "fault",
    [
        "root",
        "assets",
        "public-site",
        "favicon.svg",
        "index.html",
        SCRIPT[1:],
        "public-site/privacy.html",
        "bad_asset",
        "extra",
        "unreachable",
        "missing",
    ],
)
def test_invalid_distribution_never_connects(dist: Path, fault: str) -> None:
    if fault == "bad_asset":
        (dist / "assets/source.map").write_text("private")
    elif fault == "extra":
        (dist / "public-site/extra.html").write_text("private")
    elif fault == "missing":
        (dist / "public-site/privacy.html").unlink()
    elif fault == "unreachable":
        (dist / "index.html").write_text('<script src="//other.example.test/app.js"></script>')
    else:
        path = dist if fault == "root" else dist / fault
        path.symlink_to(path.rename(dist.parent / "original"))
    with patch.object(ui, "HTTPSConnection") as tls, pytest.raises(ReleaseError):
        ui.check_frontend(ORIGIN, dist)
    tls.assert_not_called()
