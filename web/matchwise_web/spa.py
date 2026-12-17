"""Serve only reviewed application routes and production-built public assets."""

import re
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from . import _revision

CLIENT_ROUTES = (
    "/",
    "/sign-in",
    "/privacy",
    "/setup",
    "/setup/documents",
    "/setup/cv-review",
    "/setup/device-check",
    "/interview",
    "/report",
    "/coming-soon",
    "/error",
    "/admin",
)

_MEDIA_TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    # Self-hosted MediaPipe runtime and face model for local camera feedback (#42).
    ".wasm": "application/wasm",
    ".task": "application/octet-stream",
}
_ASSET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*-[A-Za-z0-9_-]{8,}\.[a-z0-9]+")
# Build workers that compile WebAssembly: the PDF renderer (#97) and the local
# camera analysis (#42). Only they may receive the worker-only WASM permission.
_WASM_WORKER_NAME = re.compile(r"(?:pdf|camera)\.worker-[A-Za-z0-9_-]{8,}\.js")

_PUBLIC_PAGES = {
    "/": ("index.html", "text/html"),
    "/privacy.html": ("privacy.html", "text/html"),
    "/site.css": ("site.css", "text/css"),
    "/practice.svg": ("practice.svg", "image/svg+xml"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}
_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; img-src 'self'; style-src 'self'; base-uri 'none'; "
        "form-action 'none'; connect-src 'none'; frame-ancestors 'none'"
    ),
    "Permissions-Policy": (
        "camera=(), microphone=(), display-capture=(), geolocation=(), payment=(), usb=()"
    ),
}


class _BuildReferences(HTMLParser):
    """Recognize Vite's external entry point, never a source-tree index."""

    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[str] = []
        self.references: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "script":
            source = values.get("src") or ""
            self.scripts.append(source)
            self.references.append(source)
        elif tag == "link":
            self.references.append(values.get("href") or "")


class _Frontend:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _root_available(self) -> bool:
        return self.root.is_dir() and not self.root.is_symlink()

    def public_page(self, name: str, media_type: str) -> Callable[[], Response]:
        # Bind reviewed names at registration. No request value selects a file.
        directory = self.root / "public-site"
        path = directory / name

        def serve() -> Response:
            if (
                not self._root_available()
                or directory.is_symlink()
                or path.is_symlink()
                or not path.is_file()
            ):
                return Response(status_code=503, headers=_PAGE_HEADERS)
            return FileResponse(path, media_type=media_type, headers=_PAGE_HEADERS)

        return serve

    def _asset_file(self, name: str) -> Path | None:
        # Flat, hashed build outputs only: no source maps, dotfiles or subdirectories.
        if not _ASSET_NAME.fullmatch(name) or Path(name).suffix not in _MEDIA_TYPES:
            return None
        assets = self.root / "assets"
        candidate = assets / name
        if (
            not self._root_available()
            or not assets.is_dir()
            or assets.is_symlink()
            or candidate.is_symlink()
            or not candidate.is_file()
        ):
            return None
        return candidate

    def _favicon_file(self) -> Path | None:
        candidate = self.root / "favicon.svg"
        if self._root_available() and candidate.is_file() and not candidate.is_symlink():
            return candidate
        return None

    def _index_file(self) -> Path | None:
        candidate = self.root / "index.html"
        if not self._root_available() or candidate.is_symlink() or not candidate.is_file():
            return None
        try:
            parser = _BuildReferences()
            parser.feed(candidate.read_text(encoding="utf-8"))
            parser.close()
        except (OSError, UnicodeError, ValueError):
            return None
        if not parser.scripts:
            return None
        for reference in parser.references:
            if reference == "/favicon.svg" and self._favicon_file() is not None:
                continue
            if not reference.startswith("/assets/"):
                return None
            if self._asset_file(reference.removeprefix("/assets/")) is None:
                return None
        if any(not source.endswith(".js") for source in parser.scripts):
            return None
        return candidate

    def index(self) -> Response:
        index = self._index_file()
        if index is None:
            return JSONResponse(
                status_code=503,
                content={"detail": "Frontend build unavailable. Build the client application."},
                headers={"Cache-Control": "no-store"},
            )
        return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})

    def asset(self, filename: str, request: Request) -> Response:
        asset = self._asset_file(filename)
        if asset is None:
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        # Only a validated, existing, immutable build asset can receive the
        # worker-only WASM permission. Neither URLs alone nor request headers
        # can select a relaxed policy for pages, missing files or API responses.
        if _WASM_WORKER_NAME.fullmatch(filename):
            request.scope["shortcoat.wasm_worker"] = True
        return FileResponse(
            asset,
            media_type=_MEDIA_TYPES[asset.suffix],
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    def favicon(self) -> Response:
        favicon = self._favicon_file()
        if favicon is None:
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        return FileResponse(favicon, media_type="image/svg+xml")


def add_frontend_routes(application: FastAPI, root: Path) -> None:
    """Register explicit UI routes; API/internal misses retain normal JSON errors."""
    frontend = _Frontend(root)
    # A stamped wheel must never fall back to the interactive shell at the public root.
    # Local Vite-only builds retain their interactive development landing page.
    directory = root / "public-site"
    packaged = _revision.GIT_SHA is not None or directory.exists() or directory.is_symlink()
    if packaged:
        for route, (name, media_type) in _PUBLIC_PAGES.items():
            application.add_api_route(
                route,
                frontend.public_page(name, media_type),
                methods=["GET", "HEAD"],
                include_in_schema=False,
            )
    for route in CLIENT_ROUTES:
        if packaged and route == "/":
            continue
        application.add_api_route(
            route, frontend.index, methods=["GET", "HEAD"], include_in_schema=False
        )
    application.add_api_route(
        "/assets/{filename:path}",
        frontend.asset,
        methods=["GET", "HEAD"],
        include_in_schema=False,
    )
    if not packaged:
        application.add_api_route(
            "/favicon.svg", frontend.favicon, methods=["GET", "HEAD"], include_in_schema=False
        )
