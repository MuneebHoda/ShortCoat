"""Static-serving boundaries use disposable, synthetic build outputs only."""

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from matchwise_core.instructions import PublicSpecialty
from matchwise_web import _revision, main
from matchwise_web.spa import CLIENT_ROUTES

from scripts.build_public_site import build_for_app

MOCK_ENV = {"MOCK_MODE": "true", "APP_ENV": "development", "AVATAR_MODE": "none"}
PRIVATE = "SYNTHETIC_REPOSITORY_CONTENT_CANARY"
SCRIPT = "index-AbCd1234.js"
STYLE = "index-EfGh5678.css"
INDEX = (
    '<!doctype html><html><head><link rel="icon" href="/favicon.svg">'
    f'<link rel="stylesheet" href="/assets/{STYLE}"></head>'
    '<body><div id="root"></div>'
    f'<script type="module" src="/assets/{SCRIPT}"></script></body></html>'
)


@pytest.fixture
def frontend_build(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_text(INDEX, encoding="utf-8")
    (root / "favicon.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    (assets / SCRIPT).write_text('document.title = "Synthetic preview";', encoding="utf-8")
    (assets / STYLE).write_text("body { color: #123; }", encoding="utf-8")
    return root


@pytest.fixture
def client(frontend_build: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    # No faculty pack content is required to exercise static-serving behavior.
    monkeypatch.setattr(
        main,
        "load_instruction_sets",
        lambda *args, **kwargs: SimpleNamespace(
            public_specialties=(
                PublicSpecialty(id="internal-medicine", name="Synthetic Medicine", status="active"),
            )
        ),
    )
    with TestClient(main.create_app(environ=MOCK_ENV, frontend_root=frontend_build)) as value:
        yield value


@pytest.mark.parametrize("path", CLIENT_ROUTES)
def test_direct_navigation_and_reload_serve_the_built_shell(client: TestClient, path: str) -> None:
    for _ in range(2):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/html; charset=utf-8"
        assert response.headers["cache-control"] == "no-cache"
        assert response.text == INDEX
        assert "set-cookie" not in response.headers


def test_head_serves_headers_without_the_document_body(client: TestClient) -> None:
    response = client.head("/setup/cv-review")
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.content == b""


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("worker", ["pdf.worker-AbCd1234.js", "camera.worker-Ef_9-Gh8.js"])
def test_wasm_workers_have_only_the_wasm_policy_exception(
    client: TestClient, frontend_build: Path, method: str, worker: str
) -> None:
    (frontend_build / "assets" / worker).write_text("export {};", encoding="utf-8")
    ordinary = client.get(f"/assets/{SCRIPT}")
    response = client.request(method, f"/assets/{worker}")
    assert response.status_code == 200
    base = ordinary.headers["content-security-policy"]
    assert "'wasm-unsafe-eval'" not in base
    assert response.headers["content-security-policy"] == base.replace(
        "script-src 'self';", "script-src 'self' 'wasm-unsafe-eval';", 1
    )
    assert "'unsafe-eval'" not in response.headers["content-security-policy"]
    for name in (
        "permissions-policy",
        "x-content-type-options",
        "cross-origin-opener-policy",
        "cross-origin-resource-policy",
        "cache-control",
    ):
        assert response.headers[name] == ordinary.headers[name]


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/api/health",
        "/assets/pdf.worker-Missing1.js",
        "/assets/pdf.worker-short.js",
        "/assets/nested/pdf.worker-AbCd1234.js",
        "/assets/index-AbCd1234.js?pdf.worker-AbCd1234.js",
        "/assets/camera.worker-Missing1.js",
        "/assets/camera.worker-AbCd1234.mjs",
        "/assets/xcamera.worker-AbCd1234.js",
        "/assets/vision_wasm_module_internal-AbCd1234.js",
        "/assets/face_landmarker-AbCd1234.task",
    ],
)
def test_worker_policy_cannot_be_selected_by_an_untrusted_request(
    client: TestClient, path: str
) -> None:
    response = client.get(path, headers={"Sec-Fetch-Dest": "worker"})
    assert "'wasm-unsafe-eval'" not in response.headers["content-security-policy"]


@pytest.mark.parametrize(
    ("filename", "media_type"), [(SCRIPT, "text/javascript"), (STYLE, "text/css")]
)
def test_hashed_assets_have_correct_mime_and_cache_headers(
    client: TestClient, filename: str, media_type: str
) -> None:
    response = client.get(f"/assets/{filename}")
    assert response.status_code == 200
    assert response.headers["content-type"] == f"{media_type}; charset=utf-8"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert "set-cookie" not in response.headers
    head = client.head(f"/assets/{filename}")
    assert head.status_code == 200
    assert head.content == b""


def test_explicit_public_favicon_is_served(client: TestClient) -> None:
    response = client.get("/favicon.svg")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/svg+xml"


@pytest.mark.parametrize("method", ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@pytest.mark.parametrize("path", ["/api", "/api/unknown", "/internal", "/internal/context"])
def test_api_and_internal_misses_are_errors_never_the_spa(
    client: TestClient, method: str, path: str
) -> None:
    response = client.request(method, path)
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    if method != "HEAD":
        assert response.json() == {"detail": "Not Found"}
    assert "<!doctype" not in response.text


@pytest.mark.parametrize("path", ["/api/health", "/api/config"])
def test_existing_api_routes_keep_json_and_wrong_method_behavior(
    client: TestClient, path: str
) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert client.post(path, json={}).status_code == 405


@pytest.mark.parametrize(
    "path",
    [
        "/unknown-client-route",
        "/index.html",
        "/.env",
        "/.env.local",
        "/AGENTS.md",
        "/src/main.tsx",
        "/instruction-sets/core/interviewer.md",
        "/web/matchwise_web/main.py",
        "/assets/.env",
        "/assets/source.tsx",
        f"/assets/{SCRIPT}.map",
        "/assets/index-AbCd1234.html",
        "/assets/missing-AbCd1234.js",
        "/assets/nested/index-AbCd1234.js",
        "/assets/../.env",
        "/assets/%2e%2e/.env",
        "/assets/%252e%252e/.env",
        "/assets/%2e%2e%2f.env",
        "/assets/..%5c.env",
        "/assets/%00index-AbCd1234.js",
        "/%2e%2e/instruction-sets/core/interviewer.md",
        "/api/%2e%2e/setup",
        "/internal/%2e%2e/setup",
    ],
)
def test_sensitive_and_unknown_files_are_not_exposed(
    client: TestClient, frontend_build: Path, path: str
) -> None:
    # Place tempting files both inside and outside dist, not just nonexistent targets.
    (frontend_build / ".env").write_text(PRIVATE)
    (frontend_build.parent / ".env").write_text(PRIVATE)
    (frontend_build / "assets" / f"{SCRIPT}.map").write_text(PRIVATE)
    (frontend_build / "assets" / "source.tsx").write_text(PRIVATE)
    response = client.get(path)
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"detail": "Not Found"}
    assert PRIVATE not in response.text


@pytest.mark.parametrize("missing", ["directory", "index", "script", "stylesheet", "favicon"])
def test_missing_build_is_safe_and_does_not_disable_api(
    client: TestClient,
    frontend_build: Path,
    missing: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    target = {
        "directory": frontend_build,
        "index": frontend_build / "index.html",
        "script": frontend_build / "assets" / SCRIPT,
        "stylesheet": frontend_build / "assets" / STYLE,
        "favicon": frontend_build / "favicon.svg",
    }[missing]
    if target.is_dir():
        target.rename(frontend_build.parent / "unavailable-build")
    else:
        target.unlink()
    response = client.get("/setup/device-check")
    assert response.status_code == 503
    assert response.json() == {
        "detail": "Frontend build unavailable. Build the client application."
    }
    assert response.headers["cache-control"] == "no-store"
    assert str(frontend_build) not in response.text
    assert PRIVATE not in response.text
    assert PRIVATE not in caplog.text
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/config").status_code == 200
    assert client.get("/api/unknown").status_code == 404


@pytest.mark.parametrize(
    "index",
    [
        '<div id="root"></div><script type="module" src="/src/main.tsx"></script>',
        '<script src="https://synthetic.invalid/source.js"></script>',
        '<script src="/assets/../.env"></script>',
        '<script src="/assets/missing-AbCd1234.js"></script>',
        '<script src="/assets/index-EfGh5678.css"></script>',
        "<script>synthetic inline script</script>",
        "<div>No build entry point</div>",
    ],
)
def test_source_or_invalid_build_index_is_not_served(
    client: TestClient, frontend_build: Path, index: str
) -> None:
    (frontend_build / "index.html").write_text(index)
    response = client.get("/")
    assert response.status_code == 503
    assert index not in response.text


def test_non_utf8_index_fails_safely(client: TestClient, frontend_build: Path) -> None:
    (frontend_build / "index.html").write_bytes(b"\xff\xfe")
    assert client.get("/").status_code == 503


@pytest.mark.parametrize("linked", ["root", "index", "assets", "script", "favicon"])
def test_symlinks_cannot_escape_the_build(
    client: TestClient, frontend_build: Path, linked: str
) -> None:
    target = {
        "root": frontend_build,
        "index": frontend_build / "index.html",
        "assets": frontend_build / "assets",
        "script": frontend_build / "assets" / SCRIPT,
        "favicon": frontend_build / "favicon.svg",
    }[linked]
    outside = frontend_build.parent / f"outside-{linked}"
    target.rename(outside)
    target.symlink_to(outside, target_is_directory=outside.is_dir())
    response = client.get("/")
    assert response.status_code == 503
    assert str(outside) not in response.text
    if linked in {"root", "assets", "script"}:
        assert client.get(f"/assets/{SCRIPT}").status_code == 404
    if linked in {"root", "favicon"}:
        assert client.get("/favicon.svg").status_code == 404


def test_nonhashed_public_files_are_not_served(client: TestClient, frontend_build: Path) -> None:
    (frontend_build / "assets" / "source.js").write_text(PRIVATE)
    response = client.get("/assets/source.js")
    assert response.status_code == 404
    assert PRIVATE not in response.text


@pytest.mark.parametrize(
    ("filename", "media_type"),
    [
        ("vision_wasm_module_internal-AbCd1234.wasm", "application/wasm"),
        ("face_landmarker-AbCd1234.task", "application/octet-stream"),
    ],
)
def test_self_hosted_camera_runtime_and_model_are_served_without_a_policy_exception(
    client: TestClient, frontend_build: Path, filename: str, media_type: str
) -> None:
    (frontend_build / "assets" / filename).write_bytes(b"\x00asm\x01\x00\x00\x00")
    response = client.get(f"/assets/{filename}")
    assert response.status_code == 200
    assert response.headers["content-type"] == media_type
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert "'wasm-unsafe-eval'" not in response.headers["content-security-policy"]
    # Unhashed names (for example a CDN-style path) are never served.
    unhashed = filename.split("-")[0] + "." + filename.rsplit(".", 1)[1]
    (frontend_build / "assets" / unhashed).write_bytes(b"\x00")
    assert client.get(f"/assets/{unhashed}").status_code == 404


class TestApplicationPages:
    @pytest.fixture(autouse=True)
    def pages(self, frontend_build: Path) -> Path:
        directory = frontend_build / "public-site"
        build_for_app(directory)
        return directory

    @pytest.mark.parametrize(
        ("path", "mime"),
        [
            ("/", "text/html"),
            ("/privacy.html", "text/html"),
            ("/site.css", "text/css"),
            ("/practice.svg", "image/svg+xml"),
            ("/favicon.svg", "image/svg+xml"),
        ],
    )
    def test_exact_public_file_and_headers(
        self, client: TestClient, pages: Path, path: str, mime: str
    ) -> None:
        expected = (pages / (path[1:] or "index.html")).read_bytes()
        for method in ("GET", "HEAD"):
            response = client.request(
                method, path, params={"filename": "../index.html", "return_to": PRIVATE}
            )
            assert response.status_code == 200
            if response.content != (expected if method == "GET" else b""):
                pytest.fail("Unexpected public file response")
            assert response.headers["content-type"].split(";")[0] == mime
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["referrer-policy"] == "no-referrer"
            assert "set-cookie" not in response.headers
            csp = response.headers["content-security-policy"]
            assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp
            assert "camera=()" in response.headers["permissions-policy"]
            assert "microphone=()" in response.headers["permissions-policy"]
            if b"<script" in response.content.lower():
                pytest.fail("Public page must not include scripts")
        assert client.post(path).status_code == 405

    def test_local_entries_preserve_the_application(self, client: TestClient) -> None:
        home = client.get("/").text
        assert 'href="/sign-in"' in home and 'href="/admin"' in home
        for path in ("/sign-in", "/admin", "/privacy", "/setup", "/interview", "/report"):
            assert client.get(path).text == INDEX
        assert client.get(f"/assets/{SCRIPT}").status_code == 200
        assert client.get("/api/health").json() == {"status": "ok"}
        assert client.get("/api/config").headers["content-type"] == "application/json"

    def test_public_directory_is_not_mounted(self, client: TestClient, pages: Path) -> None:
        (pages / "extra.html").write_text(PRIVATE)
        for path in (
            "/index.html",
            "/extra.html",
            "/public-site/index.html",
            "/public-site/extra.html",
            "/public-site/%2e%2e/index.html",
            "/assets/%2e%2e/public-site/extra.html",
        ):
            response = client.get(path)
            assert response.status_code == 404
            assert PRIVATE not in response.text

    @pytest.mark.parametrize("target", ["index.html", "privacy.html", "favicon.svg", "."])
    def test_missing_or_linked_page_never_falls_back(
        self, client: TestClient, pages: Path, target: str
    ) -> None:
        path = "/" if target in {"index.html", "."} else f"/{target}"
        file = pages / target
        outside = pages.parent.parent / "displaced"
        file.rename(outside)
        for linked in (False, True):
            if linked:
                file.symlink_to(outside, target_is_directory=outside.is_dir())
            response = client.get(path)
            assert response.status_code == 503
            if INDEX in response.text or str(outside) in response.text:
                pytest.fail("Public file error leaked the shell or a filesystem path")
            assert client.get("/sign-in").text == INDEX


def test_stamped_build_requires_public_pages(
    frontend_build: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_revision, "GIT_SHA", "a" * 40)
    with TestClient(main.create_app(environ=MOCK_ENV, frontend_root=frontend_build)) as client:
        assert client.get("/").status_code == 503
        assert client.get("/privacy.html").status_code == 503
        assert client.get("/sign-in").text == INDEX
