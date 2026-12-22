"""One bounded original Session attempt; retry only publishes already retained bytes."""

import secrets
from dataclasses import dataclass

from skatmind.automatic_learning_compatibility import UnsupportedWriter
from skatmind.automatic_learning_contracts import AUTOMATIC_LEARNING_MAX_OBJECT_BYTES
from skatmind.automatic_learning_store import StoreConflictError
from skatmind.automatic_session_evidence import build_session_capture_candidate
from skatmind.errors import SkatMindError
from skatmind.match_source_coordination import match_source_coordinator


@dataclass(frozen=True, slots=True)
class PendingSessionSave:
    token: str
    owner: object
    archive_owner: object
    source: object
    execution: object
    candidate: object
    coordinator: object
    epoch: int


def require_session_save(app, active, pending):
    from .session_recorded_review import (
        RecordedDecisionReviewConflictError,
        _require_binding,
        _require_source,
        require_recorded_review_file_fresh_v1,
    )
    _require_binding(app, active)
    _require_source(active, pending.source)
    pending.source.require_financial_authority(active)
    if (pending.owner is not active or active.pending_evidence is not pending
            or app.saved_match_analyses is not pending.archive_owner or active.retired
            or pending.coordinator.generation != pending.epoch):
        raise RecordedDecisionReviewConflictError("superseded")
    require_recorded_review_file_fresh_v1(active)


def retain_published_session(app, active, source, execution, native, coordinator, epoch):
    """The caller supplies the attempted execution, never the selected display slot."""
    from .saved_match_analyses import archive_store
    from .session_recorded_review import _require_binding, _require_source

    try:
        candidate = build_session_capture_candidate(source.document, source.decision.checkpoint,
            source.decision.observation, execution, native, store=archive_store(app))
        if any(obj.reference.size_bytes > AUTOMATIC_LEARNING_MAX_OBJECT_BYTES
               for obj in candidate.objects):
            raise ValueError("Session evidence exceeds pending bounds.")
    except (ValueError, OSError, SkatMindError) as error:
        with active.lock, app.lock, source.financial_lock:
            _require_binding(app, active)
            _require_source(active, source)
            source.require_financial_authority(active)
            status = error.status if isinstance(error, UnsupportedWriter) else "unavailable"
            active.evidence_notice = (source, status, None)
        return
    pending = PendingSessionSave(secrets.token_hex(32), active, app.saved_match_analyses,
                                 source, execution, candidate, coordinator, epoch)
    with active.lock, app.lock, source.financial_lock:
        _require_binding(app, active)
        _require_source(active, source)
        source.require_financial_authority(active)
        active.pending_evidence = pending
        require_session_save(app, active, pending)
    save_pending_session(app, active, pending.token)


def save_pending_session(app, active, token):
    from .recorded_review_opening import RecordingOpenConflict, require_unique_recording
    from .saved_match_analyses import archive_store
    from .session_recorded_review import RecordedDecisionReviewConflictError

    with active.lock, app.lock:
        pending = active.pending_evidence
        if pending is None or not secrets.compare_digest(token, pending.token):
            raise RecordedDecisionReviewConflictError("superseded")
        require_session_save(app, active, pending)
    store = reservation = None
    status = "unsaved"
    try:
        candidate = pending.candidate
        version = candidate.source.source_version
        physical = require_unique_recording(app, active, version)
        store = archive_store(app, initialize=True)
        before = store._manifest()

        def guard():
            require_session_save(app, active, pending)
            require_unique_recording(app, active, version, physical)
            return True

        with active.lock, app.lock, pending.coordinator.lock, pending.source.financial_lock:
            guard()
            requested, reservation = store.begin_evidence(candidate, before)
        for obj in candidate.objects:
            if obj.area == "sources" and candidate.source in before.sources:
                continue
            if store.publish_object(obj, candidate=reservation) == "conflict":
                raise StoreConflictError("Session evidence publication conflicted.")
        with active.lock, app.lock, pending.coordinator.lock, pending.source.financial_lock:
            result = store.update_manifest(requested, expected_manifest=before.fingerprint,
                                           candidate=reservation, commit_guard=guard)
            status = "saved" if result.status in ("saved", "unchanged") else "unsaved"
    except RecordingOpenConflict as error:
        raise RecordedDecisionReviewConflictError("source_changed") from error
    except RecordedDecisionReviewConflictError:
        raise
    except UnsupportedWriter as error:
        status = error.status
    except (OSError, ValueError, SkatMindError):
        if store is not None:
            try:
                if pending.candidate.evidence.identity in store.snapshot().available_evidence_ids:
                    status = "saved"
            except (OSError, ValueError, SkatMindError):
                status = "unknown"
    finally:
        if store is not None and reservation is not None:
            try:
                store.release_candidate(reservation)
            except (OSError, ValueError):
                pass
    with active.lock, app.lock, pending.source.financial_lock:
        require_session_save(app, active, pending)
        active.evidence_notice = (pending.source, status, pending.candidate.evidence.identity)
        if status == "saved":
            active.pending_evidence = None
    return status


def session_source_epoch(active):
    coordinator = match_source_coordinator(active.category_root).watch_source(active.path.name)
    return coordinator, coordinator.generation


def session_delivery_guard(app, active, *, archive_guard=None):
    """Capture the original receipt and source, never the latest view from another tab."""
    from .session_recorded_review import (
        RecordedDecisionReviewConflictError,
        _require_binding,
        _require_source,
        require_recorded_review_file_fresh_v1,
    )
    with active.lock:
        notice, pending = active.evidence_notice, active.pending_evidence
        attempt = active.execution_attempt
        original_values = (active.execution, active.rollout_execution,
                           active.recorded_review_source, active.rollout_review_source)
        source = active.recorded_review_source or active.rollout_review_source
        if notice is not None:
            source = notice[0]
        if source is None and archive_guard is None:
            return None

    def guard():
        try:
            # Authorize all displayed evidence against a single fresh archive
            # read, then recheck the precise in-memory attempt after that I/O.
            saved = notice is not None and notice[1] == "saved"
            if archive_guard is not None:
                archive_guard(app, (notice[2],) if saved else ())
            elif saved:
                from .saved_match_analyses import archive_store
                store = archive_store(app)
                if store is None or notice[2] not in store.snapshot().available_evidence_ids:
                    raise RecordedDecisionReviewConflictError()
            with active.lock, app.lock:
                _require_binding(app, active)
                if (active.retired or active.execution_attempt is not attempt
                        or active.evidence_notice is not notice
                        or active.pending_evidence is not pending):
                    raise RecordedDecisionReviewConflictError()
                if any(before is not after for before, after in zip(original_values,
                    (active.execution, active.rollout_execution, active.recorded_review_source,
                     active.rollout_review_source), strict=True)):
                    raise RecordedDecisionReviewConflictError()
                if source is None:
                    return
                if notice is not None:
                    _require_source(active, source)
                elif active.document != source.document or active.generation != source.generation:
                    raise RecordedDecisionReviewConflictError()
                if (source.coordinator is not None
                        and source.coordinator.generation != source.source_epoch):
                    raise RecordedDecisionReviewConflictError()
                require_recorded_review_file_fresh_v1(active)
                if pending is not None:
                    require_session_save(app, active, pending)
        except RecordedDecisionReviewConflictError as error:
            raise StoreConflictError("Session evidence delivery changed.") from error
    return guard
