"""Recorded Null outcomes, common coverage and strict original-result reconciliation."""

import copy
from dataclasses import replace

import pytest
from test_match_decision_analysis import _complete_workspace
from test_match_rollout_review import rollout_options
from test_whole_game_rollout_workflow import opening_request, run, without_time
from whole_game_rollout_oracle import synthetic_view

from skatmind.api.v1.schema_validation import validate_output_document
from skatmind.errors import SkatMindError
from skatmind.game_declaration import GameDeclaration
from skatmind.live_whole_game import evaluate_live_game
from skatmind.whole_game_rollout import evaluate_whole_game_rollout_v1
from skatmind.whole_game_rollout_contracts import WholeGameRolloutSettingsV1
from skatmind.whole_game_rollout_workflow import validate_retained_candidate_totals


@pytest.mark.parametrize("hand,ouvert,value", [
    (False, False, 23), (True, False, 35), (False, True, 46), (True, True, 59)])
@pytest.mark.parametrize("seed,partial,actor,winner", [(48, 1, "me", "SA"), (17, 0, "right", "C8")])
def test_recorded_variants_stop_at_real_trick_with_party_oriented_settlement(
        hand, ouvert, value, seed, partial, actor, winner):
    view, _, _ = synthetic_view(seed=seed, remaining=2, partial=partial, declarer=actor,
        public_players=("left", "right"), declaration=GameDeclaration("null",
            hand_game=hand, ouvert=ouvert, bid_value=value))
    view = replace(view, source="historical_decision_snapshot")
    settings = WholeGameRolloutSettingsV1(objective="complete_settlement", requested_worlds=3,
                                          random_seed=346)
    with pytest.raises(ValueError, match="current perspective"):
        evaluate_live_game(view, worlds=3, timeout_ms=5000)
    result = evaluate_whole_game_rollout_v1(view, settings)
    assert result.status == "complete" and result.tied_best_cards == (winner,)
    validate_retained_candidate_totals(result, view)
    for row in result.candidates:
        assert row.local_success_count == (3 if row.card == winner else 0)
        declarer_wins = (row.card == winner) == (actor == "me")
        assert row.total_declarer_tricks == (0 if declarer_wins else 3)
        assert row.total_local_game_score == (1 if actor == "me" else -1) * (
            3 * value if declarer_wins else -6 * value)
        assert row.total_local_card_point_margin is row.total_declarer_points is None
        assert row.total_defender_points is None
        assert row.to_dict()["mean_final_local_card_point_margin"] is None


def test_third_seat_known_winning_card_stops_after_root_and_actual_never_ranks():
    root = opening_request(objective="complete_settlement")
    root.update(game_type="null", hand=["CA", "C7", "D7", "H8", "HJ", "S10", "DQ", "S7",
                                        "S8", "D10"], current_trick=["CJ", "C10"],
                trick_leader="left", left_hand_size=9, right_hand_size=9,
                player_position="rearhand",
                actual_card_played="CA", bid_value=18, skat=[], skat_visibility="unknown")
    first = run(root)
    raw = first["whole_game_rollout_result"]
    assert raw["source"] == "historical_decision_snapshot"
    assert raw["policy"]["profile"] == "null_avoid_or_force_trick"
    ace = next(c for c in raw["candidates"] if c["card"] == "CA")
    assert (ace["total_declarer_tricks"], ace["total_defender_tricks"]) == (2, 0)
    assert ace["total_local_game_score"] == -92
    root["actual_card_played"] = "C7"
    assert without_time(run(root)["whole_game_rollout_result"]) == without_time(raw)
    comparison = first["whole_game_rollout_comparison"]
    assert comparison["total_local_card_point_margin_gap"] is None
    for field in ("total_local_card_point_margin", "total_declarer_points", "total_defender_points",
                  "mean_final_local_card_point_margin"):
        damaged = copy.deepcopy(first)
        damaged["whole_game_rollout_result"]["candidates"][0][field] = 0
        with pytest.raises(SkatMindError):
            validate_output_document(damaged)


@pytest.mark.parametrize("objective,bid,reason", [
    ("complete_settlement", None, "missing_terminal_utility_inputs"),
    ("complete_settlement", 24, "unsupported_null_overbid"),
    ("played_game_goal", 24, "completed"), ("played_game_goal", None, "completed")])
def test_explicit_goal_is_independent_of_settlement(objective, bid, reason, capsys):
    from skatmind.cli.presentation.position import print_analysis_result

    root = opening_request(objective=objective)
    root.update(game_type="null", bid_value=bid)
    document = run(root)
    result = document["whole_game_rollout_result"]
    assert result["objective"] == objective and result["stop_reason"] == reason
    if reason != "completed":
        assert result["ranked_cards"] == [] and result["work"]["sampled_worlds"] == 0
    else:
        assert all(c["mean_local_game_score"] is None for c in result["candidates"])
    print_analysis_result(document)
    printed = capsys.readouterr().out
    assert reason in printed and "point margin" not in printed


def test_match_null_original_admits_complete_comparison_and_exact_native_downloads():
    from skatmind.automatic_match_evidence import decode_match_source
    from skatmind.automatic_match_rollout_evidence import (
        build_match_rollout_capture_candidate,
        decode_match_rollout,
    )
    from skatmind.match_analysis_contracts import build_match_analysis_report_v1
    from skatmind.match_analysis_exports import build_match_report_result_export_v1
    from skatmind.match_decision_analysis import execute_match_decision_analysis_v1
    from skatmind.match_workspace_persistence_codec import (
        build_match_workspace_persistence_document_v1,
    )

    workspace = _complete_workspace(game_type="null")
    captured = []
    value = execute_match_decision_analysis_v1(workspace, match_position=3, decision_index=1,
        options=rollout_options(), execution_observer=lambda *args: captured.append(args))
    report = build_match_analysis_report_v1(value)
    candidate = build_match_rollout_capture_candidate(
        build_match_workspace_persistence_document_v1(workspace), report, *captured[0])
    retained = decode_match_rollout(candidate.objects[1], candidate.evidence,
        decode_match_source(candidate.objects[0], candidate.source))
    assert retained.comparison.report == report
    assert retained.download("result")[1] == build_match_report_result_export_v1(report).to_bytes()
    from skatmind.app_web.saved_match_analyses import render_saved_analysis

    for locale in ("en", "de"):
        page = render_saved_analysis(retained, "/matches/saved-analyses/original", locale)
        assert "candidate-comparison" in page and "/original/result.json" in page

    # Re-enter both native original validators. A self-consistent score mean or
    # valid schema vocabulary alone must not authenticate changed execution work.
    from skatmind.api.v1 import ResultDocumentV1
    from skatmind.automatic_session_rollout_validation import validate_native_rollout

    for field, corrupt in (("stop_reason", "cancelled"), ("source", "live_local_view"),
                           ("unique_sampled_worlds", 0), ("compatible_world_count", 0),
                           ("card_transitions", 0), ("total_defender_tricks", 100)):
        document = value.result.to_dict()["document"]
        raw = document["whole_game_rollout_result"]
        target = (raw["candidates"][0] if field == "total_defender_tricks" else
                  raw["work"] if field == "card_transitions" else raw)
        target[field] = corrupt
        with pytest.raises(ValueError):
            replace(value, result=ResultDocumentV1(workflow=value.result.workflow,
                                                   document=document))
        with pytest.raises(ValueError):
            validate_native_rollout(value.request.to_dict()["document"], document)


def test_exposure_after_first_trick_only_affects_later_null_decisions():
    from test_euroskat_completion_integration import EXPOSED, event, match

    from skatmind.match_decision_analysis import execute_match_decision_analysis_v1

    plays = (("player-a", "CA"), ("player-b", "DA"), ("player-c", "SA"))
    remaining = set(EXPOSED) - {"SA"}
    proposal = event("propose", "player-b")
    prefix = match(3, (proposal,), plays=plays)
    later = match(3, (proposal, event("expose", "player-c", count=3, cards=tuple(remaining))),
                  plays=(*plays, ("player-a", "CK")))
    def evaluate(workspace, index):
        return execute_match_decision_analysis_v1(workspace, match_position=3,
                                                  decision_index=index, options=rollout_options())
    first, unchanged = evaluate(prefix, 1), evaluate(later, 1)
    assert without_time(first.result.to_dict()["document"]["whole_game_rollout_result"]) == (
        without_time(unchanged.result.to_dict()["document"]["whole_game_rollout_result"]))
    following = evaluate(later, 4)
    assert set(following.request.document["exposed_declarer_cards"]) == remaining
    assert following.result.document["whole_game_rollout_result"]["status"] == "complete"


def test_stopped_null_runs_retain_no_unfinished_candidate_or_ranking():
    view, _, _ = synthetic_view(seed=48, remaining=2, partial=1,
        declaration=GameDeclaration("null"), public_players=("left", "right"))
    view = replace(view, source="historical_decision_snapshot")
    settings = WholeGameRolloutSettingsV1(random_seed=0, requested_worlds=3)
    one = evaluate_whole_game_rollout_v1(view, replace(settings, requested_worlds=1))
    for limited, expected, covered in (
            (replace(settings, max_preparation_work=1), "preparation_budget_exhausted", 0),
            (replace(settings, max_card_transitions=one.work.card_transitions + 1),
             "transition_budget_exhausted", 1)):
        stopped = evaluate_whole_game_rollout_v1(view, limited)
        validate_retained_candidate_totals(stopped, view)
        assert stopped.stop_reason == expected and stopped.completed_common_worlds == covered
        assert not stopped.ranked_cards and not stopped.tied_best_cards
        assert stopped.recommended_card is None
    ended, _, _ = synthetic_view(declaration=GameDeclaration("null"))
    assert ended.declarer_trick_count > 0
    ended = replace(ended, source="historical_decision_snapshot")
    unavailable = evaluate_whole_game_rollout_v1(ended, settings)
    validate_retained_candidate_totals(unavailable, ended)
    assert unavailable.stop_reason == "game_already_complete"
    assert not unavailable.work.sampled_worlds
