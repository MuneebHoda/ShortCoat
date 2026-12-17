"""Credential checks shared by the public synthetic launcher and explicit readback."""

import re
from collections.abc import Mapping

from .common import ReleaseError

_LABEL = r"(?!xn--)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_ORIGIN = re.compile(rf"https://(?:{_LABEL}\.)+[a-z]{{2,63}}")


def probe_headers(source: Mapping[str, str], sha: str, origin: str) -> dict[str, str]:
    """Bind the read-only probe credential to one operator-configured host and revision."""
    if (
        not re.fullmatch(r"[0-9a-f]{40}", sha)
        or sha != source.get("SHORTCOAT_PUBLIC_SYNTHETIC_SHA")
        or origin != source.get("PUBLIC_ORIGIN")
        or not _ORIGIN.fullmatch(origin)
        or len(origin) > len("https://") + 253
        or origin.endswith((".localhost", ".local", ".internal"))
    ):
        raise ReleaseError("public_probe_target_invalid")
    token = source.get("SHORTCOAT_HEALTH_TOKEN", "")
    if not re.fullmatch(r"[0-9a-f]{64}", token) or any(
        token == source.get(key)
        for key in (
            "AGENT_SHARED_SECRET",
            "SESSION_SECRET",
            "PILOT_CODE_SECRET",
            "EMAIL_HASH_SECRET",
            "LIVEKIT_API_SECRET",
            "ANTHROPIC_API_KEY",
        )
    ):
        raise ReleaseError("public_probe_credential_invalid")
    return {
        "Host": origin.removeprefix("https://"),
        "Authorization": f"Bearer {token}",
        "Cache-Control": "no-cache",
    }
