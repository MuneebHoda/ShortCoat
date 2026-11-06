"""Setup reference ownership, exact expiry and atomic one-time transfer."""

import gc
import weakref
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier
from uuid import uuid4

import pytest
from cv_service_fixtures import planned
from matchwise_core.schemas.cv import ProfileFacts
from matchwise_web.cv.auth import SessionBinding
from matchwise_web.cv.errors import CvError
from matchwise_web.cv.ingestion import IngestedDocuments, UploadedDocument
from matchwise_web.cv.limits import MAX_PRIVATE_BYTES, MAX_SETUPS
from matchwise_web.cv.service import OwnedSetup
from matchwise_web.cv.store import SetupStore


class Clock:
    def __init__(self) -> None:
        self.value = 100.0

    def __call__(self) -> float:
        return self.value


def binding(owner: str | None = None) -> SessionBinding:
    return SessionBinding(owner or str(uuid4()), uuid4().hex * 2)


@dataclass(slots=True, weakref_slot=True, repr=False)
class PrivateValue:
    content: str = "Synthetic private owned reference"


def test_superseded_setup_drops_owned_reference_and_stale_request_cannot_replace_it() -> None:
    store: SetupStore[PrivateValue] = SetupStore()
    owner = binding()
    first = store.begin(owner)
    original = PrivateValue()
    observed = weakref.ref(original)
    store.commit(first, original, 1)
    store.finish(first)
    del original
    assert observed() is not None
    second = store.begin(owner)
    gc.collect()
    assert observed() is None
    replacement = PrivateValue()
    store.commit(second, replacement, 1)
    store.finish(second)
    with pytest.raises(CvError, match="expired"):
        store.commit(first, PrivateValue(), 1)
    store.abort(first)
    assert store.read(owner, second.id) is replacement


def test_exact_absolute_thirty_minute_expiry_is_not_extended_by_read_or_update() -> None:
    clock = Clock()
    store: SetupStore[PrivateValue] = SetupStore(clock)
    owner = binding()
    pending = store.begin(owner)
    value = PrivateValue()
    observed = weakref.ref(value)
    store.commit(pending, value, 1)
    store.finish(pending)
    del value
    clock.value += 1799.999
    assert store.read(owner, pending.id) is observed()
    store.update(owner, pending.id, lambda value: value)
    clock.value += 0.001
    with pytest.raises(CvError, match="not_found"):
        store.read(owner, pending.id)
    gc.collect()
    assert observed() is None


def test_id_scoped_discard_drops_only_matching_owned_reference_and_not_claimed_lease() -> None:
    store: SetupStore[PrivateValue] = SetupStore()
    owner = binding()
    pending = store.begin(owner)
    value = PrivateValue()
    observed = weakref.ref(value)
    store.commit(pending, value, 1)
    store.finish(pending)
    del value
    store.discard_setup(binding(owner.owner_id), pending.id)
    assert observed() is not None
    with store.claim(owner, pending.id) as lease:
        store.discard_setup(owner, pending.id)
        assert lease.value is observed() and not lease.closed
    gc.collect()
    assert observed() is None
    replacement = store.begin(owner)
    value = PrivateValue()
    observed = weakref.ref(value)
    store.commit(replacement, value, 1)
    store.finish(replacement)
    del value
    store.discard_setup(owner, replacement.id)
    store.discard_setup(owner, replacement.id)
    gc.collect()
    assert observed() is None
    with pytest.raises(CvError, match="not_found"):
        store.read(owner, replacement.id)


def test_stale_discard_racing_with_new_upload_cannot_delete_new_reservation() -> None:
    store: SetupStore[PrivateValue] = SetupStore()
    owner = binding()
    first = store.begin(owner)
    store.commit(first, PrivateValue(), 1)
    store.finish(first)
    barrier = Barrier(2)

    def replace() -> object:
        barrier.wait(timeout=5)
        pending = store.begin(owner)
        store.commit(pending, PrivateValue(), 1)
        store.finish(pending)
        return pending.id

    def discard() -> None:
        barrier.wait(timeout=5)
        store.discard_setup(owner, first.id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        replacement = executor.submit(replace)
        discarded = executor.submit(discard)
        identifier = replacement.result(timeout=5)
        discarded.result(timeout=5)
    assert store._current[owner].id == identifier
    assert first.id not in store._entries


def test_discard_pending_generation_blocks_late_commit_and_preserves_active_accounting() -> None:
    store: SetupStore[PrivateValue] = SetupStore()
    owner = binding()
    pending = store.begin(owner)
    store.discard_setup(owner, pending.id)
    assert pending.id in store._active
    with pytest.raises(CvError, match="expired"):
        store.commit(pending, PrivateValue(), 1)
    store.finish(pending)
    assert not store._active and not store._current and not store._entries


def test_owner_and_originating_session_both_bound_access() -> None:
    store: SetupStore[PrivateValue] = SetupStore()
    owner = binding()
    pending = store.begin(owner)
    store.commit(pending, PrivateValue(), 1)
    store.finish(pending)
    for wrong in (binding(), binding(owner.owner_id)):
        with pytest.raises(CvError, match="not_found"):
            store.read(wrong, pending.id)
        with pytest.raises(CvError, match="not_found"):
            with store.claim(wrong, pending.id):
                pass
    assert store.read(owner, pending.id) is not None
    store.discard_session(owner.session_key)
    with pytest.raises(CvError, match="not_found"):
        store.read(owner, pending.id)


def test_simultaneous_claims_move_ownership_once_and_close_references_on_error() -> None:
    store: SetupStore[PrivateValue] = SetupStore()
    owner, value = binding(), PrivateValue()
    pending = store.begin(owner)
    store.commit(pending, value, 1)
    store.finish(pending)
    barrier = Barrier(8)

    def claim() -> bool:
        barrier.wait(timeout=5)
        try:
            with store.claim(owner, pending.id) as lease:
                assert lease.value is value
                return True
        except CvError:
            return False

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: claim(), range(8)))
    assert results.count(True) == 1
    new = store.begin(owner)
    store.commit(new, value, 1)
    store.finish(new)
    with pytest.raises(RuntimeError, match="synthetic downstream failure"):
        with store.claim(owner, new.id) as lease:
            raise RuntimeError("synthetic downstream failure")
    assert lease.closed
    with pytest.raises(CvError, match="expired"):
        _ = lease.value


def test_lease_expires_at_original_deadline_and_cleanup_invalidates_inflight_commit() -> None:
    clock = Clock()
    store: SetupStore[PrivateValue] = SetupStore(clock)
    owner = binding()
    pending = store.begin(owner)
    store.commit(pending, PrivateValue(), 1)
    store.finish(pending)
    with store.claim(owner, pending.id) as lease:
        clock.value += 1800
        assert lease.closed
    later = store.begin(owner)
    store.discard_session(owner.session_key)
    with pytest.raises(CvError, match="expired"):
        store.commit(later, PrivateValue(), 1)
    store.finish(later)


def test_admission_context_count_and_private_byte_budgets_are_bounded() -> None:
    store: SetupStore[PrivateValue] = SetupStore()
    one, two = store.begin(binding()), store.begin(binding())
    with pytest.raises(CvError, match="busy"):
        store.begin(binding())
    store.finish(one)
    store.finish(two)
    for _ in range(MAX_SETUPS):
        pending = store.begin(binding())
        store.commit(pending, PrivateValue(), 1)
        store.finish(pending)
    with pytest.raises(CvError, match="busy"):
        store.begin(binding())
    store.clear()
    pending = store.begin(binding())
    with pytest.raises(CvError, match="busy"):
        store.commit(pending, PrivateValue(), MAX_PRIVATE_BYTES + 1)
    store.finish(pending)


def test_live_removal_preserves_evaluator_originals_and_stable_current_review_paths() -> None:
    output = planned()
    facts = ProfileFacts.build(output.cv_profile, uuid4())
    documents = IngestedDocuments(cv=UploadedDocument(b"%PDF-synthetic-original", "pdf"))
    owned = OwnedSetup(documents, None, None, output, facts, frozenset(("exp_1", "skill_0")))
    projection = owned.live()
    assert projection.cv_questions == () and projection.red_flag is None
    assert projection.inferred_context == ()
    assert projection.cv_profile is not None
    assert [entry.id for entry in projection.cv_profile.experiences] == ["exp_2"]
    assert [entry.id for entry in projection.cv_profile.talking_points] == ["hook_2", "hook_3"]
    review = owned.review(facts.snapshot_id)
    public_facts = review["facts"]
    assert isinstance(public_facts, list)
    assert {"id": "skill_1", "path": ["skillsAndLanguages", 0]} in public_facts
    assert all(entry["id"] not in {"exp_1", "hook_1", "skill_0"} for entry in public_facts)
    assert owned.documents is documents and owned.documents.cv is not None
    assert owned.documents.cv.data == b"%PDF-synthetic-original"
    assert "synthetic-original" not in repr(owned)


def test_claimed_lease_stays_in_budget_and_logout_or_expiry_drops_its_owned_reference() -> None:
    clock = Clock()
    store: SetupStore[PrivateValue] = SetupStore(clock)
    owner = binding()
    pending = store.begin(owner)
    value = PrivateValue()
    observed = weakref.ref(value)
    store.commit(pending, value, MAX_PRIVATE_BYTES)
    store.finish(pending)
    del value
    with store.claim(owner, pending.id) as lease:
        other = store.begin(binding())
        with pytest.raises(CvError, match="busy"):
            store.commit(other, PrivateValue(), 1)
        store.finish(other)
        store.discard_session(owner.session_key)
        assert lease.closed
        gc.collect()
        assert observed() is None
    again = store.begin(owner)
    value = PrivateValue()
    observed = weakref.ref(value)
    store.commit(again, value, 1)
    store.finish(again)
    del value
    with store.claim(owner, again.id) as expired:
        clock.value += 1800
        store.expire()
        assert expired.closed
        gc.collect()
        assert observed() is None
