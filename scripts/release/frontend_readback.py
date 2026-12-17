"""Verify anonymously served UI files against an independently verified distribution."""

from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from matchwise_web.spa import _MEDIA_TYPES, _PUBLIC_PAGES, _Frontend

from .common import ReleaseError
from .public_synthetic import _ORIGIN


def _routes(dist: Path) -> dict[str, tuple[Path, str]]:
    # Match the server's allowlist. Never turn arbitrary filenames or links into requests.
    pages = dist / "public-site"
    assets = dist / "assets"
    if (
        dist.is_symlink()
        or pages.is_symlink()
        or assets.is_symlink()
        or {p.name for p in dist.iterdir()}
        != {"index.html", "favicon.svg", "public-site", "assets"}
        or {p.name for p in pages.iterdir()} != {name for name, _ in _PUBLIC_PAGES.values()}
    ):
        raise ReleaseError("invalid_frontend_distribution")

    # The packaged server serves public-site/favicon.svg at /favicon.svg.
    frontend = _Frontend(dist)
    index = frontend._index_file()
    if index is None or frontend._favicon_file() is None:
        raise ReleaseError("invalid_frontend_distribution")
    routes = {"/sign-in": (index, "text/html")}
    for route, (name, media_type) in _PUBLIC_PAGES.items():
        path = pages / name
        if path.is_symlink() or not path.is_file():
            raise ReleaseError("invalid_frontend_distribution")
        routes[route] = (path, media_type)
    # Include lazy chunks, model and worker files absent from the HTML entry point.
    for path in sorted(assets.iterdir()):
        if frontend._asset_file(path.name) is None:
            raise ReleaseError("invalid_frontend_distribution")
        routes[f"/assets/{path.name}"] = (path, _MEDIA_TYPES[path.suffix])
    return routes


def _check_file(host: str, route: str, path: Path, media_type: str) -> None:
    connection = HTTPSConnection(host, timeout=10)
    try:
        headers = {"Cache-Control": "no-cache", "Accept-Encoding": "identity"}
        connection.request("GET", route, headers=headers)
        with connection.getresponse() as response, path.open("rb") as expected:
            size = path.stat().st_size
            if (
                response.status != 200
                or not size
                or response.getheader("Content-Length") not in (None, str(size))
                or response.getheader("Content-Encoding") not in (None, "identity")
                or response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                != media_type
            ):
                raise ReleaseError("frontend_response_unverified")
            while block := expected.read(65536):
                if response.read(len(block)) != block:
                    raise ReleaseError("frontend_content_mismatch")
            if response.read(1):
                raise ReleaseError("frontend_content_mismatch")
    finally:
        connection.close()


def check_frontend(origin: str, dist: Path) -> None:
    """Check the UI independently of the API revision, without tokens or redirects."""
    if (
        not _ORIGIN.fullmatch(origin)
        or len(origin) > len("https://") + 253
        or origin.endswith((".localhost", ".local", ".internal"))
    ):
        raise ReleaseError("invalid_origin")
    try:
        for route, (path, media_type) in _routes(dist).items():
            _check_file(origin.removeprefix("https://"), route, path, media_type)
    except (OSError, HTTPException, ValueError):
        raise ReleaseError("frontend_readback_failed") from None
