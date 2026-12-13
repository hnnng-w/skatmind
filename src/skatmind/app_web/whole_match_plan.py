"""Inventory of recorded plays by actor. Only before-card evidence decides eligibility."""

from dataclasses import dataclass

from skatmind.match_analysis_contracts import MatchDecisionAnalysisOptionsV1
from skatmind.match_decision_review_preparation import (
    _build_match_decision_states_from_reconstruction_v1,
)
from skatmind.match_observed_reconstruction import build_match_observed_game_reconstruction_v1
from skatmind.match_workspace_contracts import _validate_match_workspace_with_traces_v1
from skatmind.rollout_derivation import missing_declaration_inputs


@dataclass(frozen=True, slots=True)
class OwnPlay:
    position: int
    decision: int
    actual: str
    reason: str
    missing: tuple[str, ...]

    @property
    def key(self):
        return f"{self.position}:{self.decision}"

    def options(self, settings, supplements):
        if self.reason:
            return None
        supplied = {}
        if settings.objective == "complete_settlement":
            for name in self.missing:
                if name not in supplements:
                    return None
                supplied[name] = supplements[name]
        return MatchDecisionAnalysisOptionsV1(recommendation_method="whole_game_rollout",
            rollout_settings=settings, settlement_supplements=supplied, use_profile_presets=False)


def review_player(workspace, player_id=None):
    definition = workspace.match_definition
    if player_id is None:
        return definition.perspective_player_id
    if player_id not in {p.player_id for p in definition.participants}:
        raise ValueError("Expected a Match participant.")
    return player_id


def plays_by_player(workspace, game_position=None):
    if game_position is None:
        slots = workspace.slots
        traces = dict(_validate_match_workspace_with_traces_v1(workspace))
    else:
        if type(game_position) is not int or not 1 <= game_position <= len(workspace.slots):
            raise ValueError("Expected a recorded Match game position.")
        slots = (workspace.slots[game_position - 1],)
        traces = {}
    rows = {p.player_id: [] for p in workspace.match_definition.participants}
    for slot in slots:
        game = slot.observed_game
        if game is None:
            continue
        reconstruction = build_match_observed_game_reconstruction_v1(
            game, validated_trace=traces.get(slot.match_position))
        trace = reconstruction.trace
        snapshots, skips, _ = _build_match_decision_states_from_reconstruction_v1(
            reconstruction, source_played_at=workspace.match_definition.played_at)
        by_index = {s.decision_index: s for s in snapshots}
        skipped = {s.decision_index: s.reason for s in skips}
        for play in trace.plays:
            reason = skipped.get(play.decision_index, "")
            missing = ()
            if not reason:
                state = by_index[play.decision_index].visible_state
                # This snapshot has the exact, shrinking playable hand, not an editor's
                # candidate list. Actor has played exactly once per completed trick.
                if len(state.own_hand) != 10 - len(state.completed_tricks):
                    raise ValueError("Expected the full decision-time hand.")
                if state.legal_cards == (play.card,):
                    reason = "forced"
                else:
                    missing = missing_declaration_inputs(state.game_type, state.declaration)
            rows[play.player_id].append(OwnPlay(slot.match_position, play.decision_index,
                                                play.card, reason, missing))
    return {player: tuple(plays) for player, plays in rows.items()}


def own_plays(workspace, game_position=None, player_id=None):
    actor = review_player(workspace, player_id)
    return plays_by_player(workspace, game_position)[actor]
