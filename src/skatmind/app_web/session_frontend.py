from __future__ import annotations

import os
import secrets
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import skatmind.api.v1.session as session_api
import skatmind.api.v1.session.files as session_files
from skatmind.api.v1 import ExecutionOptionsV1
from skatmind.errors import SkatMindInvariantError
from skatmind.session_checkpoint_collection import (
    collect_session_decision_checkpoint_v1,
)
from skatmind.session_commands import RecordingCommand
from skatmind.session_persistence import (
    _build_session_persistence_file_bytes_v1,
    save_session_persistence_file_v1,
)
from skatmind.simulation import DEFAULT_IMMEDIATE_ANALYSIS_SAMPLE_COUNT

from .cent_continuity import save_cent_member_edit
from .execution import (
    GuidedFrontendExecutionV1,
    execute_guided_frontend_analysis_v1,
    execute_guided_frontend_review_v1,
)
from .live_analysis_downloads import SessionPublication
from .live_effort_preferences import SESSION_GAME, advance_recording_choices, recording_choices_path
from .managed_item_contracts import DiscoveredManagedItemV1
from .managed_item_storage import (
    build_managed_item_storage_path_v1,
    validate_managed_direct_child_path_v1,
)
from .operation_feedback import PendingOperationFeedback, feedback_source
from .operation_feedback_mapping import session_command_message
from .session_declaration_correction import SessionDeclarationCorrectionState
from .session_live_advice import LiveAssistance, game_identity
from .whole_match_progress import file_identity

if TYPE_CHECKING:
    from .live_hand_draft import HandDraft
    from .pickup_recording import PickupDraft
    from .session_recorded_review import RecordedReviewSourceV1


def default_session_position_export_options_v1(
) -> session_api.SessionPositionExportOptionsV1:
    return session_api.SessionPositionExportOptionsV1(
        sample_count=DEFAULT_IMMEDIATE_ANALYSIS_SAMPLE_COUNT,
        random_seed=0,
        use_basic_opponent_strategy=True,
        recommendation_method=None,
        bounded_search_settings=None,
    )


def build_guided_session_players_v1(
    values: Mapping[str, str],
) -> tuple[session_api.SessionPlayerV1, ...]:
    return tuple(
        session_api.SessionPlayerV1(
            player_id=values[f"player_{index}_id"],
            player_label=values[f"player_{index}_label"] or None,
            seat=seat,
        )
        for index, seat in enumerate(
            ("forehand", "middlehand", "rearhand"),
            start=1,
        )
    )


def get_guided_session_import_product_id_v1(
    document: Mapping[str, object],
) -> str:
    return session_api.resume_session_document(document).value.document.state.session_id


def default_guided_session_execution_options_v1() -> ExecutionOptionsV1:
    return ExecutionOptionsV1()


@dataclass(frozen=True, slots=True, kw_only=True)
class GuidedSessionOperationResultV1:
    status: str
    message: str
    diagnostics: tuple[str, ...] = ()
    validation_diagnostics: tuple[session_api.SessionValidationDiagnosticV1, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in {
            "created",
            "imported",
            "opened",
            "reloaded",
            "applied",
            "partial",
            "unchanged",
            "rejected",
            "conflict",
            "unavailable",
            "executed",
            "stale",
        }:
            raise ValueError("status must identify one guided Session outcome.")
        if type(self.message) is not str or not self.message:
            raise ValueError("message must be non-empty text.")
        if type(self.diagnostics) is not tuple or any(
            type(item) is not str or not item for item in self.diagnostics
        ):
            raise ValueError("diagnostics must contain non-empty text.")


@dataclass(slots=True, kw_only=True)
class GuidedSessionContextV1:
    """One active managed Session and its revision-scoped process-local Result."""

    category_root: Path = field(repr=False)
    path: Path = field(repr=False)
    handle: str
    document: session_api.SessionPersistenceDocumentV1 = field(repr=False)
    saved_file_identity: str | None = field(default=None, repr=False)
    generation: int = 1
    retired: bool = field(default=False, repr=False)
    review_page: str | None = None
    last_operation: GuidedSessionOperationResultV1 | None = None
    execution: GuidedFrontendExecutionV1 | None = field(default=None, repr=False)
    publication: SessionPublication | None = field(default=None, repr=False)
    recorded_review_source: RecordedReviewSourceV1 | None = field(default=None, repr=False)
    rollout_execution: GuidedFrontendExecutionV1 | None = field(default=None, repr=False)
    rollout_publication: SessionPublication | None = field(default=None, repr=False)
    rollout_review_source: RecordedReviewSourceV1 | None = field(default=None, repr=False)
    rollout_notice: object | None = field(default=None, repr=False)
    execution_attempt: object | None = field(default=None, repr=False)
    analysis_forms: dict = field(default_factory=dict, repr=False)
    live: LiveAssistance = field(default_factory=LiveAssistance, repr=False)
    hand_draft: HandDraft | None = field(default=None, repr=False)
    pickup_draft: PickupDraft | None = field(default=None, repr=False)
    pending_evidence: object | None = field(default=None, repr=False)
    evidence_notice: object | None = field(default=None, repr=False)
    operation_feedback: PendingOperationFeedback = field(
        default_factory=PendingOperationFeedback, repr=False)
    review_selection_key: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)
    declaration_correction: SessionDeclarationCorrectionState = field(
        default_factory=SessionDeclarationCorrectionState, repr=False)
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.category_root, Path) or not isinstance(self.path, Path):
            raise ValueError("Managed Session paths must be private Paths.")
        if self.path.parent != self.category_root:
            raise ValueError("Managed Session must be one direct category child.")
        if type(self.handle) is not str or len(self.handle) != 64:
            raise ValueError("handle must be one opaque managed handle.")
        if type(self.document) is not session_api.SessionPersistenceDocumentV1:
            raise ValueError("document must be a SessionPersistenceDocumentV1.")
        if type(self.generation) is not int or self.generation < 1:
            raise ValueError("generation must be a positive integer.")

    @property
    def state(self) -> session_api.SessionStateV1:
        return self.document.state

    def begin_execution(self) -> object:
        """Caller owns the Session lock; a newer attempt supersedes older work."""
        self.require_attached()
        if (self.pending_evidence is not None
                and self.pending_evidence.source.batch_guard is not None):
            from .session_recorded_review import RecordedDecisionReviewConflictError
            raise RecordedDecisionReviewConflictError("superseded")
        self.live.invalidate()
        self.operation_feedback.begin()
        self.execution_attempt = object()
        self.pending_evidence = None
        self.evidence_notice = None
        return self.execution_attempt

    def require_attached(self) -> None:
        if self.retired:
            from .workflow_state import StaleFrontendWorkflowRevisionError
            raise StaleFrontendWorkflowRevisionError()

    def clear_execution(self) -> None:
        """Discard source-scoped execution and correction work on lifecycle invalidation."""
        self.execution = None
        self.publication = None
        self.live.invalidate()
        self.analysis_forms.clear()
        self.recorded_review_source = None
        self.rollout_execution = None
        self.rollout_publication = None
        self.rollout_review_source = None
        self.rollout_notice = None
        self.execution_attempt = None
        self.pending_evidence = None
        self.evidence_notice = None
        self.declaration_correction.clear()

    @property
    def decision_checkpoints(
        self,
    ) -> tuple[session_api.SessionDecisionCheckpointV1, ...]:
        return self.document.decision_checkpoints


def _diagnostic_messages(value: object) -> tuple[str, ...]:
    diagnostics = getattr(value, "diagnostics", ())
    return tuple(
        f"{diagnostic.code}: {diagnostic.message}" for diagnostic in diagnostics
    )


def _create_context(
    *,
    category_root: Path,
    path: Path,
    handle: str,
    document: session_api.SessionPersistenceDocumentV1,
    status: str,
    message: str,
    stamp: str | None = None,
) -> GuidedSessionContextV1:
    return GuidedSessionContextV1(
        category_root=category_root,
        path=path,
        handle=handle,
        document=document,
        saved_file_identity=stamp or file_identity(path),
        last_operation=GuidedSessionOperationResultV1(
            status=status,
            message=message,
        ),
    )


def prepare_guided_session_document(
    session_id: str,
    players: tuple[session_api.SessionPlayerV1, ...],
    capture_mode: str,
    local_player_id: str | None,
) -> session_api.SessionPersistenceDocumentV1:
    created = session_api.create_session(
        session_id=session_id,
        players=players,
        capture_mode=capture_mode,
        local_player_id=local_player_id,
    )
    return session_api.build_session_persistence_document(created.value).value


def create_guided_session_v1(
    category_root: Path,
    *,
    handle: str,
    session_id: str,
    players: tuple[session_api.SessionPlayerV1, ...],
    capture_mode: str,
    local_player_id: str | None,
) -> GuidedSessionContextV1:
    document = prepare_guided_session_document(session_id, players, capture_mode, local_player_id)
    path = build_managed_item_storage_path_v1(
        category_root,
        family="sessions",
        product_id=session_id,
    )
    if os.path.lexists(path):
        raise FileExistsError("A managed Session already uses this Product identity.")
    saved = session_files.save_session_file(
        path,
        document,
        expected_content_fingerprint=None,
    ).value
    if saved.status != "saved":
        raise SkatMindInvariantError("New managed Session was not saved exactly once.")
    return _create_context(
        category_root=category_root,
        path=path,
        handle=handle,
        document=document,
        status="created",
        message="The Session was created and opened.",
    )


def import_guided_session_v1(
    category_root: Path,
    *,
    handle: str,
    document: dict[str, object],
) -> GuidedSessionContextV1:
    resumed = session_api.resume_session_document(document).value
    persistence = resumed.document
    path = build_managed_item_storage_path_v1(
        category_root,
        family="sessions",
        product_id=persistence.state.session_id,
    )
    if os.path.lexists(path):
        raise FileExistsError("A managed Session already uses this Product identity.")
    saved = session_files.save_session_file(
        path,
        persistence,
        expected_content_fingerprint=None,
    ).value
    if saved.status != "saved":
        raise SkatMindInvariantError("Imported managed Session was not saved exactly once.")
    return _create_context(
        category_root=category_root,
        path=path,
        handle=handle,
        document=persistence,
        status="imported",
        message="The Session was validated, imported, and opened.",
    )


def _load_selected_document(path):
    stamp = file_identity(path)
    document = session_files.load_session_file(path).value.document
    if file_identity(path) != stamp:
        raise ValueError("The selected Session file changed while opening.")
    return document, stamp


def open_guided_session_v1(
    category_root: Path,
    entry: DiscoveredManagedItemV1,
) -> GuidedSessionContextV1:
    if entry.summary.family != "sessions" or entry.summary.status != "available":
        raise ValueError("Only one available discovered Session can be opened.")
    validate_managed_direct_child_path_v1(
        category_root,
        entry.path,
        expected_kind="file",
    )
    loaded, stamp = _load_selected_document(entry.path)
    if loaded.state.session_id != entry.summary.semantic_product_id:
        raise ValueError("Managed Session identity changed after discovery.")
    return _create_context(
        category_root=category_root,
        path=entry.path,
        handle=entry.summary.handle,
        document=loaded,
        status="opened",
        stamp=stamp,
        message="The Session was opened.",
    )


def reload_guided_session_v1(context: GuidedSessionContextV1) -> GuidedSessionOperationResultV1:
    with context.lock:
        context.require_attached()
        context.operation_feedback.begin()
        validate_managed_direct_child_path_v1(
            context.category_root,
            context.path,
            expected_kind="file",
        )
        loaded, stamp = _load_selected_document(context.path)
        if loaded.state.session_id != context.state.session_id:
            raise ValueError("Managed Session identity changed on disk.")
        context.document = loaded
        context.saved_file_identity = stamp
        context.live.configure(None)
        context.generation += 1
        context.clear_execution()
        context.last_operation = GuidedSessionOperationResultV1(
            status="reloaded",
            message="The Session was reloaded; process-local Results were discarded.",
        )
        return context.last_operation


def _collect_current_checkpoint(
    *,
    state: session_api.SessionStateV1,
    checkpoints: tuple[session_api.SessionDecisionCheckpointV1, ...],
    export_options: session_api.SessionPositionExportOptionsV1,
) -> tuple[session_api.SessionDecisionCheckpointV1, ...]:
    return collect_session_decision_checkpoint_v1(
        state=state,
        export_options=export_options,
        decision_checkpoints=checkpoints,
    ).decision_checkpoints


def _persist_session_mutation(
    context: GuidedSessionContextV1,
    *,
    state: session_api.SessionStateV1,
    checkpoints: tuple[session_api.SessionDecisionCheckpointV1, ...],
    result_status: str,
    diagnostics: tuple[str, ...],
    verify_file_identity: bool = False,
) -> GuidedSessionOperationResultV1:
    context.require_attached()
    validate_managed_direct_child_path_v1(
        context.category_root,
        context.path,
        expected_kind="file",
    )
    persistence = session_api.build_session_persistence_document(
        state,
        decision_checkpoints=checkpoints,
    ).value
    guard = None
    carry_effort = os.path.lexists(recording_choices_path(context.path))
    if carry_effort or verify_file_identity:
        def guard(staged):
            if verify_file_identity and file_identity(context.path) != context.saved_file_identity:
                from .workflow_state import StaleFrontendWorkflowRevisionError
                raise StaleFrontendWorkflowRevisionError()
            if carry_effort:
                previous_game = game_identity(context.state)
                same_game = previous_game is None or previous_game == game_identity(state)
                advance_recording_choices(
                    context.path, staged, context.document.content_fingerprint,
                    persistence.content_fingerprint, (SESSION_GAME,) if same_game else ())

    status = save_cent_member_edit(context, persistence, before_replace=guard)
    if status is None and guard is not None:
        status = save_session_persistence_file_v1(context.path, persistence,
            expected_content_fingerprint=context.document.content_fingerprint,
            before_replace=guard).status
    if status is None:
        status = session_files.save_session_file(context.path, persistence,
            expected_content_fingerprint=context.document.content_fingerprint).value.status
    if status == "conflict":
        operation = GuidedSessionOperationResultV1(
            status="conflict",
            message="The Session changed on disk. Reload before retrying this edit.",
        )
    else:
        if context.live.effort is not None:
            old_game = game_identity(context.state)
            if old_game is not None and old_game != game_identity(state):
                context.live.configure(None)
        context.document = persistence
        context.saved_file_identity = file_identity(context.path)
        context.generation += 1
        context.clear_execution()
        operation = GuidedSessionOperationResultV1(
            status=result_status,
            message="The Session edit was persisted.",
            diagnostics=diagnostics,
        )
    context.last_operation = operation
    return operation


def apply_guided_session_command_v1(
    context: GuidedSessionContextV1,
    command: RecordingCommand,
    *,
    export_options: session_api.SessionPositionExportOptionsV1 | None = None,
) -> GuidedSessionOperationResultV1:
    options = export_options or default_session_position_export_options_v1()
    with context.lock:
        context.require_attached()
        attempt = context.operation_feedback.begin()
        checkpoints = context.decision_checkpoints
        if command.kind != "record_bid":
            checkpoints = _collect_current_checkpoint(
                state=context.state, checkpoints=checkpoints, export_options=options)
        result = session_api.apply_session_command(context.state, command)
        diagnostics = _diagnostic_messages(result.value)
        if result.value.status != "applied":
            operation = GuidedSessionOperationResultV1(
                status="rejected",
                message="The Session Command was rejected without changing the Session.",
                diagnostics=diagnostics,
                validation_diagnostics=result.value.diagnostics,
            )
            context.last_operation = operation
            return operation
        if command.kind != "record_bid":
            checkpoints = _collect_current_checkpoint(
                state=result.value.state, checkpoints=checkpoints, export_options=options)
        operation = _persist_session_mutation(
            context,
            state=result.value.state,
            checkpoints=checkpoints,
            result_status="applied",
            diagnostics=diagnostics,
            verify_file_identity=command.kind == "record_bid",
        )
        if operation.status == "applied" and not diagnostics:
            context.operation_feedback.publish(attempt, feedback_source(context),
                                                session_command_message(context, command))
        return operation


def apply_guided_session_edit_v1(
    context: GuidedSessionContextV1,
    edit: RecordingCommand | session_api.SessionCommandCorrectionV1,
) -> GuidedSessionOperationResultV1:
    if type(edit) is session_api.SessionCommandCorrectionV1:
        return correct_guided_session_command_v1(context, edit)
    return apply_guided_session_command_v1(context, edit)


def rewind_guided_session_v1(
    context: GuidedSessionContextV1,
    *,
    target_revision: int,
    export_options: session_api.SessionPositionExportOptionsV1 | None = None,
) -> GuidedSessionOperationResultV1:
    options = export_options or default_session_position_export_options_v1()
    with context.lock:
        context.require_attached()
        context.operation_feedback.begin()
        result = session_api.rewind_session(
            context.state,
            expected_revision=context.state.revision,
            target_revision=target_revision,
        )
        diagnostics = _diagnostic_messages(result.value)
        if result.value.status not in {"applied", "unchanged"}:
            operation = GuidedSessionOperationResultV1(
                status="rejected",
                message="The Session rewind was rejected without changing the Session.",
                diagnostics=diagnostics,
            )
            context.last_operation = operation
            return operation
        if result.value.status == "unchanged":
            operation = GuidedSessionOperationResultV1(
                status="unchanged",
                message="The Session already has the requested revision.",
            )
            context.last_operation = operation
            return operation
        checkpoints = _collect_current_checkpoint(
            state=result.value.state,
            checkpoints=context.decision_checkpoints,
            export_options=options,
        )
        return _persist_session_mutation(
            context,
            state=result.value.state,
            checkpoints=checkpoints,
            result_status="applied",
            diagnostics=diagnostics,
        )


def correct_guided_session_command_v1(
    context: GuidedSessionContextV1,
    correction: session_api.SessionCommandCorrectionV1,
    *,
    export_options: session_api.SessionPositionExportOptionsV1 | None = None,
) -> GuidedSessionOperationResultV1:
    options = export_options or default_session_position_export_options_v1()
    with context.lock:
        context.require_attached()
        attempt = context.operation_feedback.begin()
        checkpoints = context.decision_checkpoints
        source = session_api.rewind_session(
            context.state,
            expected_revision=context.state.revision,
            target_revision=correction.target_revision - 1,
        )
        bidding = correction.replacement_command.kind == "record_bid"
        if not bidding and source.value.status in {"applied", "unchanged"}:
            checkpoints = _collect_current_checkpoint(
                state=source.value.state,
                checkpoints=checkpoints,
                export_options=options,
            )
        result = session_api.correct_session_command(context.state, correction)
        diagnostics = _diagnostic_messages(result.value)
        if result.value.status not in {"applied", "partial", "unchanged"}:
            operation = GuidedSessionOperationResultV1(
                status="rejected",
                message="The Session correction was rejected without changing the Session.",
                diagnostics=diagnostics,
                validation_diagnostics=result.value.diagnostics,
            )
            context.last_operation = operation
            return operation
        if result.value.status == "unchanged":
            operation = GuidedSessionOperationResultV1(
                status="unchanged",
                message="The replacement Command is already retained.",
            )
            context.last_operation = operation
            return operation
        if not bidding:
            checkpoints = _collect_current_checkpoint(
                state=result.value.state,
                checkpoints=checkpoints,
                export_options=options,
            )
        operation = _persist_session_mutation(
            context,
            state=result.value.state,
            checkpoints=checkpoints,
            result_status=result.value.status,
            diagnostics=diagnostics,
            verify_file_identity=bidding,
        )
        if operation.status == "applied" and not diagnostics:
            command = correction.replacement_command
            message = (("correction", ()) if command.kind == "record_play"
                       else session_command_message(context, command))
            context.operation_feedback.publish(attempt, feedback_source(context), message)
        return operation


def execute_guided_session_position_v1(
    context: GuidedSessionContextV1,
    *,
    export_options: session_api.SessionPositionExportOptionsV1,
    execution_options: ExecutionOptionsV1,
    frontend_form_values: Mapping[str, str] | None = None,
) -> GuidedSessionOperationResultV1:
    with context.lock:
        context.require_attached()
        exported = session_api.export_session_position_request(
            context.state,
            export_options,
        )
        if exported.value.status != "available":
            operation = GuidedSessionOperationResultV1(
                status="unavailable",
                message="This Session is not ready for Position analysis.",
                diagnostics=_diagnostic_messages(exported.value),
            )
            context.last_operation = operation
            return operation
        checkpoints = _collect_current_checkpoint(
            state=context.state,
            checkpoints=context.decision_checkpoints,
            export_options=export_options,
        )
        if checkpoints != context.decision_checkpoints:
            persisted = _persist_session_mutation(
                context,
                state=context.state,
                checkpoints=checkpoints,
                result_status="applied",
                diagnostics=(),
            )
            if persisted.status == "conflict":
                return persisted
        source_generation = context.generation
        source_fingerprint = context.document.content_fingerprint
        request = exported.value.request
        attempt = context.begin_execution()
        publication = SessionPublication.capture(context)
    execution = execute_guided_frontend_analysis_v1(
        request,
        options=execution_options,
    )
    with context.lock:
        if (
            context.generation != source_generation
            or context.document.content_fingerprint != source_fingerprint
            or context.execution_attempt is not attempt
        ):
            operation = GuidedSessionOperationResultV1(
                status="stale",
                message="The Session changed while analysis ran; the stale Result was discarded.",
            )
        else:
            context.execution = execution
            context.publication = publication
            context.recorded_review_source = None
            if frontend_form_values is not None:
                from .analysis_controls import remember_controls, session_scope
                remember_controls(context, "session.analyze", session_scope(context),
                                  frontend_form_values)
            operation = GuidedSessionOperationResultV1(
                status="executed",
                message="Position analysis completed for the current Session revision.",
            )
        if not context.retired:
            context.last_operation = operation
        return operation


def execute_guided_session_historical_v1(
    context: GuidedSessionContextV1,
    *,
    execution_options: ExecutionOptionsV1,
    frontend_form_values: Mapping[str, str] | None = None,
) -> GuidedSessionOperationResultV1:
    with context.lock:
        context.require_attached()
        exported = session_api.export_session_historical_request(context.state)
        if exported.value.status != "available":
            operation = GuidedSessionOperationResultV1(
                status="unavailable",
                message="This Session is not ready for completed-game Review.",
                diagnostics=_diagnostic_messages(exported.value),
            )
            context.last_operation = operation
            return operation
        source_generation = context.generation
        source_fingerprint = context.document.content_fingerprint
        request = exported.value.request
        attempt = context.begin_execution()
        publication = SessionPublication.capture(context)
    execution = execute_guided_frontend_review_v1(
        request,
        options=execution_options,
    )
    with context.lock:
        if (
            context.generation != source_generation
            or context.document.content_fingerprint != source_fingerprint
            or context.execution_attempt is not attempt
        ):
            operation = GuidedSessionOperationResultV1(
                status="stale",
                message="The Session changed while Review ran; the stale Result was discarded.",
            )
        else:
            context.execution = execution
            context.publication = publication
            context.recorded_review_source = None
            if frontend_form_values is not None:
                from .analysis_controls import remember_controls, session_scope
                remember_controls(context, "session.review", session_scope(context),
                                  frontend_form_values)
            operation = GuidedSessionOperationResultV1(
                status="executed",
                message="Completed-game Review finished for the current Session revision.",
            )
        if not context.retired:
            context.last_operation = operation
        return operation


def build_guided_session_persistence_download_v1(
    context: GuidedSessionContextV1,
) -> bytes:
    with context.lock:
        context.require_attached()
        return _build_session_persistence_file_bytes_v1(context.document)
