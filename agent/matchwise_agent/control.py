"""Bounded, private control parsing and whole-output speech validation.

No text is released during feed: late control markers and chunk-split blocked
phrases must be detected before any TTS, caption or avatar sink sees a reply.
Item membership, probe bounds and state authorization belong to the coordinator.
"""

from dataclasses import dataclass
from re import Pattern, fullmatch, search
from re import compile as compile_pattern
from re import error as PatternError
from typing import Literal, NoReturn, cast, get_args
from unicodedata import category

from matchwise_core.instructions.models import BlockedPhrases

HeaderAction = Literal[
    "greet",
    "next_question",
    "probe",
    "follow_up",
    "nudge",
    "repeat",
    "answer_applicant_question",
    "wind_down",
    "close",
    "other",
]
ControlCode = Literal[
    "invalid_limits",
    "missing_control",
    "header_too_long",
    "output_too_long",
    "too_many_chunks",
    "invalid_chunk",
    "stream_finished",
    "invalid_header",
    "duplicate_field",
    "unsupported_field",
    "unsupported_action",
    "invalid_item",
    "invalid_probe",
    "contradictory_fields",
    "extra_control",
    "invalid_expression",
    "invalid_markup",
    "invalid_guard",
    "invalid_fixed",
]
_ACTIONS = frozenset(get_args(HeaderAction))
_OPTIONAL_ITEM = frozenset(("wind_down", "close", "other"))
_CATEGORIES = frozenset(
    (
        "ranking",
        "family_and_relationships",
        "protected_characteristics",
        "commitments",
        "formatting",
    )
)

RETRY_REMINDER = (
    "Return exactly one supported control header followed by a short permitted reply. "
    "Use only the code-authorized item, action and probe. Keep control and expression "
    "markup out of spoken text. Follow the existing interviewer rules; do not ask "
    "prohibited personal, protected-characteristic, ranking or commitment questions."
)


class ControlError(ValueError):
    """A fixed diagnostic, without model output, patterns or raw error bodies."""

    def __init__(self, code: ControlCode) -> None:
        self.code = code
        super().__init__(f"live_control: {code}")


def _fail(code: ControlCode) -> NoReturn:
    try:
        raise ControlError(code) from None
    except ControlError as error:
        error.__cause__ = error.__context__ = None
        raise


@dataclass(frozen=True, slots=True, repr=False)
class Control:
    action: HeaderAction
    item_id: str | None = None
    probe: int | None = None


@dataclass(frozen=True, slots=True, repr=False)
class ParsedReply:
    control: Control | None
    text: str
    valid: bool
    error_code: ControlCode | None = None
    smile: bool = False


def _plain_text(text: str) -> bool:
    return (
        not any(char in text for char in "<>[]")
        and search(r"(?i)\b(?:action|item|probe)\s*=", text) is None
        and not any(category(char) in ("Cc", "Cf", "Cs") and char not in "\n\t" for char in text)
    )


class ControlParser:
    """One leading header, buffered to EOF. Instances are single-response only.

    Item actions require item=; wind_down/close/other may omit it. This strict
    fail-closed field policy refines the supplied uniform header template.
    """

    def __init__(
        self,
        *,
        max_header_chars: int = 256,
        max_output_chars: int = 8192,
        max_chunks: int = 4096,
    ) -> None:
        limits = (max_header_chars, max_output_chars, max_chunks)
        if any(type(value) is not int or value <= 0 for value in limits):
            _fail("invalid_limits")
        self._max_header_chars = max_header_chars
        self._max_output_chars = max_output_chars
        self._max_chunks = max_chunks
        self._chunks = 0
        self._buffer = ""
        self._failure: ControlCode | None = None
        self._result: ParsedReply | None = None

    def _reject(self, code: ControlCode) -> None:
        self._buffer = ""
        self._failure = code
        self._result = None

    def feed(self, chunk: str) -> None:
        if self._result is not None:
            self._reject("stream_finished")
            return
        if self._failure is not None:
            return
        self._chunks += 1
        if self._chunks > self._max_chunks:
            self._reject("too_many_chunks")
            return
        if not isinstance(chunk, str):
            self._reject("invalid_chunk")
            return
        if len(chunk) > self._max_output_chars - len(self._buffer):
            self._reject("output_too_long")
            return
        self._buffer += chunk
        if not self._buffer:
            return
        if not "<<".startswith(self._buffer[:2]):
            self._reject("missing_control")
            return
        end = self._buffer.find(">>", 2)
        header_length = end + 2 if end >= 0 else len(self._buffer)
        if header_length > self._max_header_chars:
            self._reject("header_too_long")

    def finish(self) -> ParsedReply:
        if self._result is not None:
            return self._result
        result = self._parse()
        self._buffer = ""
        self._result = result
        return result

    def _parse(self) -> ParsedReply:
        def invalid(code: ControlCode) -> ParsedReply:
            return ParsedReply(None, "", False, code)

        if self._failure is not None:
            return invalid(self._failure)
        if not self._buffer.startswith("<<"):
            return invalid("missing_control")
        end = self._buffer.find(">>", 2)
        if end < 0:
            return invalid("invalid_header")
        header = self._buffer[2:end]
        if any(char in header for char in "<>\r\n"):
            return invalid("invalid_header")
        fields: dict[str, str] = {}
        for part in header.split(";"):
            match = fullmatch(r"[ \t]*([a-z_]+)[ \t]*=[ \t]*([^=;\r\n]+?)[ \t]*", part)
            if match is None:
                return invalid("invalid_header")
            key, value = match.groups()
            if key not in ("action", "item", "probe"):
                return invalid("unsupported_field")
            if key in fields:
                return invalid("duplicate_field")
            fields[key] = value
        action = fields.get("action")
        if action not in _ACTIONS:
            return invalid("unsupported_action")
        item_id = fields.get("item")
        if item_id is not None and not fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", item_id):
            return invalid("invalid_item")
        if action not in _OPTIONAL_ITEM and item_id is None:
            return invalid("invalid_item")
        probe_text = fields.get("probe")
        probe: int | None = None
        if action == "probe":
            if probe_text is None or not fullmatch(r"[1-9][0-9]*", probe_text):
                return invalid("invalid_probe")
            try:
                probe = int(probe_text)
            except ValueError:
                return invalid("invalid_probe")
        elif probe_text is not None:
            return invalid("contradictory_fields")
        text = self._buffer[end + 2 :].strip()
        if "<<" in text or ">>" in text:
            return invalid("extra_control")
        smile = "[smile]" in text
        if smile:
            if action not in ("greet", "close") or text.count("[smile]") != 1:
                return invalid("invalid_expression")
            text = text.replace("[smile]", "").strip()
        if not _plain_text(text):
            return invalid("invalid_markup")
        return ParsedReply(
            Control(cast(HeaderAction, action), item_id, probe), text, True, smile=smile
        )


class OutputGuard:
    """Compile the validated source patterns unchanged; inspect whole speech."""

    def __init__(self, blocked: BlockedPhrases) -> None:
        patterns: list[Pattern[str]] = []
        failed = False
        try:
            if not isinstance(blocked, BlockedPhrases) or set(blocked.patterns) != _CATEGORIES:
                failed = True
            else:
                for values in blocked.patterns.values():
                    if not isinstance(values, tuple) or not values:
                        failed = True
                        break
                    for value in values:
                        if not isinstance(value, str) or not value:
                            failed = True
                            break
                        patterns.append(compile_pattern(value))
        except (TypeError, PatternError):
            failed = True
        if failed:
            _fail("invalid_guard")
        self._patterns = tuple(patterns)

    def allows(self, text: str) -> bool:
        return (
            isinstance(text, str)
            and bool(text.strip())
            and _plain_text(text)
            and not any(pattern.search(text) for pattern in self._patterns)
        )

    def validate_fixed(self, text: str) -> None:
        if not self.allows(text):
            _fail("invalid_fixed")


def student_end_action(
    text: str, *, confirming: bool
) -> Literal["request_end", "confirm_end", "cancel_end"] | None:
    """Treat a standalone student request as a command; examples inside answers remain data."""
    if len(text) > 160:
        return None
    words = " ".join(text.casefold().replace("’", "'").replace(",", " ").split()).strip(".!? ")
    if confirming:
        if fullmatch(
            r"(yes|yeah|yep|correct|confirm)( please| that's right| i do| i would|"
            r" (please )?(end|stop)( (the |this |my )?interview| it| now)?( please)?)?",
            words,
        ):
            return "confirm_end"
        if fullmatch(
            r"(no|nope)( thanks| thank you| please| i don't| i would not)?"
            r"( (let's |please )?(continue|keep going))?"
            r"|never mind|nevermind|cancel|cancel that|(let's |please )?(continue|keep going)",
            words,
        ):
            return "cancel_end"
    request = fullmatch(
        r"(please )?((i('d| would) like to|i (want|need) to|can (we|i|you)|could (we|i|you)|"
        r"let's) (please )?)?(end|stop|finish)"
        r"( (the|this|my|our) (practice )?(interview|session)| (here|now))?( now| here)?( please)?",
        words,
    )
    if request and not confirming:
        return "request_end"
    return None
