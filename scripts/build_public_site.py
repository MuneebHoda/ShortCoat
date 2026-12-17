"""Build only the two public pages and their inert, explicitly listed assets."""

import argparse
import re
from html import escape
from itertools import groupby
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "public-site"
# Deliberately accept only canonical DNS origins, not arbitrary URLs.
LABEL = r"(?!xn--)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
ORIGIN = re.compile(rf"https://(?:{LABEL}\.)+[a-z]{{2,63}}")


def entry_link(public_origin: str | None, app_origin: str | None) -> str:
    if public_origin is None and app_origin is None:
        return '<p class="pending">Pilot sign-in is not available here yet.</p>'
    for origin in (public_origin, app_origin):
        if (
            not origin
            or len(origin) > len("https://") + 253
            or not ORIGIN.fullmatch(origin)
            or origin.endswith((".localhost", ".local", ".internal"))
        ):
            raise ValueError("Provide both origins as bare HTTPS DNS origins or omit both")
    if public_origin == app_origin:
        raise ValueError("The public site and application must use different origins")
    return (
        f'<a class="button" href="{app_origin}" target="_top" rel="noreferrer noopener">'
        'Open ShortCoat <span aria-hidden="true">↗</span></a>'
    )


def notice_html(source: str) -> str:
    """Render only the approved block, with no Markdown links or active controls."""
    start, end = "<!-- notice:start -->", "<!-- notice:end -->"
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError("Expected one marked privacy notice")
    notice, marker, _ = source.partition(start)[2].partition(end)
    lines = notice.strip().splitlines()
    if not marker or not lines or not lines[0].startswith("**") or not lines[-1].startswith("☐ "):
        raise ValueError("Incomplete privacy notice")

    blocks: list[str] = []
    for bullets, group in groupby(lines, key=lambda line: line.startswith("- ")):
        if bullets:
            items = "".join(f"<li>{escape(line[2:])}</li>" for line in group)
            blocks.append(f"<ul>{items}</ul>")
            continue
        for line in group:
            if line.startswith("**") and line.endswith("**"):
                tag = "h2" if blocks else "h1"
                blocks.append(f"<{tag}>{escape(line[2:-2])}</{tag}>")
            elif line:
                blocks.append(f"<p>{escape(line)}</p>")
    return "\n".join(blocks)


def build(output: Path, *, public_origin: str | None = None, app_origin: str | None = None) -> None:
    link = entry_link(public_origin, app_origin)
    notice = notice_html((ROOT / "docs/PRIVACY_NOTICE.md").read_text(encoding="utf-8"))
    layout = Template((SITE / "page.html").read_text(encoding="utf-8"))
    home = Template((SITE / "home.html").read_text(encoding="utf-8")).substitute(entry=link)
    privacy = Template((SITE / "privacy.html").read_text(encoding="utf-8")).substitute(
        notice=notice
    )
    files = {
        "index.html": layout.substitute(title="Residency interview practice", content=home),
        "privacy.html": layout.substitute(title="Privacy notice", content=privacy),
        "site.css": (SITE / "site.css").read_text(encoding="utf-8"),
        "practice.svg": (SITE / "practice.svg").read_text(encoding="utf-8"),
        "favicon.svg": (ROOT / "client/public/favicon.svg").read_text(encoding="utf-8"),
    }
    # Never mix an old build, application assets or a directory symlink into this output.
    output.mkdir()
    for name, content in files.items():
        (output / name).write_text(content, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("output", type=Path, help="New directory under an existing parent")
    parser.add_argument("--public-origin", help="Reviewed public site origin")
    parser.add_argument("--app-origin", help="Verified protected interview origin")
    args = parser.parse_args()
    try:
        build(args.output, public_origin=args.public_origin, app_origin=args.app_origin)
    except (ValueError, FileExistsError) as error:
        parser.error(str(error))
