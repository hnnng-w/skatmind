"""Statistical candidates, explicit card policies and retained Match identities."""

import random
from copy import deepcopy
from dataclasses import replace

import pytest
from test_effective_opponent_policy import build_cautious_profile
from test_match_historical_analysis import _profile_snapshot, _strict_workspace
from test_match_player_statistics_context import _capture_with_snapshots
from test_rolling_opponent_policy_evaluation import build_actionable_dataset, serialize

from skatmind.api.v1.schema_validation import validate_output_document
from skatmind.effective_opponent_policy import build_effective_opponent_policy_settings
from skatmind.errors import SkatMindInvariantError, SkatMindSchemaError
from skatmind.game_state import GameState
from skatmind.match_decision_analysis import (
    MatchDecisionAnalysisOptionsV1,
    _reconcile_profile_summary,
    build_match_decision_position_request_v1,
    execute_match_decision_analysis_v1,
)
from skatmind.match_profile_context import PreviousProfileRules, retained_match_statistics
from skatmind.opponent_policy import choose_opponent_lead_card_by_policy
from skatmind.opponent_profile_derivation import derive_opponent_profile
from skatmind.player_profile import PlayerProfile
from skatmind.simulation import complete_trick_after_candidate_card

AGGRESSIVE = PlayerProfile(games_played=1000, solo_rate=0.35, grand_rate=0.25,
                           hand_game_rate=0.1, defender_win_rate=0.64)
REASON = "explicit_selection_required"


@pytest.mark.parametrize(("field", "cutoff"), [
    ("solo_rate", 0.35), ("grand_rate", 0.25), ("hand_game_rate", 0.10),
])
@pytest.mark.parametrize("delta", [-0.001, 0, 0.001])
def test_each_threshold_changes_only_the_candidate(field, cutoff, delta):
    profile = replace(PlayerProfile(games_played=1000, solo_rate=0.3), **{field: cutoff + delta})
    candidate = derive_opponent_profile(profile)
    assert candidate.actionable_policy_preset == (None if delta < 0 else "aggressive_points")
    for role in ({}, {"player_role": "declarer"},
                 {"player_role": "defender", "declarer_player": "left"}):
        assert build_effective_opponent_policy_settings(
            dict(role, use_profile_presets=True), profile, profile,
            use_profile_presets_override=True,
        ) == build_effective_opponent_policy_settings(role)


def test_independent_sides_and_partial_overrides_preserve_activation_and_sources():
    settings = build_effective_opponent_policy_settings(
        {"player_role": "declarer", "use_profile_presets": True,
         "left_opponent_lead_policy": "highest_point"},
        AGGRESSIVE, build_cautious_profile(), use_profile_presets_override=True,
    )
    assert settings.left_lead_source == "input_explicit"
    assert settings.left_lead_policy == "highest_point"
    assert settings.left_response_source == "default"
    assert settings.immediate_response_policy_by_player == {"right": "basic_defender_response"}
    assert settings.right_lead_policy == "basic_defender_lead"
    hand = ["HA", "SA", "H7"]
    assert choose_opponent_lead_card_by_policy(hand, settings.left_lead_policy) == "HA"
    settings = build_effective_opponent_policy_settings(
        {"opponent_response_policy": "highest_point", "use_profile_presets": True},
        AGGRESSIVE, AGGRESSIVE, right_opponent_response_policy_override="lowest_point",
    )
    assert settings.immediate_response_policy_by_player == {"left": "highest_point",
                                                             "right": "lowest_point"}
    assert (settings.left_response_source, settings.right_response_source) == (
        "input_explicit", "cli_explicit",
    )


@pytest.mark.parametrize(("preset", "reply"), [
    (None, "DJ"), ("aggressive_points", "SA"), ("simple_lowest", "H7"),
])
def test_real_grand_response_and_forced_play(preset, reply):
    settings = build_effective_opponent_policy_settings(
        {"player_role": "defender", "declarer_player": "left", "use_profile_presets": True},
        left_player_profile=AGGRESSIVE, opponent_policy_preset_override=preset,
        use_profile_presets_override=True,
    )
    state = GameState("grand", "defender", ["CA"], [], declarer_player="left")
    policies = settings.immediate_response_policy_by_player
    for hand, expected in [(["SA", "DJ", "H7"], reply), (["C8", "DJ", "SA"], "C8")]:
        assert complete_trick_after_candidate_card(
            state, "CA", hand, ["C7"], opponent_response_policy_by_player=policies,
        ) == ["CA", expected, "C7"]
    if preset is None:
        assert policies is None
        rng = random.Random(12)
        expected = random.Random(12)
        args = (state, "CA", ["SA", "DJ", "H7"], ["C7"])
        assert complete_trick_after_candidate_card(
            *deepcopy(args), rng, False, policies,
        ) == complete_trick_after_candidate_card(*args, expected, False)
        assert rng.getstate() == expected.getstate()


def test_mixed_match_binds_current_reference_and_rejects_false_application():
    definition = _capture_with_snapshots(snapshots=(
        None, _profile_snapshot("b", "cautious_defender"),
        _profile_snapshot("c", "aggressive_points"),
    ))
    workspace = _strict_workspace(definition=definition)
    options = MatchDecisionAnalysisOptionsV1(immediate_sample_count=1)
    args = dict(match_position=3, decision_index=1, options=options)
    request = build_match_decision_position_request_v1(workspace, **args)
    doc = execute_match_decision_analysis_v1(workspace, **args).result.to_dict()["document"]
    summary = doc["opponent_profile_application_summary"]
    reference = summary["statistics_input_file"]
    assert reference.endswith(":defender-context-v2:explicit-aggressive-v1")
    previous = reference.removesuffix(":explicit-aggressive-v1")
    original = previous.removesuffix(":defender-context-v2")
    for ref, rules in (
        (reference, None),
        (previous, PreviousProfileRules.DEFENDER_CONTEXT),
        (original, PreviousProfileRules.ORIGINAL),
    ):
        external, selected = retained_match_statistics(request.external_documents, ref)
        assert selected is rules
        assert external.opponent_statistics_reference == ref
        assert external.opponent_statistics_to_dict() == (
            request.external_documents.opponent_statistics_to_dict()
        )
    assert summary["left"]["application_status"] == "role_inapplicable"
    right = summary["right"]
    assert right["application_status"] == right["not_applied_reason"] == REASON
    assert summary["right"]["applied_policy_preset"] is None
    # Probe the reader's policy metadata in isolation. Genuine archived bytes
    # are checked separately; these projections are never persisted as reports.
    for ref, restore_declarer in ((previous, False), (original, True)):
        earlier = deepcopy(doc)
        application = earlier["opponent_profile_application_summary"]
        application["statistics_input_file"] = ref
        for side in ("left", "right"):
            if side == "left" and not restore_declarer:
                continue
            row = application[side]
            lead, response = (
                ("basic_defender_lead", "basic_defender_response")
                if side == "left" else ("highest_point", "highest_point")
            )
            row.update(
                application_status="applied", not_applied_reason=None,
                applied_policy_preset=row["external_profile"]["actionable_policy_preset"],
                effective_lead_policy=lead, effective_response_policy=response,
            )
            earlier[f"{side}_opponent_policy_settings"].update(
                opponent_lead_policy=lead, opponent_response_policy=response,
            )
        _reconcile_profile_summary(earlier, request, retained=True)
        with pytest.raises(SkatMindInvariantError):
            _reconcile_profile_summary(earlier, request)
        application["statistics_input_file"] = previous if restore_declarer else original
        with pytest.raises(SkatMindInvariantError):
            _reconcile_profile_summary(earlier, request, retained=True)
    for wrong in (reference.removesuffix(":explicit-aggressive-v1"),
                  reference.replace(":defender-context-v2", ""), reference + ":extra"):
        changed = deepcopy(doc)
        changed["opponent_profile_application_summary"]["statistics_input_file"] = wrong
        with pytest.raises(SkatMindInvariantError):
            _reconcile_profile_summary(changed, request, retained=True)
    for field, value in (("applied_policy_preset", "aggressive_points"),
                         ("not_applied_reason", "neutral_profile"),
                         ("application_status", "applied")):
        changed = deepcopy(doc)
        changed["opponent_profile_application_summary"]["right"][field] = value
        with pytest.raises(SkatMindSchemaError):
            validate_output_document(changed)
        with pytest.raises(SkatMindInvariantError):
            _reconcile_profile_summary(changed, request, retained=True)


def test_rolling_reason_constrains_participant_decision_and_coverage():
    summary = serialize(build_actionable_dataset(100))
    doc = {"input_file": "rolling.json", "rolling_opponent_policy_evaluation_summary": summary}
    validate_output_document(doc)
    target = summary["target_games"][0]
    profile = target["player_as_of_profiles"][0]
    decision = target["decisions"][0]
    assert profile["profile_prediction_status"] == decision["profile_prediction_status"] == REASON
    for row, field, invalid in (
        (profile, "history_status", "no_player_history"),
        (profile, "profile_derivation", None),
        (profile["profile_derivation"], "actionable_policy_preset", "cautious_defender"),
        (decision, "profile_prediction", decision["baseline_prediction"]),
        (decision, "profile_prediction_unavailable_reason", None),
        (decision, "actionable_profile_preset", "cautious_defender"),
        (decision, "preferred_comparison_outcome", "both_match"),
        (decision, "exact_comparison_outcome", "both_match"),
        (summary["coverage"], "decisions_requiring_explicit_selection", 0),
    ):
        original = row[field]
        row[field] = invalid
        with pytest.raises(SkatMindSchemaError):
            validate_output_document(doc)
        row[field] = original
