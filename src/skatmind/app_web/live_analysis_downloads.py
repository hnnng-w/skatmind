"""Short-lived authorization for the unified app's live analysis artifacts."""

import hmac
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field

from skatmind.match_source_coordination import SavedSourceEpoch, match_source_coordinator

SESSION_DOWNLOAD = re.compile(
    r"/sessions/downloads/([0-9a-f]{64})/((?:rollout-)?(?:request|result)\.json)\Z")


@dataclass(frozen=True, slots=True)
class SessionPublication:
    """One independent slot lifetime, including for byte-identical executions."""

    generation: int
    source: SavedSourceEpoch
    epoch: int
    nonce: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)

    @classmethod
    def capture(cls, active):
        source = match_source_coordinator(active.category_root).watch_source(active.path.name)
        return cls(active.generation, source, source.generation)

    def signature(self, active, filename):
        message = (active.handle, self.generation, self.epoch, self.nonce, filename)
        return hmac.digest(active.review_selection_key, repr(message).encode(), "sha256").hex()


def session_href(active, filename):
    binding = (active.rollout_publication if filename.startswith("rollout-")
               else active.publication)
    return f"/sessions/downloads/{binding.signature(active, filename)}/{filename}"


def session_download(app, active, filename, signature):
    from .recorded_review_opening import RecordingOpenConflict
    from .saved_match_analyses import archive_store
    from .session_recorded_review import require_recorded_review_file_fresh_v1

    def slot():
        if filename.startswith("rollout-"):
            return (active.rollout_publication, active.rollout_execution,
                    active.rollout_review_source)
        return active.publication, active.execution, active.recorded_review_source

    with active.lock:
        binding, execution, source = slot()
        if signature is not None and (binding is None or not hmac.compare_digest(
                binding.signature(active, filename), signature)):
            raise RecordingOpenConflict()
        if execution is None or binding is None:
            raise KeyError("Session execution download is unavailable.")
        # Only an authorized link may invalidate a changed recording and open
        # Session recovery. Recheck independently at header commitment below.
        if active.recorded_review_source is not None or active.rollout_review_source is not None:
            require_recorded_review_file_fresh_v1(active)
        raw = (execution.request_json_bytes if filename.endswith("request.json")
               else execution.result_json_bytes)
        notice = active.evidence_notice

    @contextmanager
    def commit():
        # A receipt is relevant only to its own displayed execution. Never resolve
        # another slot's current notice or wait on archive I/O under Product locks.
        if notice and notice[0] is source and notice[1] == "saved":
            store = archive_store(app)
            if store is None or notice[2] not in store.snapshot().available_evidence_ids:
                raise RecordingOpenConflict()
        with active.lock:
            current, value, recorded = slot()
            if (current is not binding or value is not execution or recorded is not source
                    or active.generation != binding.generation or active.retired):
                raise RecordingOpenConflict()
            require_recorded_review_file_fresh_v1(active)
            with app.lock, binding.source.lock:
                if (app.managed_stateful.active_session is not active
                        or binding.source.generation != binding.epoch):
                    raise RecordingOpenConflict()
                yield

    return "skatmind-session-" + filename, raw, commit()


def match_download(app, active, report_id, *, strategy_source, rollout_request):
    from .match_frontend import (
        build_unified_match_report_download_v1,
        get_unified_match_report_v1,
    )
    from .recorded_review_opening import RecordingOpenConflict, require_recording_fresh_v1

    capture = active.capture
    with capture.lock:
        source = match_source_coordinator(active.category_root).watch_source(active.path.name)
        epoch = source.generation
        workspace, store = capture.workspace, capture.report_store
        generation = store.generation
        report = store.get(report_id)
        filename, raw = build_unified_match_report_download_v1(
            active, report_id, strategy_source=strategy_source, rollout_request=rollout_request)

    @contextmanager
    def commit():
        with capture.lock:
            if (active.retired or active.capture is not capture
                    or capture.workspace is not workspace or capture.report_store is not store
                    or store.generation != generation):
                raise RecordingOpenConflict()
            status, current = get_unified_match_report_v1(active, report_id)
            if status != "found" or current is not report:
                raise RecordingOpenConflict()
            try:
                require_recording_fresh_v1(active, "matches")
            except RecordingOpenConflict:
                store.clear()
                raise
            with app.lock, source.lock:
                if app.managed_stateful.active_match is not active or source.generation != epoch:
                    raise RecordingOpenConflict()
                yield

    return filename, raw, commit()
