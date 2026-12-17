"""Credential checks shared by guarded public launchers and explicit readback."""

import argparse
import re
from collections.abc import Mapping
from typing import Literal

from .common import ReleaseError

CoordinatedProfile = Literal["public-synthetic", "public-production"]
PublicProfile = Literal[CoordinatedProfile, "public-paused"]
REVISION_KEYS: dict[PublicProfile, str] = {
    "public-synthetic": "SHORTCOAT_PUBLIC_SYNTHETIC_SHA",
    "public-production": "SHORTCOAT_PUBLIC_PRODUCTION_SHA",
    "public-paused": "SHORTCOAT_PUBLIC_PAUSED_SHA",
}

_LABEL = r"(?!xn--)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_ORIGIN = re.compile(rf"https://(?:{_LABEL}\.)+[a-z]{{2,63}}")


def add_public_profiles(parser: argparse.ArgumentParser) -> None:
    profiles = parser.add_mutually_exclusive_group()
    for name in REVISION_KEYS:
        profiles.add_argument(f"--{name}", dest="profile", action="store_const", const=name)


def probe_headers(
    source: Mapping[str, str], sha: str, origin: str, *, profile: PublicProfile = "public-synthetic"
) -> dict[str, str]:
    """Bind the read-only probe credential to one operator-configured host and revision."""
    if (
        not re.fullmatch(r"[0-9a-f]{40}", sha)
        or profile not in REVISION_KEYS
        or sha != source.get(REVISION_KEYS[profile])
        or any(key in source for name, key in REVISION_KEYS.items() if name != profile)
        or origin != source.get("PUBLIC_ORIGIN")
        or not _ORIGIN.fullmatch(origin)
        or len(origin) > len("https://") + 253
        or origin.endswith((".localhost", ".local", ".internal"))
    ):
        raise ReleaseError("public_probe_target_invalid")
    token = source.get("SHORTCOAT_HEALTH_TOKEN", "")
    extra_keys = (
        ("LIVEKIT_API_KEY", "SONIOX_API_KEY", "BOSTON_HEALTH_AI_API_KEY")
        if profile == "public-paused"
        else ()
    )
    if not re.fullmatch(r"[0-9a-f]{64}", token) or any(
        token == source.get(key)
        for key in (
            "AGENT_SHARED_SECRET",
            "SESSION_SECRET",
            "PILOT_CODE_SECRET",
            "EMAIL_HASH_SECRET",
            "LIVEKIT_API_SECRET",
            "ANTHROPIC_API_KEY",
            *extra_keys,
        )
    ):
        raise ReleaseError("public_probe_credential_invalid")
    return {
        "Host": origin.removeprefix("https://"),
        "Authorization": f"Bearer {token}",
        "Cache-Control": "no-cache",
    }
