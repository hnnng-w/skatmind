from dataclasses import replace
from unittest.mock import patch

import pytest
from test_match_decision_analysis import _complete_workspace
from test_match_historical_analysis import _strict_workspace
from test_match_player_statistics_context import _actionable_snapshot, _capture_with_snapshots

import skatmind.information_set_search_executor as executor
import skatmind.match_decision_analysis as analysis
from skatmind.api.v1.schema_validation import validate_output_document
from skatmind.application.execution import (
    execute_application_invocation as real_execute_application_invocation,
)
from skatmind.errors import SkatMindInvariantError
from skatmind.match_analysis_contracts import MatchDecisionAnalysisOptionsV1
from skatmind.match_decision_analysis import (
    build_match_decision_position_request_v1,
    execute_match_decision_analysis_v1,
)
from skatmind.match_information_set_search import (
    MATCH_INFORMATION_SET_SEARCH_BROWSER_POLICY,
    MATCH_INFORMATION_SET_SEARCH_COMPARISON_POLICY,
    MATCH_INFORMATION_SET_SEARCH_EXECUTION_POLICY,
    MATCH_INFORMATION_SET_SEARCH_INTEGRATION_VERSION,
    MATCH_INFORMATION_SET_SEARCH_PROFILE_POLICY,
    MATCH_INFORMATION_SET_SEARCH_REPORT_POLICY,
    MATCH_INFORMATION_SET_SEARCH_SETTINGS_POLICY,
    MATCH_INFORMATION_SET_SEARCH_SOURCE_POLICY,
    build_match_information_set_search_report_view_v1,
    reconcile_match_information_set_search_result_v1,
)


def _options(profile: str = "interactive_v1") -> MatchDecisionAnalysisOptionsV1:
    return MatchDecisionAnalysisOptionsV1(
        recommendation_method="information_set_search",
        immediate_sample_count=1,
        immediate_random_seed=3,
        search_random_seed=7,
        search_budget_profile=profile,
    )


def test_match_information_set_search_contract_constants_are_exact() -> None:
    assert MATCH_INFORMATION_SET_SEARCH_INTEGRATION_VERSION == 1
    assert MATCH_INFORMATION_SET_SEARCH_SOURCE_POLICY == (
        "prepared_match_decision_through_existing_position_application"
    )
    assert MATCH_INFORMATION_SET_SEARCH_SETTINGS_POLICY == (
        "existing_match_profile_to_information_set_budget"
    )
    assert MATCH_INFORMATION_SET_SEARCH_EXECUTION_POLICY == (
        "strict_information_set_search_once_without_fallback"
    )
    assert MATCH_INFORMATION_SET_SEARCH_COMPARISON_POLICY == (
        "same_selection_pimc_plus_independent_immediate_before_actual_card"
    )
    assert MATCH_INFORMATION_SET_SEARCH_PROFILE_POLICY == (
        "existing_effective_profile_policies_without_search_weighting"
    )
    assert MATCH_INFORMATION_SET_SEARCH_REPORT_POLICY == (
        "exact_revision_scoped_decision_report_with_safe_aggregate_result"
    )
    assert MATCH_INFORMATION_SET_SEARCH_BROWSER_POLICY == (
        "explicit_user_execution_and_safe_diagnostics_only"
    )


@pytest.mark.parametrize(
    ("profile", "expected"),
    (
        (
            "interactive_v1",
            {
                "random_seed": 7,
                "max_remaining_tricks": 3,
                "max_depth_plies": 9,
                "max_state_nodes": 500_000,
                "max_information_sets": 500_000,
                "max_selected_worlds": 64,
                "max_sampled_worlds": 32,
                "minimum_comparable_worlds": 8,
                "wall_clock_timeout_ms": 1_000,
            },
        ),
        (
            "historical_review_v1",
            {
                "random_seed": 7,
                "max_remaining_tricks": 3,
                "max_depth_plies": 9,
                "max_state_nodes": 2_000_000,
                "max_information_sets": 2_000_000,
                "max_selected_worlds": 128,
                "max_sampled_worlds": 64,
                "minimum_comparable_worlds": 16,
                "wall_clock_timeout_ms": 5_000,
            },
        ),
    ),
)
def test_match_request_maps_existing_profiles_to_information_set_settings(
    profile: str,
    expected: dict[str, int],
) -> None:
    prepared = build_match_decision_position_request_v1(
        _complete_workspace(),
        match_position=3,
        decision_index=30,
        options=_options(profile),
    )
    root = prepared.request.to_dict()["document"]
    assert root["recommendation_method"] == "information_set_search"
    assert root["information_set_search_settings"] == expected
    assert "bounded_search_settings" not in root
    assert root["actual_card_played"] is not None
    assert "commentaries" not in root
    assert "response_links" not in root


def test_match_information_set_search_executes_application_once(monkeypatch) -> None:
    import skatmind.match_decision_analysis as analysis_module

    calls = 0
    validations = 0

    def counted(invocation, **kwargs):
        nonlocal calls
        calls += 1
        return real_execute_application_invocation(invocation, **kwargs)

    def counted_validation(document):
        nonlocal validations
        validations += 1
        from skatmind.api.v1.schema_validation import validate_output_document

        validate_output_document(document)

    monkeypatch.setattr(analysis_module, "execute_application_invocation", counted)
    monkeypatch.setattr(analysis_module, "validate_output_document", counted_validation)
    result = execute_match_decision_analysis_v1(
        _complete_workspace(),
        match_position=3,
        decision_index=30,
        options=_options(),
    )

    assert calls == validations == 1
    assert result.status == "executed"
    document = result.result.to_dict()["document"]
    search = document["information_set_search_result"]
    comparison = document["information_set_search_comparison"]
    assert search["status"] == "complete"
    assert document["bounded_search_result"] is None
    assert document["recommendation_method_summary"] == {
        "requested_method": "information_set_search",
        "effective_method": "bounded_information_set_policy_search_v1",
        "search_attempted": True,
        "fallback_used": False,
        "fallback_method": None,
        "analysis_report_method": "none",
    }
    assert comparison["actual_card"] == result.request.document["actual_card_played"]

    view = build_match_information_set_search_report_view_v1(document)
    assert view == {
        "status": search["status"],
        "stop_reason": search["stop_reason"],
        "world_coverage": search["world_coverage"],
        "policy_claim": search["policy_claim"],
        "policy_consistency": search["policy_consistency"],
        "compatible_world_count": search["compatible_world_count"],
        "selected_world_count": search["consumed_budget"]["selected_world_count"],
        "completed_world_count": search["consumed_budget"]["completed_world_count"],
        "information_sets_evaluated": search["consumed_budget"]["information_sets_evaluated"],
        "controlled_policy_decision_count": search["controlled_policy_decision_count"],
        "fixed_policy_decision_count": search["consumed_budget"]["fixed_policy_decisions"],
        "information_set_recommended_card": comparison["information_set_recommended_card"],
        "pimc_recommended_card": comparison["pimc_recommended_card"],
        "immediate_recommended_card": comparison["immediate_recommended_card"],
        "actual_card": comparison["actual_card"],
        "information_set_pimc_same_card": comparison["information_set_pimc_same_card"],
        "information_set_immediate_same_card": comparison["information_set_immediate_same_card"],
        "information_set_actual_same_card": comparison["information_set_actual_same_card"],
    }
    assert not {
        "controlled_policy",
        "observations",
        "worlds",
        "exact_states",
        "candidate_results",
        "fixed_policy_settings",
        "wall_clock_elapsed_ms",
    } & set(view)


def test_match_information_set_unavailability_remains_executed_without_fallback() -> None:
    result = execute_match_decision_analysis_v1(
        _complete_workspace(),
        match_position=3,
        decision_index=1,
        options=_options(),
    )
    assert result.status == "executed"
    document = result.result.to_dict()["document"]
    assert document["information_set_search_result"]["status"] == "unavailable"
    assert document["information_set_search_comparison"]["comparison_status"] == "unavailable"
    assert document["recommendation_method_summary"]["fallback_used"] is False
    assert document["recommendation"]["card"] is None


def _timeout_workspace():
    snapshots = [None]
    for offset, player in enumerate(("b", "c")):
        snapshot = _actionable_snapshot(f"player-{player}", f"snapshot-{player}")
        record = snapshot.statistics_record
        record = replace(
            record,
            games_played=10_000 + 100 * offset,
            source=replace(
                record.source, source_name="EuroSkat", source_player_id=f"platform-{player}"
            ),
            statistics=replace(
                record.statistics,
                solo_games_played_percent=31 + offset,
                defender_games_played_percent=69 - offset,
            ),
        )
        snapshots.append(replace(snapshot, statistics_record=record))
    return _strict_workspace(definition=_capture_with_snapshots(snapshots=tuple(snapshots)))


def _timed_out_decision(workspace, *, late=True, index=22, profile="historical_review_v1"):
    started = False
    resolved = 0
    original = executor._ExecutionController.resolve_decision

    def observe(controller, decision):
        nonlocal resolved
        original(controller, decision)
        resolved = controller.controlled_policy_decisions

    def clock():
        nonlocal started
        if started and (not late or resolved):
            return 6.0
        started = True
        return 0.0

    options = MatchDecisionAnalysisOptionsV1(
        recommendation_method="information_set_search",
        immediate_sample_count=20,
        immediate_random_seed=0,
        search_random_seed=0,
        search_budget_profile=profile,
        use_profile_presets=True,
    )
    with (
        patch.object(executor, "_monotonic", clock),
        patch.object(executor._ExecutionController, "resolve_decision", observe),
        patch.object(
            analysis,
            "execute_application_invocation",
            wraps=analysis.execute_application_invocation,
        ) as execute,
    ):
        value = execute_match_decision_analysis_v1(
            workspace, match_position=3, decision_index=index, options=options
        )
    execute.assert_called_once()
    assert (resolved > 0) is late
    assert value.status == "executed"
    search = value.result.document["information_set_search_result"]
    assert search["status"] == "timeout"
    assert search["consumed_budget"]["controlled_policy_decisions"] == resolved
    return value


@pytest.mark.parametrize("late", (False, True))
def test_timeout_discards_policy_and_keeps_work_and_comparisons(late):
    value = _timed_out_decision(_timeout_workspace(), late=late)
    document = value.result.to_dict()["document"]
    search = document["information_set_search_result"]
    consumed = search["consumed_budget"]
    comparison = document["information_set_search_comparison"]
    assert search["stop_reason"] == "wall_clock_timeout"
    assert search["policy_claim"] == "none"
    assert search["policy_consistency"] == "not_assessed"
    assert search["requested_budget"]["wall_clock_timeout_ms"] == 5_000
    assert consumed["wall_clock_elapsed_ms"] == 6_000
    assert consumed["selected_world_count"] == comparison["selected_world_count"] > 0
    assert consumed["completed_world_count"] == search["controlled_policy_decision_count"] == 0
    assert search["candidate_results"] == []
    assert search["recommended_card"] is document["recommendation"]["card"] is None
    summary = document["recommendation_method_summary"]
    assert summary["effective_method"] == "none"
    assert summary["fallback_used"] is False and summary["fallback_method"] is None
    assert comparison["comparison_status"] == "unavailable"
    assert comparison["unavailable_reason"] == "information_set_result_not_complete"
    assert comparison["actual_card"] == value.request.document["actual_card_played"]
    assert comparison["immediate_recommended_card"] in document["legal_cards"]
    assert comparison["same_selected_world_sequence"] is True
    assert comparison["pimc_status"] != "not_available"
    if comparison["pimc_status"] == "complete":
        assert comparison["pimc_recommended_card"] in document["legal_cards"]
    assert [row["player"] for row in search["fixed_policy_settings"]] == ["left", "right"]
    assert not {"controlled_policy", "observations", "worlds", "world_states"} & search.keys()
    _reconcile(value, _partial_document(value))


def _reconcile(value, document):
    reconcile_match_information_set_search_result_v1(
        options=value.options, request_document=value.request.document, result_document=document
    )


def test_late_timeout_still_checks_budget_aggregates_and_downstream_facts():
    value = _timed_out_decision(_timeout_workspace(), index=24, profile="interactive_v1")
    document = value.result.to_dict()["document"]
    search = document["information_set_search_result"]
    budget = search["consumed_budget"]
    comparison = document["information_set_search_comparison"]
    timeout_error = "timed-out Information-set Search aggregates"
    for target, key, changed, error in (
        (search, "controlled_policy_decision_count", budget["controlled_policy_decisions"],
         timeout_error),
        (budget, "controlled_policy_decisions", budget["information_sets_evaluated"] + 1,
         "aggregate Result"),
        (budget, "wall_clock_elapsed_ms", 999, timeout_error),
        (budget, "completed_world_count", 1, timeout_error),
        (search, "recommended_card", comparison["actual_card"], timeout_error),
        (document["recommendation"], "card", comparison["actual_card"], "Cards differ"),
        (document["recommendation_method_summary"], "fallback_used", True, "method summary"),
        (comparison, "information_set_actual_same_card", True, "agreement facts"),
    ):
        with patch.dict(target, {key: changed}), pytest.raises(SkatMindInvariantError, match=error):
            _reconcile(value, document)


def _partial_document(value):
    # Model exhaustion at the profile's structural limit using the same selected worlds.
    document = value.result.to_dict()["document"]
    search = document["information_set_search_result"]
    budget = search["consumed_budget"]
    budget["state_nodes_evaluated"] = search["requested_budget"]["max_state_nodes"]
    budget["wall_clock_elapsed_ms"] = 0
    search.update(
        status="partial", stop_reason="state_node_budget_exhausted",
        policy_claim="common_policy_prefix",
        policy_consistency="controlled_player_information_set_consistent",
        controlled_policy_decision_count=budget["controlled_policy_decisions"],
    )
    document["information_set_search_comparison"]["information_set_status"] = "partial"
    validate_output_document(document)
    return document


def test_complete_and_partial_still_require_the_resolved_policy():
    workspace = _timeout_workspace()
    complete = execute_match_decision_analysis_v1(
        workspace, match_position=3, decision_index=30, options=_options()
    )
    late = _timed_out_decision(workspace)
    full = complete.result.to_dict()["document"]
    for value, document in ((complete, full), (late, _partial_document(late))):
        _reconcile(value, document)
        document["information_set_search_result"]["controlled_policy_decision_count"] += 1
        with pytest.raises(SkatMindInvariantError, match="controlled-Policy counts differ"):
            _reconcile(value, document)
    leaked = late.result.to_dict()["document"]
    leaked["information_set_search_result"]["candidate_results"] = full[
        "information_set_search_result"
    ]["candidate_results"]
    with pytest.raises(SkatMindInvariantError, match="Candidate"):
        _reconcile(late, leaked)
