"""Exact-source private Card forms; Product save boundaries remain authoritative."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from contextlib import contextmanager

from skatmind.api.v1.session import files as session_files
from skatmind.errors import SkatMindValidationError
from skatmind.match_source_coordination import match_source_coordinator
from skatmind.match_workspace_persistence import load_match_workspace_file_v1
from skatmind.observed_trace_diagnostics import ObservedTraceError

from .managed_item_storage import validate_managed_direct_child_path_v1
from .operation_feedback import feedback_source
from .operation_feedback_mapping import session_batch_message
from .session_card_entry import (
    CardEntryError,
    prepare_session_card_candidate,
    project_session_card_task,
    validate_card_selection,
)
from .session_card_feedback import SessionCardFeedback, render_card_witness
from .session_frontend import _persist_session_mutation
from .whole_match_progress import file_identity
from .workflow_state import StaleFrontendWorkflowRevisionError

CARD_ENTRY_ROUTES = ("/sessions/cards", "/sessions/play", "/matches/cards")
MATCH_CARD_OPERATIONS = (
    "set_perspective_hand", "set_original_skat", "set_discarded_cards", "append_plays",
)
MATCH_EVIDENCE_FORMS = {
    "perspective_hand_selected": ("set_perspective_hand", "exact"),
    "perspective_hand_unknown": ("set_perspective_hand", "unknown"),
    "original_skat_selected": ("set_original_skat", "exact"),
    "original_skat_unknown": ("set_original_skat", "unknown"),
    "discarded_cards_selected": ("set_discarded_cards", "exact"),
    "discarded_cards_unknown": ("set_discarded_cards", "unknown"),
    "discarded_cards_empty": ("set_discarded_cards", "known_empty"),
}


class CardEntryConflict(StaleFrontendWorkflowRevisionError):
    def __init__(self, reason="stale"):
        super().__init__()
        self.reason = reason


def _token(key, material):
    data = json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, b"compact_card_entry\0" + data, hashlib.sha256).hexdigest()


def session_card_binding(context, task):
    return _token(context.review_selection_key, (
        context.handle, context.generation, context.document.to_dict(),
        task.kind, task.destination, task.player_id,
    ))


def match_card_binding(context, operation):
    game = context.workspace.slots[context.selected_position - 1].observed_game
    return _token(context.card_entry_key, (
        context.handle, context.position_generation, context.capture.content_fingerprint,
        context.workspace.to_dict(), context.selected_position,
        None if game is None else game.game_id, operation,
    ))


def _require_binding(supplied, expected):
    if type(supplied) is not str or not re.fullmatch(r"[0-9a-f]{64}", supplied):
        raise CardEntryError("binding", "card_selection")
    if not hmac.compare_digest(supplied, expected):
        raise CardEntryConflict()


def card_landing(active, *, session):
    if session:
        from .session_live_advice import control_binding
        token = control_binding(active, "next-card")
    else:
        token = match_card_binding(active, "append_plays")
    return "next-card-" + token


def card_redirect_guard(app, active, anchor, *, session):
    """Capture under the recording lock, including plays for which no advice was reserved."""
    source = match_source_coordinator(active.category_root).watch_source(active.path.name)
    epoch = source.generation
    stamp = active.saved_file_identity
    control = active.live.control_revision
    feedback = active.operation_feedback.attempt
    task = app.recording_task
    attempt = active.live.attempt

    def guard():
        with active.lock if session else active.capture.lock:
            managed = app.managed_stateful
            owner = managed.active_session if session else managed.active_match
            if (owner is not active or active.retired or task != app.recording_task
                    or card_landing(active, session=session) != anchor
                    or active.live.control_revision != control or active.live.attempt is not attempt
                    or active.operation_feedback.attempt is not feedback
                    or file_identity(active.path) != stamp or source.generation != epoch):
                raise ValueError("The recorded card position changed before redirect.")
            if session and attempt is not None and attempt.authority is not None:
                if not attempt.authority.current(app.managed_home.root, attempt.document):
                    raise ValueError("The round changed before redirect.")
            try:
                _fresh(active, session=session)
            except CardEntryConflict as error:
                raise ValueError("The saved recording changed before redirect.") from error
    return guard


def _fresh(context, *, session):
    try:
        validate_managed_direct_child_path_v1(
            context.category_root, context.path, expected_kind="file")
        loaded = (session_files.load_session_file(context.path).value.document if session
                  else load_match_workspace_file_v1(context.path).document)
        fresh = (loaded == context.document if session else
                 loaded.workspace == context.workspace
                 and loaded.content_fingerprint == context.capture.content_fingerprint)
    except (OSError, ValueError, SkatMindValidationError):
        fresh = False
    if not fresh:
        raise CardEntryConflict("file_changed")


def _cards(values):
    raw = values.get("cards", ())
    return (raw,) if isinstance(raw, str) else raw


def dispatch_card_entry(app, route, values):
    """Lifecycle gate -> Product lock -> short active-identity check; no app-locked I/O."""
    session = route.startswith("/sessions/")
    managed = app.managed_stateful
    gate = managed.session_lifecycle_lock if session else managed.match_lifecycle_lock
    with gate:
        with app.lock:
            active = managed.active_session if session else managed.active_match
        if active is None:
            raise CardEntryConflict()
        with active.lock if session else active.capture.lock:
            with app.lock:
                if values.get("managed_handle") != active.handle:
                    raise CardEntryConflict()
            if session:
                return _session_entry(active, route, values)
            return _match_entry(active, values)


def _session_entry(active, route, values):
    active.require_attached()
    previous_revision = active.state.revision
    if set(values) - {"managed_handle", "card_selection", "cards"}:
        raise CardEntryError("fields", "cards")
    task = project_session_card_task(active.state)
    if task is None:
        raise CardEntryConflict()
    _require_binding(values.get("card_selection"), session_card_binding(active, task))
    if (route == "/sessions/play") != (task.kind == "record_play"):
        raise CardEntryConflict()
    _fresh(active, session=True)
    if route == "/sessions/play" and file_identity(active.path) != active.saved_file_identity:
        raise CardEntryConflict("file_changed")
    attempt = active.operation_feedback.begin()
    try:
        candidate = prepare_session_card_candidate(
            active.state, active.decision_checkpoints, _cards(values), task=task)
    except CardEntryError as error:
        if error.witness is not None:
            error.feedback = SessionCardFeedback(selection=values["card_selection"],
                                                route=route, witness=error.witness)
        raise
    try:
        result = _persist_session_mutation(
            active, state=candidate.state, checkpoints=candidate.checkpoints,
            result_status="applied", diagnostics=(), verify_file_identity=route == "/sessions/play")
    except StaleFrontendWorkflowRevisionError as error:
        raise CardEntryConflict("file_changed") from error
    except OSError as error:
        raise CardEntryConflict("save_failed") from error
    if result.status == "conflict":
        raise CardEntryConflict("file_changed")
    commands = tuple(record.command for record in active.state.command_log[previous_revision:])
    active.operation_feedback.publish(attempt, feedback_source(active),
                                      session_batch_message(active, task, commands))
    return "/sessions/current#session-recording"


def resolve_session_card_feedback(active, feedback, locale):
    """Caller holds the Session lock; no labels or witness links before source checks."""
    if active is None or active.retired:
        return None
    task = project_session_card_task(active.state)
    if task is None or (feedback.route == "/sessions/play") != (task.kind == "record_play"):
        return None
    try:
        _require_binding(feedback.selection, session_card_binding(active, task))
        _fresh(active, session=True)
    except (CardEntryError, CardEntryConflict):
        return None
    return render_card_witness(feedback.witness, active.state.players, locale)


def _apply_match_cards(active, payload):
    """Caller owns the capture lock. Check the play source before carrying saved effort."""
    from .match_frontend import apply_unified_match_operation_v1

    with guarded_match_replacement(active):
        return apply_unified_match_operation_v1(active, payload)


@contextmanager
def guarded_match_replacement(active):
    """Keep the saved file identity check inside the final replacement boundary."""
    expected = active.saved_file_identity
    before_replace = active.capture.before_replace

    def guard(staged, previous, document):
        if file_identity(active.path) != expected:
            raise CardEntryConflict("file_changed")
        if before_replace is not None:
            before_replace(staged, previous, document)

    active.capture.before_replace = guard
    try:
        yield
    finally:
        active.capture.before_replace = before_replace


def _match_entry(active, values):
    operation = values.get("operation")
    if operation not in MATCH_CARD_OPERATIONS:
        raise CardEntryError("fields")
    allowed = {"managed_handle", "card_selection", "operation", "cards"}
    mode = values.get("card_evidence_mode")
    if operation != "append_plays":
        if "card_evidence_form" in values:
            allowed.add("card_evidence_form")
            intent = MATCH_EVIDENCE_FORMS.get(values["card_evidence_form"])
            if intent is None or intent[0] != operation:
                raise CardEntryError("fields")
            mode = intent[1]
            if mode != "exact":
                allowed.remove("cards")
        else:
            allowed.add("card_evidence_mode")
    if set(values) - allowed:
        raise CardEntryError("fields")
    _require_binding(values.get("card_selection"), match_card_binding(active, operation))
    _fresh(active, session=False)
    cards = _cards(values)
    if operation == "append_plays":
        if file_identity(active.path) != active.saved_file_identity:
            raise CardEntryConflict("file_changed")
        validate_card_selection(cards, capacity=1)
    elif cards:
        validate_card_selection(cards, capacity=32 if mode == "exact" else
                                10 if operation == "set_perspective_hand" else 2)
    if operation != "append_plays":
        permitted = ("unknown", "exact", "known_empty") if operation == "set_discarded_cards" else (
            "unknown", "exact")
        if mode not in permitted:
            raise CardEntryError("mode", "card_evidence_mode")
        if mode == "exact" and len(cards) != (10 if operation == "set_perspective_hand" else 2):
            raise CardEntryError("match_count_" + operation.removeprefix("set_"))
    payload = {"operation": operation, "match_position": str(active.selected_position),
               "expected_revision": str(active.workspace.revision), "cards": cards}
    if operation != "append_plays":
        payload["card_evidence_mode"] = mode
    try:
        result = _apply_match_cards(active, payload)
    except OSError as error:
        raise CardEntryConflict("save_failed") from error
    except (ObservedTraceError, CardEntryConflict):
        raise
    except ValueError as error:
        if operation == "append_plays":
            raise
        # A concrete accepted overlap can explain this rejection, but cannot
        # replace domain validation or turn a stale/persistence conflict into it.
        _require_binding(values.get("card_selection"), match_card_binding(active, operation))
        _fresh(active, session=False)
        from .match_evidence_feedback import rejected_evidence_witness

        rejected = CardEntryError("evidence_conflict")
        if mode == "exact":
            rejected.feedback = rejected_evidence_witness(active, values)
        raise rejected from error
    if result.http_status == 409:
        raise CardEntryConflict("file_changed")
    if result.http_status != 200:
        raise CardEntryError("evidence_conflict" if operation != "append_plays" else "ownership")
    return f"/matches/position/{active.selected_position}#match-recording"
