"""For tests about other features: the student has already accepted the notice (#114).

The privacy gate itself is tested against PostgreSQL in test_privacy_ack.py.
"""

from uuid import UUID

from matchwise_web.config import WebSettings
from matchwise_web.privacy import NOTICE_VERSION
from matchwise_web.privacy.store import PrivacyStore


class AcceptedPrivacy(PrivacyStore):
    def __init__(self) -> None:
        pass

    def acknowledged(self, owner: UUID, version: int | None = None) -> bool:
        return version in (None, NOTICE_VERSION)

    def close(self) -> None:
        pass


def accepted_privacy(_settings: WebSettings) -> PrivacyStore:
    return AcceptedPrivacy()
