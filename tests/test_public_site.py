"""Check the standalone build, including the no-destination default."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from scripts.build_public_site import build, notice_html

PUBLIC = "https://www.example.test"
APP = "https://pilot.example.test"
PAGES = {"index.html", "privacy.html"}
ASSETS = {"site.css", "practice.svg", "favicon.svg"}
FORBIDDEN = "script iframe object embed form input button textarea audio video base source".split()


class Page(HTMLParser):
    def __init__(self, file: Path) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.links: dict[str, list[str]] = {}
        self.notice: list[str] = []
        self.in_article = False
        self.feed(file.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {key: value or "" for key, value in attrs}
        assert tag not in FORBIDDEN
        assert not any(key.startswith("on") or key in {"ping", "srcset"} for key in attr)
        if tag == "meta":
            name = attr.get("name", attr.get("http-equiv", "")).lower()
            assert name != "refresh"
            self.meta[name] = attr.get("content", "")
        if tag == "article":
            self.in_article = True
        if tag == "a":
            if attr["href"] == APP:
                assert attr.get("target") == "_top"
            self.links.setdefault(attr["href"], []).append(attr.get("rel", ""))
        elif "href" in attr:
            assert tag == "link" and attr["href"] in ASSETS
        if "src" in attr:
            assert tag == "img" and attr["src"] in ASSETS

    def handle_endtag(self, tag: str) -> None:
        if tag == "article":
            self.in_article = False

    def handle_data(self, data: str) -> None:
        if self.in_article:
            self.notice.extend(data.split())


@pytest.mark.parametrize("configured", [False, True])
def test_public_build_is_isolated(tmp_path: Path, configured: bool) -> None:
    out = tmp_path / "site"
    build(out, public_origin=PUBLIC if configured else None, app_origin=APP if configured else None)
    assert {file.name for file in out.iterdir()} == PAGES | ASSETS
    for file in out.iterdir():
        assert file.is_file() and not file.is_symlink()
        if file.name in ASSETS:
            assert not re.search(
                r"@import|(?:url\(|\bhref\s*=)\s*['\"]?[^#\s'\"]|<script|<foreignObject|\bon\w+\s*=",
                file.read_text(encoding="utf-8"),
                re.I,
            )
            continue
        page = Page(file)
        assert page.meta["referrer"] == "no-referrer"
        assert "default-src 'none'" in page.meta["content-security-policy"]
        rel = page.links.pop(APP, [])
        if configured and file.name == "index.html":
            assert len(rel) == 1 and {"noreferrer", "noopener"} <= set(rel[0].split())
            assert "Open ShortCoat" in file.read_text(encoding="utf-8")
        else:
            assert not rel
        destinations = {url.partition("#")[0] for url in page.links}
        assert destinations <= PAGES | {""}
        assert PAGES - {file.name} <= destinations


def test_notice_matches_approved_words(tmp_path: Path) -> None:
    out = tmp_path / "site"
    build(out)
    source = Path(__file__).resolve().parents[1] / "docs" / "PRIVACY_NOTICE.md"
    text = source.read_text(encoding="utf-8").split("<!-- notice:start -->")[1]
    marked = text.split("<!-- notice:end -->")[0]
    expected = re.sub(r"^- |\*\*", "", marked, flags=re.MULTILINE).split()
    if Page(out / "privacy.html").notice != expected:
        pytest.fail("Public notice differs from the approved text")


def test_notice_requires_one_complete_marked_block_and_escapes_markup() -> None:
    block = "<!-- notice:start -->**Title**\n- <img>\n☐ Confirm<!-- notice:end -->"
    assert "&lt;img&gt;" in notice_html(block)
    for malformed in ("", block * 2, block.replace("☐", "")):
        with pytest.raises(ValueError):
            notice_html(malformed)


BAD_HOSTS = [
    "localhost",
    "a.localhost",
    "x.local",
    "host.internal",
    "127.0.0.1",
    "[::1]",
    "pilot",
    "a..test",
    "student@pilot.example.test",
    "xn--a.example.test",
    "pilot.xn--a.example.test",
    "a" * 64 + ".test",
    "a." * 126 + "test",
    'invalid.test" onclick="bad',
]
SUFFIXES = [":443", "/", "/sign-in", "?from=home", "#token", "\n", ".", "\\@other.test"]


@pytest.mark.parametrize(
    "unsafe",
    [None, "", "http://pilot.example.test", "//pilot.example.test", "javascript:void(0)"]
    + ["https://" + host for host in BAD_HOSTS]
    + [APP + suffix for suffix in SUFFIXES],
)
def test_rejects_invalid_origin_in_either_position(tmp_path: Path, unsafe: str | None) -> None:
    for public, app in ((PUBLIC, unsafe), (unsafe, APP)):
        with pytest.raises(ValueError) as error:
            build(tmp_path / "site", public_origin=public, app_origin=app)
        if unsafe:
            assert unsafe not in str(error.value)
        assert not (tmp_path / "site").exists()


def test_rejects_shared_origin_and_reused_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build(tmp_path / "site", public_origin=APP, app_origin=APP)
    assert not (tmp_path / "site").exists()
    with pytest.raises(FileExistsError):
        build(tmp_path)
    assert not list(tmp_path.iterdir())
