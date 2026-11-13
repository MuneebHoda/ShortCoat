"""Camera presence aggregates returned by the browser over `mw.getCameraMetrics` (#42).

The browser analyzes the student's camera locally (Technical Specification 14) and
answers this single RPC with numbers only: shares of sampled time, head-pose
spread in degrees and counts. No frame, image, landmark, blendshape or per-sample
history has a field here. A disabled or unavailable camera answers `{}`, which
`parse_camera_metrics` returns as `None`.

Per-answer entries are keyed by the student's own final caption segment ID
(`mw-<n>`), which the agent issued. They are presence cues for coaching tips only
and never feed any score (FR-38).
"""

import json
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import UUID4, Field, model_validator

from .interview_contracts import ContractError, WireModel, _unique_object

CAMERA_METRICS_METHOD = "mw.getCameraMetrics"
# LiveKit limits RPC payloads to 15 KiB; the browser serializes within this bound.
CAMERA_METRICS_MAX_BYTES = 15_000
MAX_ANSWERS = 64

Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Degrees = Annotated[float, Field(ge=0, le=180, allow_inf_nan=False)]
SegmentId = Annotated[str, Field(pattern=r"^mw-[1-9][0-9]{0,5}$")]


class PresenceAggregate(WireModel):
    """Totals over one window of camera samples.

    `faceFoundShare`, `eyeContactShare` and `lightingOkShare` are shares of all samples
    (no visible face is not eye contact). Head-pose spread and framing shares use
    only samples where a face was found, so they are null when none was.
    """

    sampled_seconds: Annotated[float, Field(ge=0, le=7200, allow_inf_nan=False)]
    samples: Annotated[int, Field(ge=0, le=100_000)]
    face_found_share: Share | None
    eye_contact_share: Share | None
    yaw_sd_degrees: Degrees | None
    pitch_sd_degrees: Degrees | None
    look_aways: Annotated[int, Field(ge=0, le=10_000)]
    centered_share: Share | None
    face_size_ok_share: Share | None
    face_too_small_share: Share | None
    face_too_large_share: Share | None
    lighting_ok_share: Share | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        every = (self.face_found_share, self.eye_contact_share, self.lighting_ok_share)
        face = (
            self.yaw_sd_degrees,
            self.pitch_sd_degrees,
            self.centered_share,
            self.face_size_ok_share,
            self.face_too_small_share,
            self.face_too_large_share,
        )
        if self.samples == 0:
            if (
                self.sampled_seconds != 0
                or self.look_aways != 0
                or any(value is not None for value in (*every, *face))
            ):
                raise ValueError("invalid_empty_window")
            return self
        if any(value is None for value in every):
            raise ValueError("invalid_window")
        assert self.face_found_share is not None
        found = self.face_found_share > 0
        if any((value is None) == found for value in face):
            raise ValueError("invalid_window")
        if found and sum(value or 0 for value in face[3:]) > 1.000001:
            raise ValueError("invalid_framing")
        return self


class AnswerPresence(PresenceAggregate):
    segment_id: SegmentId


class CameraMetrics(WireModel):
    schema_version: Literal[1]
    interview_id: UUID4
    overall: PresenceAggregate
    greeting_smile_share: Share | None
    closing_smile_share: Share | None
    answers: Annotated[tuple[AnswerPresence, ...], Field(max_length=MAX_ANSWERS)]

    def __repr__(self) -> str:
        return f"CameraMetrics(answers={len(self.answers)})"

    @model_validator(mode="after")
    def unique_answers(self) -> Self:
        identifiers = [answer.segment_id for answer in self.answers]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("duplicate_segment")
        return self


def parse_camera_metrics(raw: str | bytes, interview_id: UUID) -> CameraMetrics | None:
    """Validate an RPC reply. `{}` (camera off or unavailable) is `None`; anything else
    invalid raises a content-free `ContractError`."""
    failed = False
    result: CameraMetrics | None = None
    try:
        data = raw.encode("utf-8") if isinstance(raw, str) else raw
        if len(data) > CAMERA_METRICS_MAX_BYTES:
            raise ValueError
        value = json.loads(data, object_pairs_hook=_unique_object)
        if value == {}:
            return None
        result = CameraMetrics.model_validate_json(data, by_alias=True, by_name=False)
        if result.interview_id != interview_id:
            raise ValueError
    except Exception:
        failed = True
    if failed:
        raw = b""
        raise ContractError()
    return result
