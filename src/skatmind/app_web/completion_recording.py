"""Guarded recording of observed actions, separate from ordinary card submission."""

from skatmind.euroskat_observation import EuroSkatObservation
from skatmind.match_capture_game_updates import rebuild_match_capture_game_v1
from skatmind.match_source_coordination import match_source_coordinator
from skatmind.match_workspace_operations import set_match_workspace_observed_game_v1
from skatmind.session_commands import RecordSessionObservationCommandV4
from skatmind.session_transitions import apply_session_command_v1

from .card_entry_http import CardEntryConflict, _fresh, _require_binding, guarded_match_replacement
from .compact_declaration_http import declaration_binding
from .session_card_entry import CardEntryError
from .session_frontend import (
    _collect_current_checkpoint,
    _persist_session_mutation,
    default_session_position_export_options_v1,
)
from .whole_match_progress import file_identity


def observation_binding(active, session):
    marker = "session-observation" if session else "match-observation"
    return declaration_binding(active, marker, active.saved_file_identity)


def save_observation(active, values, *, session, live_page):
    if not live_page or values.get("managed_handle") != active.handle:
        raise CardEntryConflict()
    _require_binding(values.get("selection"), observation_binding(active, session))
    _fresh(active, session=session)
    if active.saved_file_identity != file_identity(active.path):
        raise CardEntryConflict("file_changed")
    if set(values) - {
        "selection",
        "managed_handle",
        "observation_form",
        "player_id",
        "play_count",
        "proposal",
        "cards",
    }:
        raise CardEntryError("fields")
    cards = values.get("cards", ())
    try:
        event = EuroSkatObservation(
            action=values["observation_form"],
            play_count=int(values.get("play_count", "")),
            player_id=values.get("player_id"),
            proposal=int(values["proposal"]) if "proposal" in values else None,
            cards=(cards,) if isinstance(cards, str) else tuple(cards),
        )
        if session:
            result = apply_session_command_v1(
                active.state,
                RecordSessionObservationCommandV4(
                    expected_revision=active.state.revision, observation=event
                ),
            )
            if result.status != "applied":
                raise ValueError(result.diagnostics[0].message)
            checkpoints = _collect_current_checkpoint(
                state=result.state,
                checkpoints=active.decision_checkpoints,
                export_options=default_session_position_export_options_v1(),
            )
            saved = _persist_session_mutation(
                active,
                state=result.state,
                checkpoints=checkpoints,
                result_status="applied",
                diagnostics=(),
                verify_file_identity=True,
            )
            if saved.status != "applied":
                raise CardEntryConflict("file_changed")
            return "/sessions/current#observed-completion"
        workspace = active.workspace
        game = workspace.slots[active.selected_position - 1].observed_game
        if game is None or event.play_count != len(game.plays):
            raise CardEntryConflict()
        candidate = rebuild_match_capture_game_v1(
            workspace, game, observations=(*game.observations, event)
        )
        change = set_match_workspace_observed_game_v1(
            workspace, candidate, expected_revision=workspace.revision
        )
        with match_source_coordinator(active.category_root).lock, guarded_match_replacement(active):
            if active.capture.save_candidate(change.workspace) != "saved":
                raise CardEntryConflict("file_changed")
            active.saved_file_identity = file_identity(active.path)
        active.capture.report_store.clear()
        active.live.invalidate()
        active.recovery.clear()
        active.transfer_notice = None
        active.operation_feedback.begin()
        return f"/matches/position/{active.selected_position}#observed-completion"
    except CardEntryConflict:
        raise
    except ValueError as error:
        raise CardEntryError("evidence_conflict") from error
