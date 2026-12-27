"""Role and prefix regressions through Match, Immediate and rolling evaluation."""

import hashlib
import json
from copy import deepcopy
from dataclasses import replace

import pytest
from test_effective_opponent_policy import build_cautious_profile
from test_historical_game import build_historical_input
from test_match_historical_analysis import _profile_snapshot, _strict_workspace
from test_match_player_statistics_context import _capture_with_snapshots
from test_match_workspace_contracts import _observed_game, _set_game
from test_rolling_opponent_policy_evaluation import build_concession_from_game, serialize
from test_training_dataset import build_training_input

import skatmind.simulation as simulation
from skatmind.api.v1 import ExecutionOptionsV1, execute_document
from skatmind.api.v1.schema_validation import validate_output_document
from skatmind.automatic_historical_validation import _validate_match_profiles
from skatmind.effective_opponent_policy import build_effective_opponent_policy_settings
from skatmind.errors import SkatMindInvariantError, SkatMindSchemaError
from skatmind.game_declaration import GameDeclaration
from skatmind.game_state import GameState
from skatmind.historical_decision_snapshot import build_historical_decision_snapshots
from skatmind.historical_game_review import _build_profile_application_counts
from skatmind.historical_information_set_search_review import (
    build_historical_information_set_search_effective_policy_settings_v1,
)
from skatmind.historical_opponent_profile_binding import (
    resolve_historical_opponent_profile_bindings,
)
from skatmind.information_set_search_policy import (
    is_information_set_fixed_policy_supported_for_actor_v1,
)
from skatmind.information_set_search_workflow import build_information_set_search_policy_settings_v1
from skatmind.input_loader import (
    build_historical_game_from_document,
    build_opponent_statistics_from_document,
)
from skatmind.match_analysis_contracts import MatchHistoricalAnalysisOptionsV1
from skatmind.match_decision_analysis import (
    MatchDecisionAnalysisOptionsV1,
    _reconcile_profile_summary,
    build_match_decision_position_request_v1,
    execute_match_decision_analysis_v1,
)
from skatmind.match_historical_analysis import execute_match_historical_analysis_v1
from skatmind.match_profile_context import PreviousProfileRules
from skatmind.match_workspace_contracts import create_match_workspace_v1
from skatmind.observed_game_trace import ObservedPlayV1
from skatmind.opponent_statistics import build_opponent_statistics_input
from skatmind.training_dataset import build_training_dataset_input

GRAND = [
    ("CA", "C8", "player-b", "C10"),
    ("C8", "CA", "player-a", "C10"),
    ("CA", "C8", "player-a", "C7"),
    ("C8", "CA", "player-b", "C7"),
]


@pytest.mark.parametrize(("lead", "candidate", "declarer", "expected"), GRAND)
def test_immediate_third_hand(lead, candidate, declarer, expected):
    local = declarer == "player-b"
    state = GameState(
        "grand", "declarer" if local else "defender", [candidate], [lead],
        trick_leader="right", declarer_player="me" if local else "right",
    )
    assert simulation.complete_trick_after_candidate_card(
        state, candidate, ["C7", "C10"], [],
        opponent_response_policy_by_player={"left": "basic_defender_response"},
    ) == [lead, candidate, expected]
    assert state.current_trick == [lead]


def _target(lead, second, declarer, observed="C7"):
    deck = (
        [lead] + "CK CQ CJ C9 SA S10 SK SQ SJ".split()
        + [second] + "S9 S8 S7 HA H10 HK HQ HJ H9".split()
        + "C7 C10 H8 H7 DA D10 DK DQ DJ D9 D8 D7".split()
    )
    if observed == "C10":
        deck[20:22] = ["C10", "C7"]
    game = build_historical_input(deck=deck, declarer_player_id=declarer, hand_game=True)
    if observed == "C10":
        game["players"][2]["initial_hand"][:2] = ["C7", "C10"]
    return dict(game, played_at="2026-02-01T00:00:00Z")


def rolling_input():
    source = dict(build_historical_input(), played_at="2026-01-01T00:00:00Z")
    targets = [_target(*row[:3]) for row in GRAND] + [_target(*GRAND[1][:3], "C10")]
    data = build_training_input([source] * 100 + targets, ["train"] * 100 + ["test"] * 5)
    for record in data["records"]:
        record["provenance"]["collected_at"] = "2026-03-01T00:00:00Z"
    return data


@pytest.fixture(scope="module")
def rolling():
    return serialize(build_training_dataset_input(rolling_input()))


@pytest.mark.parametrize("index", range(5))
def test_rolling_third_hand(rolling, index):
    row = rolling["target_games"][index]["decisions"][2]
    assert set(row["legal_cards"]) == {"C7", "C10"}
    prediction = row["profile_prediction"]
    expected = GRAND[index if index < 4 else 1][3]
    assert prediction["predicted_card"] == expected
    assert prediction["preferred_cards"] == [expected]
    assert prediction["exact_card_match"] == (row["actual_card"] == expected)
    assert prediction["preferred_card_match"] == prediction["exact_card_match"]
    assert row["preferred_comparison_outcome"] == (
        "baseline_only", "baseline_only", "both_match", "both_match", "profile_only"
    )[index]


def test_rolling_role_and_denominators(rolling):
    coverage = rolling["coverage"]
    assert coverage["target_decisions"] == 150
    assert coverage["decisions_with_role_inapplicable_profile"] == 30
    assert rolling["baseline_results"]["decision_count"] == 150
    paired = rolling["actionable_profile_paired_results"]
    assert coverage["decisions_requiring_explicit_selection"] == 50
    assert paired["paired_decision_count"] == 70
    for metric in ("exact", "preferred"):
        assert paired[f"{metric}_comparison_outcome_counts"] == {
            "both_match": 22, "profile_only": 11, "baseline_only": 10, "neither_match": 27,
        }
        assert paired[f"profile_{metric}_card_match_rate"] == pytest.approx(100 * 33 / 70)
        assert paired[f"baseline_{metric}_card_match_rate"] == pytest.approx(100 * 32 / 70)
    for name, rows in rolling["breakdowns"].items():
        expected = 70 if name == "by_actionable_profile_preset" else 150
        assert sum(row["coverage_count"] for row in rows) == expected
        assert sum(row["actionable_paired_count"] for row in rows) == 70
    assert [g["actionable_profile_paired_results"]["paired_decision_count"]
            for g in rolling["target_games"]] == [20, 10, 10, 20, 10]
    for game in rolling["target_games"]:
        assert game["as_of_source_game_count"] == 100
        excluded = [d for d in game["decisions"] if d["acting_player_id"] == "player-a"
                    and d["acting_side"] == "declarer"]
        if excluded:
            assert len(excluded) == 10
            assert {row["decision_phase"] for row in excluded} == {"lead", "response"}
        for row in game["decisions"]:
            assert row["baseline_prediction"]["policy_preset"] == "simple_lowest"
            if row in excluded or row["acting_player_id"] == "player-b":
                assert row["actionable_profile_preset"] == (
                    "cautious_defender" if row in excluded else "aggressive_points"
                )
                assert row["profile_derivation_status"] == "actionable"
                assert row["profile_prediction_unavailable_reason"] == (
                    "role_inapplicable" if row in excluded else "explicit_selection_required"
                )
                assert row["profile_prediction"] is None
                assert row["preferred_comparison_outcome"] == "not_available"
                assert row["exact_comparison_outcome"] == "not_available"
            else:
                assert row["profile_prediction"] is not None


def sd_workspace(wins):
    snapshot = _profile_snapshot("c", "cautious_defender")
    record = build_opponent_statistics_input({"schema_version": 1, "records": [{
        "player_id": "player-c", "games_played": 1000,
        "source": {"source_name": "EuroSkat", "source_player_id": "platform-c",
                   "source_type": "online_platform", "captured_at": "2026-07-23T10:00:00Z"},
        "exact_counts": {
            "solo_games_played": 300, "solo_games_won": 252, "solo_hand_games": 24,
            "suit_games": 210, "grand_games": 60, "null_games": 30,
            "defender_games_played": 700, "defender_games_won": wins,
        },
        "statistics": {
            "solo_games_played_percent": 30, "solo_games_won_percent": 84,
            "solo_hand_percent": 8, "suit_games_percent": 70, "grand_games_percent": 20,
            "null_games_percent": 10, "defender_games_played_percent": 70,
            "defender_games_won_percent": wins * 100 / 700,
        },
    }]}).records[0]
    definition = replace(_capture_with_snapshots(
        snapshots=(None, None, replace(snapshot, statistics_record=record))
    ), perspective_player_id="player-b")
    cards = "HA H10 H9 H7 CJ HQ D9 DQ D10 S8 S10 SK SQ".split()
    game = _observed_game(
        definition, match_position=3, declarer_player_id="player-c",
        perspective_initial_hand="SQ D9 CK C9 DK S10 H10 CJ C7 SA".split(),
        declaration=GameDeclaration(game_type="clubs", hand_game=False, bid_value=18),
        plays=tuple(ObservedPlayV1(decision_index=i, player_id=f"player-{actor}",
                                   card=card, decision_timecode=None)
                    for i, (actor, card) in enumerate(zip("abcabcbcaabcb", cards, strict=True), 1)),
    )
    return _set_game(create_match_workspace_v1(definition), game)


def test_match_declarer_at_defensive_cutoff(monkeypatch):
    calls = []
    original = simulation.choose_opponent_response_card_by_policy

    def observe(**kwargs):
        calls.append(kwargs["policy"])
        return original(**kwargs)

    monkeypatch.setattr(simulation, "choose_opponent_response_card_by_policy", observe)
    results = []
    for wins in (363, 364):
        result = execute_match_decision_analysis_v1(
            sd_workspace(wins), match_position=3, decision_index=13,
            options=MatchDecisionAnalysisOptionsV1(
                immediate_sample_count=100, immediate_random_seed=38001, use_profile_presets=True,
            ),
        )
        doc = result.result.to_dict()["document"]
        results.append(doc["analysis_report"])
        assert result.profile_binding.left_opponent_player_id == "player-c"
        side = doc["opponent_profile_application_summary"]["left"]
        assert side["external_profile"]["actionable_policy_preset"] == (
            "cautious_defender" if wins == 364 else None
        )
        assert side["not_applied_reason"] == (
            "role_inapplicable" if wins == 364 else "neutral_profile"
        )
        assert side["applied_policy_preset"] is None
        assert doc["recommendation"]["card"] == "SA"
    assert not calls
    assert results[0] == results[1]
    values = {row["card"]: row["expected_point_swing"] for row in results[0]}
    assert values["SA"] == pytest.approx(3.86)
    assert values["CK"] == pytest.approx(2.47)


@pytest.mark.parametrize("data", [{}, {"player_role": "defender", "declarer_player": "left"}])
def test_sparse_fallback_preserves_basic_winning_play(data):
    settings = build_effective_opponent_policy_settings(
        dict(data, use_profile_presets=True), left_player_profile=build_cautious_profile(),
    )
    assert settings.immediate_response_policy_by_player is None
    state = GameState("grand", "defender", ["C9"], [], declarer_player="left")
    play = simulation.complete_trick_after_candidate_card
    assert play(state, "C9", ["C7", "CA"], ["C8"])[1] == "CA"
    assert play(state, "C9", ["C7", "CA"], ["C8"],
                opponent_response_policy_by_player={"left": "lowest_point"})[1] == "C7"


@pytest.mark.parametrize(("game", "candidate", "left", "right", "index", "reply"), [
    ("grand", "C8", "CA", ["C7", "C10"], 1, "C10"),
    ("grand", "CA", "C8", ["C7", "C10"], None, "C7"),
    ("grand", "DJ", "SJ", ["HJ", "CJ"], 1, "HJ"),
    ("clubs", "SA", "C9", ["CQ", "C7"], 1, "C7"),
    ("grand", "C8", "C9", ["C10", "CA"], 1, "C10"),
    ("grand", "C8", "CA", ["HA", "S10"], 1, "HA"),
    ("null", "C8", "CA", ["C7", "C10"], 1, "C10"),
])
def test_recompute_after_left_reply(monkeypatch, game, candidate, left, right, index, reply):
    seen = []
    choose = simulation.choose_opponent_response_card_by_policy

    def observe(**kwargs):
        seen.append(kwargs["partner_index"] if kwargs["partner_currently_winning"] else None)
        return choose(**kwargs)

    monkeypatch.setattr(simulation, "choose_opponent_response_card_by_policy", observe)
    state = GameState(game, "declarer", [candidate], [])
    policies = dict.fromkeys(("left", "right"), "basic_defender_response")
    assert simulation.complete_trick_after_candidate_card(
        state, candidate, [left], right.copy(), opponent_response_policy_by_player=policies,
    ) == [candidate, left, reply]
    assert seen == [None, index]


def test_first_partner_and_legacy_or_complete_prefixes():
    play = simulation.complete_trick_after_candidate_card
    state = GameState("grand", "defender", ["CA"], [], declarer_player="right")
    policies = dict.fromkeys(("left", "right"), "basic_defender_response")
    assert play(state, "CA", ["C7", "C10"], ["C9"],
                opponent_response_policy_by_player=policies) == ["CA", "C10", "C9"]
    second = replace(state, hand=["C8"], current_trick=["CA"])
    assert play(second, "C8", [], ["C7", "C10"],
                opponent_response_policy_by_player=policies) == ["CA", "C8", "C7"]
    third = replace(second, current_trick=["CA", "C7"], trick_leader="left")
    assert play(third, "C8", [], [], opponent_response_policy_by_player=policies) == [
        "CA", "C7", "C8"
    ]


def test_only_inapplicable_actor_has_zero_paired_coverage():
    raw = rolling_input()
    raw["records"] = raw["records"][:100] + [raw["records"][101]]
    target = raw["records"][-1]
    target["historical_game"] = build_concession_from_game(target["historical_game"], 1)
    result = serialize(build_training_dataset_input(raw))
    paired = result["actionable_profile_paired_results"]
    assert result["coverage"]["decisions_with_role_inapplicable_profile"] == 1
    assert paired["paired_decision_count"] == 0
    assert paired["profile_preferred_card_match_rate"] is None
    assert paired["exact_card_rate_delta_percentage_points"] is None
    assert result["baseline_results"]["decision_count"] == 1
    assert result["breakdowns"]["by_actionable_profile_preset"] == []
    validate_output_document({"input_file": "synthetic.json",
                              "rolling_opponent_policy_evaluation_summary": result})


def test_role_exclusion_keeps_explicit_policies_and_strict_search_restrictions():
    settings = build_effective_opponent_policy_settings(
        {"player_role": "defender", "declarer_player": "right",
         "opponent_policy_preset": "cautious_defender", "use_profile_presets": True},
        right_player_profile=build_cautious_profile(),
        left_opponent_response_policy_override="highest_point",
    )
    assert settings.role_inapplicable == ("right",)
    assert settings.right_response_source == settings.right_lead_source == "input_explicit"
    assert settings.immediate_response_policy_by_player == {
        "left": "highest_point", "right": "basic_defender_response",
    }
    assert not is_information_set_fixed_policy_supported_for_actor_v1(
        actor_player="right", declarer_player="right",
        policy_settings=build_information_set_search_policy_settings_v1(settings),
    )


def test_live_precedence_and_retained_reference_checks():
    workspace = sd_workspace(364)
    prepared = build_match_decision_position_request_v1(
        workspace, match_position=3, decision_index=13,
        options=MatchDecisionAnalysisOptionsV1(
            immediate_sample_count=1, immediate_random_seed=3, use_profile_presets=True,
        ),
    )
    root = prepared.request.to_dict()["document"]
    root.pop("actual_card_played")
    root["analysis_mode"] = "live_decision"
    root["use_profile_presets"] = True
    external = prepared.external_documents
    opts = ExecutionOptionsV1(
        workflow_options={"left_opponent_player_id": "player-c",
                          "left_opponent_lead_policy_override": "highest_point"},
        opponent_statistics_document=external.opponent_statistics_to_dict(),
        opponent_statistics_reference="synthetic",
    )
    for manual in (False, True):
        if manual:
            root["left_player_profile"] = {"games_played": 1000, "solo_rate": 0.2,
                                           "defender_win_rate": 0.8}
        doc = execute_document(root, options=opts).result.to_dict()["document"]
        row = doc["opponent_profile_application_summary"]["left"]
        assert row["effective_lead_policy"] == "highest_point"
        assert row["effective_response_policy"] == "lowest_point"
        assert row["application_status"] == (
            "manual_profile_precedence" if manual else "role_inapplicable"
        )
    result = execute_match_decision_analysis_v1(
        workspace, match_position=3, decision_index=13,
        options=MatchDecisionAnalysisOptionsV1(
            immediate_sample_count=1, immediate_random_seed=3, use_profile_presets=True,
        ),
    )
    doc = result.result.to_dict()["document"]
    _reconcile_profile_summary(doc, prepared, retained=True)
    summary = doc["opponent_profile_application_summary"]
    reference = summary["statistics_input_file"]
    assert reference.endswith(":defender-context-v2")
    for bad in (reference.removesuffix(":defender-context-v2"), reference + ":wrong"):
        summary["statistics_input_file"] = bad
        with pytest.raises(SkatMindInvariantError):
            _reconcile_profile_summary(doc, prepared, retained=True)
    summary["statistics_input_file"] = reference
    summary["left"]["applied_policy_preset"] = "cautious_defender"
    with pytest.raises(SkatMindSchemaError):
        validate_output_document(doc)


def _all_cautious():
    snapshots = tuple(_profile_snapshot(c, "cautious_defender") for c in "abc")
    return _strict_workspace(definition=_capture_with_snapshots(snapshots=snapshots))


@pytest.mark.parametrize("method", ["auto", "bounded_search", "information_set_search"])
def test_real_routes_and_effective_fixed_settings(method):
    auto = method == "auto"
    result = execute_match_decision_analysis_v1(
        sd_workspace(364) if auto else _all_cautious(),
        match_position=3, decision_index=13 if auto else 28,
        options=MatchDecisionAnalysisOptionsV1(
            recommendation_method=method, immediate_sample_count=1, immediate_random_seed=1,
            search_random_seed=7, use_profile_presets=True,
        ),
    )
    doc = result.result.to_dict()["document"]
    route = doc["recommendation_method_summary"]
    assert route["search_attempted"] and route["fallback_used"] == auto
    assert doc["opponent_profile_application_summary"]["left"]["application_status"] == (
        "role_inapplicable"
    )
    if auto:
        assert route["effective_method"] == "immediate_expected_value"
    else:
        search = doc[method + "_result"]
        assert search["status"] == "complete"
        if method == "information_set_search":
            left, right = search["fixed_policy_settings"]
            assert left["lead_policy"] == left["response_policy"] == "lowest_point"
            assert right["response_policy"] == "basic_defender_response"


def test_historical_reader_pins_pre_context_application_rows_and_rejects_mixing():
    calls = []
    result = execute_match_historical_analysis_v1(
        _all_cautious(), match_position=3,
        options=MatchHistoricalAnalysisOptionsV1(
            immediate_sample_count=1, immediate_random_seed=0, use_profile_presets=True,
        ),
        execution_observer=lambda invocation, execution: calls.append(invocation),
    )
    game = build_historical_game_from_document(result.request.to_dict()["document"])
    external = calls[0].external_documents
    bindings = resolve_historical_opponent_profile_bindings(
        game, build_opponent_statistics_from_document(external.opponent_statistics_to_dict()),
        statistics_input_file=external.opponent_statistics_reference,
    )
    summary = result.result.to_dict()["document"]["historical_game_summary"]
    review = summary["historical_game_review_summary"]
    _validate_match_profiles(game, summary, review, bindings, None)
    for snapshot in build_historical_decision_snapshots(summary).snapshots:
        settings = build_historical_information_set_search_effective_policy_settings_v1(
            snapshot, game, opponent_profile_bindings=bindings,
        )
        defenders = {side for side in ("left", "right")
                     if snapshot.relative_player_map[side] != game.declarer_player_id}
        assert settings.immediate_response_policy_by_player == dict.fromkeys(
            defenders, "basic_defender_response"
        )
        assert set(settings.role_inapplicable) == {"left", "right"} - defenders
    old = deepcopy(review)
    rows = [r["opponent_profile_application"] for r in old["decisions"]]
    for row in rows:
        for side in ("left", "right"):
            row[side].update(application_status="applied", not_applied_reason=None,
                             applied_policy_preset="cautious_defender",
                             effective_lead_policy="basic_defender_lead",
                             effective_response_policy="basic_defender_response")
    # Exact application rows from a genuine pre-correction 30-play Match Review.
    assert hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest() == (
        "f273e73944d77bb4a8ec913dc7f7e0322b1504013f0438fbc24db4e081a38740"
    )
    old["opponent_profile_application_counts"] = _build_profile_application_counts(old["decisions"])
    _validate_match_profiles(game, summary, old, bindings, PreviousProfileRules.ORIGINAL)
    for wrong, legacy in ((old, None), (review, PreviousProfileRules.ORIGINAL)):
        with pytest.raises(ValueError, match="profile application"):
            _validate_match_profiles(game, summary, wrong, bindings, legacy)
