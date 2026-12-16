from __future__ import annotations

import hashlib
import hmac
from contextlib import nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING

import skatmind.api.v1.session as session_api
import skatmind.api.v1.session.files as session_files
from skatmind.api.v1 import ExecutionOptionsV1
from skatmind.errors import SkatMindValidationError
from skatmind.private_execution_capture import capture_native_execution
from skatmind.recorded_cent import CENT_OBJECTIVE
from skatmind.rollout_derivation import missing_rollout_settlement_inputs
from skatmind.session_recorded_coverage import project_saved_session_coverage
from skatmind.session_rollout_review import derive_session_rollout_review_request_v1
from skatmind.whole_game_rollout_contracts import WholeGameRolloutSettingsV1

from .execution import execute_guided_frontend_review_v1
from .json_transfer import canonical_frontend_json_bytes_v1
from .live_analysis_downloads import SessionPublication
from .managed_item_storage import validate_managed_direct_child_path_v1
from .workflow_state import StaleFrontendWorkflowRevisionError

if TYPE_CHECKING:
    from .context import AppWebContextV1
    from .session_frontend import GuidedSessionContextV1


class RecordedDecisionReviewConflictError(StaleFrontendWorkflowRevisionError):
    def __init__(self, reason: str = "selection") -> None:
        super().__init__()
        self.reason = reason


@dataclass(frozen=True, slots=True)
class RecordedDecisionV1:
    checkpoint: session_api.SessionDecisionCheckpointV1
    observation: session_api.SessionDecisionObservationV1
    selection: str


@dataclass(frozen=True, slots=True)
class RecordedReviewProjectionV1:
    decisions: tuple[RecordedDecisionV1, ...]
    local_play_count: int
    missing_snapshot_count: int
    unavailable_counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class RecordedReviewSourceV1:
    document: session_api.SessionPersistenceDocumentV1
    generation: int
    decision: RecordedDecisionV1
    attempt: object
    coordinator: object = None
    source_epoch: int | None = None
    batch_guard: object = None
    batch_file: str | None = None
    cent_authority: object = None

    @property
    def financial_lock(self):
        return self.cent_authority.source.lock if self.cent_authority else nullcontext()

    def require_financial_authority(self, active):
        if self.cent_authority:
            try:
                self.cent_authority.require_current(active)
            except (OSError, ValueError, SkatMindValidationError) as error:
                raise RecordedDecisionReviewConflictError("source_changed") from error


@dataclass(frozen=True, slots=True)
class RecordedRolloutNoticeV1:
    source: RecordedReviewSourceV1
    settings: WholeGameRolloutSettingsV1
    reason: str
    completed_worlds: int
    missing_inputs: tuple[str, ...] = ()


def project_recorded_session_decisions_v1(
    context: GuidedSessionContextV1,
) -> RecordedReviewProjectionV1:
    """Read only; select variants within this exact accepted history, never backfill."""
    with context.lock:
        document = context.document
        coverage = project_saved_session_coverage(document)
        decisions = []
        for index, checkpoint, observation in coverage.decisions:
            # The complete document binds the accepted Play and every stored variant.
            # A per-context secret also distinguishes reopen of the identical file.
            material = canonical_frontend_json_bytes_v1((
                context.generation, document.content_fingerprint, index,
                checkpoint.to_dict(), observation.to_dict(),
            ))
            selection = hmac.new(context.review_selection_key, material, hashlib.sha256).hexdigest()
            decisions.append(RecordedDecisionV1(checkpoint, observation, selection))
        return RecordedReviewProjectionV1(
            tuple(decisions), coverage.own_plays, coverage.missing_checkpoints,
            coverage.unavailable,
        )


def require_recorded_review_file_fresh_v1(context: GuidedSessionContextV1) -> None:
    """Strict read/fingerprint check under the Session lock, never the app lock."""
    with context.lock:
        try:
            validate_managed_direct_child_path_v1(
                context.category_root, context.path, expected_kind="file",
            )
            loaded = session_files.load_session_file(context.path).value.document
            fresh = loaded.content_fingerprint == context.document.content_fingerprint
        except (OSError, ValueError, SkatMindValidationError):
            fresh = False
        if not fresh:
            context.clear_execution()
            raise RecordedDecisionReviewConflictError("source_changed")


def _require_binding(app: AppWebContextV1, context: GuidedSessionContextV1) -> None:
    if app.managed_stateful.active_session is not context:
        raise RecordedDecisionReviewConflictError("context_changed")


def _require_source(context: GuidedSessionContextV1, source: RecordedReviewSourceV1) -> None:
    if (context.generation != source.generation
            or context.document != source.document):
        raise RecordedDecisionReviewConflictError("selection")
    if context.execution_attempt is not source.attempt:
        raise RecordedDecisionReviewConflictError("superseded")
    if source.coordinator is not None and source.coordinator.generation != source.source_epoch:
        raise RecordedDecisionReviewConflictError("source_changed")
    if source.batch_guard is not None:
        from .whole_match_progress import file_identity
        if file_identity(context.path) != source.batch_file:
            raise RecordedDecisionReviewConflictError("source_changed")
        notice = context.evidence_notice
        if notice is None or notice[0] is not source or notice[1] != "saved":
            source.batch_guard()


def execute_recorded_session_decision_v1(
    app: AppWebContextV1, context: GuidedSessionContextV1, *, selection: str,
    rollout_settings: WholeGameRolloutSettingsV1 | None = None,
    rollout_supplements: dict[str, str] | None = None,
    rollout_form: dict[str, str] | None = None,
    batch_guard=None, before_batch_attempt=None,
) -> RecordedRolloutNoticeV1 | None:
    """Publish after unlocked execution; return only the source-checked incomplete notice."""
    from .session_evidence_retention import retain_published_session, session_source_epoch

    with context.lock:
        with app.lock:
            _require_binding(app, context)
        decision = next((row for row in project_recorded_session_decisions_v1(context).decisions
                         if hmac.compare_digest(row.selection, selection)), None)
        if decision is None:
            raise RecordedDecisionReviewConflictError()
        require_recorded_review_file_fresh_v1(context)
        if rollout_form is not None:
            from .analysis_controls import remember_controls, remembered_controls, session_scope
            from .session_recorded_review_form import parse_recorded_rollout_form_v1

            scope = (*session_scope(context), selection)
            _, timeout = remembered_controls(context, "session.review_whole_game", scope)
            retained = context.rollout_review_source
            retained_settings = None
            if retained is not None and (
                    retained.document == context.document
                    and retained.generation == context.generation
                    and retained.decision == decision):
                from skatmind.whole_game_rollout_workflow import parse_rollout_settings
                retained_settings = parse_rollout_settings(dict(
                    context.rollout_execution.request.document["whole_game_rollout_settings"]))
            _, rollout_settings, rollout_supplements = parse_recorded_rollout_form_v1(
                rollout_form, retained_timeout=timeout, retained_settings=retained_settings,
                session=True)
            remember_controls(context, "session.review_whole_game", scope, rollout_form,
                              timeout=rollout_settings.wall_clock_timeout_ms)
        coordinator, epoch = session_source_epoch(context)
        exported = session_api.export_session_checkpoint_review_request(
            state=context.state, checkpoint=decision.checkpoint,
        ).value
        if exported.status != "available" or exported.observation != decision.observation:
            raise RecordedDecisionReviewConflictError()
        cent = None
        if rollout_settings and rollout_settings.objective == CENT_OBJECTIVE:
            from .session_recorded_cent import recorded_cent_authority
            from .session_recorded_review_form import RecordedRolloutFormError
            try:
                cent = recorded_cent_authority(context)
            except (OSError, ValueError, SkatMindValidationError):
                cent = None
            if cent is None:
                raise RecordedRolloutFormError("cent_binding", "objective")
        with app.lock:
            _require_binding(app, context)
            if batch_guard is not None:
                before_batch_attempt()
                if context.pending_evidence is not None:
                    raise RecordedDecisionReviewConflictError("superseded")
            attempt = context.begin_execution()
            from .whole_match_progress import file_identity
            source = RecordedReviewSourceV1(
                context.document, context.generation, decision, attempt, coordinator, epoch,
                batch_guard, file_identity(context.path) if batch_guard else None, cent)
        request = exported.request
        if rollout_settings is not None:
            from .session_recorded_review_form import parse_recorded_rollout_supplements_v1
            context.rollout_notice = None
            supplements = parse_recorded_rollout_supplements_v1(
                rollout_supplements or {}, decision.checkpoint.request.to_dict()["document"],
                rollout_settings.objective)
            request = derive_session_rollout_review_request_v1(
                state=context.state, checkpoint=decision.checkpoint, settings=rollout_settings,
                supplements=supplements, cent_context=cent.context if cent else None)
    with capture_native_execution() as captured:
        execution = execute_guided_frontend_review_v1(request, options=ExecutionOptionsV1())
    notice = None
    with context.lock:
        _require_source(context, source)
        if coordinator.generation != epoch:
            raise RecordedDecisionReviewConflictError("source_changed")
        require_recorded_review_file_fresh_v1(context)
        # Session -> short app binding/publication lock. Activation releases the app
        # lock before clearing a previous Session; no filesystem/engine work is nested.
        with app.lock, source.financial_lock:
            _require_binding(app, context)
            _require_source(context, source)
            source.require_financial_authority(context)
            publication = SessionPublication(context.generation, coordinator, epoch)
            if rollout_settings is None:
                context.execution = execution
                context.publication = publication
                context.recorded_review_source = source
            else:
                result = execution.result.result.document["whole_game_rollout_result"]
                if result["status"] != "complete":
                    missing = ()
                    if result["stop_reason"] == "missing_terminal_utility_inputs":
                        missing = missing_rollout_settlement_inputs(request.to_dict()["document"])
                        if cent:
                            missing = tuple(key for key in missing if key == "bid_value")
                    context.rollout_notice = RecordedRolloutNoticeV1(
                        source, rollout_settings, result["stop_reason"],
                        result["completed_common_worlds"], missing)
                    notice = context.rollout_notice
                else:
                    context.rollout_notice = None
                if notice is None or context.rollout_execution is None:
                    context.rollout_execution = execution
                    context.rollout_publication = publication
                    context.rollout_review_source = source
    if len(captured) == 1:
        retain_published_session(app, context, source, execution, captured[0], coordinator, epoch)
    return notice
