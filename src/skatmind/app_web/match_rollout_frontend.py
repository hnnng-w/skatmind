"""Source-bound, process-local one-Decision Match rollout capture and publication."""

import hashlib
import hmac

from skatmind.match_analysis_contracts import (
    MatchDecisionAnalysisOptionsV1,
    build_match_analysis_report_v1,
)
from skatmind.match_decision_analysis import (
    build_match_decision_position_request_v1,
    build_match_rollout_dependencies_v1,
    execute_match_decision_analysis_v1,
)
from skatmind.rollout_derivation import missing_rollout_settlement_inputs

from .analysis_controls import (
    DEFAULT_ANALYSIS_EFFORT,
    match_scope,
    remember_controls,
    remembered_controls,
    values_dict,
)
from .match_decision_selection import require_bound_match_decision
from .recorded_review_opening import RecordingOpenConflict, require_recording_fresh_v1
from .session_recorded_review_form import (
    RecordedRolloutFormError,
    parse_recorded_rollout_form_v1,
    parse_recorded_rollout_supplements_v1,
)


def match_rollout_binding(active, decision):
    source = (active.handle, active.capture.content_fingerprint, active.position_generation,
              active.selected_position, active.review_decision_generation, decision)
    return hmac.new(active.card_entry_key, repr(source).encode(), hashlib.sha256).hexdigest()


def project_match_rollout_form(active, preparation, *, default_effort=DEFAULT_ANALYSIS_EFFORT):
    ready = [row["decision_index"] for row in preparation["decisions"]
             if row["state"] == "prepared"]
    if not ready:
        return None
    decision = active.selected_review_decision
    if decision is None:
        decision = ready[0]
    elif decision not in ready:
        # A removed/unavailable explicit choice is not permission to analyze the
        # first remaining decision. Offer an unselected preparation-only state.
        return {"decision": "", "selection": "", "settings": {}, "supplied": {},
                "native_ready": False, "ready": False, "missing": ()}
    request = build_match_decision_position_request_v1(active.workspace,
        match_position=active.selected_position, decision_index=decision,
        options=MatchDecisionAnalysisOptionsV1(use_profile_presets=False)).request
    root = request.to_dict()["document"]
    settings = {"objective": "complete_settlement", "requested_worlds": 100, "random_seed": 0,
                "settings_mode": "ordinary", "analysis_effort": default_effort}
    supplied = {}
    for report in reversed(active.capture.report_store.list()):
        if (report.match_position == active.selected_position and report.decision_index == decision
                and report.workspace_revision == active.workspace.revision
                and report.value.status == "executed"
                and report.value.options.recommendation_method == "whole_game_rollout"):
            settings = dict(report.value.request.document["whole_game_rollout_settings"])
            settings["settings_mode"] = "custom"
            supplied = report.value.options.settlement_supplements
            break
    remembered, timeout = remembered_controls(active, "match.review_whole_game",
                                          (*match_scope(active), decision))
    settings.update(values_dict(remembered))
    if timeout is not None:
        settings["wall_clock_timeout_ms"] = timeout
    supplied = dict(supplied)
    supplied.update({name: settings["analysis_" + name]
        for name in missing_rollout_settlement_inputs(root) if "analysis_" + name in settings})
    actor = next(r["acting_player_id"] for r in preparation["decisions"]
                 if r["decision_index"] == decision)
    return {"decision": decision, "selection": match_rollout_binding(active, decision),
            "other_null_player": (root["game_type"] == "null"
                and actor != active.workspace.match_definition.perspective_player_id),
            "settings": settings, "supplied": supplied,
            "native_ready": active.review_selection_native_ready,
            "ready": not active.review_selection_pending,
            "missing": missing_rollout_settlement_inputs(root)}


def execute_unified_match_rollout(active, values, *, app_context=None, admission_observer=None):
    """Capture under the workspace lock, evaluate unlocked, then verify ownership again."""
    values = dict(values)
    with active.capture.lock:
        active.require_attached()
        try:
            require_recording_fresh_v1(active, "matches")
        except RecordingOpenConflict:
            active.capture.report_store.clear()
            raise
        require_bound_match_decision(active, values)
        values.pop("visible_decision_index")
        try:
            position = int(values.pop("match_position"))
            decision = int(values.pop("decision_index"))
            revision = int(values.pop("expected_revision"))
        except (KeyError, ValueError, TypeError) as error:
            raise RecordingOpenConflict() from error
        selection = match_rollout_binding(active, decision)
        if (position != active.selected_position or revision != active.workspace.revision
                or not hmac.compare_digest(str(values.get("decision_selection", "")), selection)):
            raise RecordingOpenConflict()
        attempt = object()
        active.rollout_attempt = attempt
        if admission_observer is not None:
            # Hand off this invocation's actual token under the admission lock,
            # including ownership of subsequent settings-validation feedback.
            admission_observer(attempt)
        active.rollout_notice = None
        active.pending_evidence = None
        active.evidence_notice = None
        active.rollout_evidence_binding = None
        generation = active.capture.report_store.generation
        workspace = active.workspace
        scope = (*match_scope(active), decision)
        _, timeout = remembered_controls(active, "match.review_whole_game", scope)
        retained_settings = next((old.value.options.rollout_settings
            for old in reversed(active.capture.report_store.list())
            if old.match_position == position and old.decision_index == decision
            and old.workspace_revision == workspace.revision
            and old.match_id == workspace.match_definition.match_id
            and old.value.status == "executed"
            and old.value.options.recommendation_method == "whole_game_rollout"), None)
        _, settings, submitted = parse_recorded_rollout_form_v1(values, retained_timeout=timeout,
            retained_settings=retained_settings)
        remember_controls(active, "match.review_whole_game", scope, values,
                          timeout=settings.wall_clock_timeout_ms)
        try:
            original = build_match_decision_position_request_v1(workspace,
                match_position=position, decision_index=decision,
                options=MatchDecisionAnalysisOptionsV1(use_profile_presets=False))
        except ValueError as error:
            raise RecordedRolloutFormError("match_unavailable") from error
        supplements = parse_recorded_rollout_supplements_v1(
            submitted, original.request.to_dict()["document"], settings.objective)
        options = MatchDecisionAnalysisOptionsV1(recommendation_method="whole_game_rollout",
            use_profile_presets=False, rollout_settings=settings,
            settlement_supplements=supplements)
        document = archive_owner = None
        if app_context is not None:
            from .match_evidence_retention import capture_original_document

            document = capture_original_document(app_context, active)
            archive_owner = app_context.saved_match_analyses
    captured = []
    def observe(invocation, execution):
        captured.append((invocation, execution))

    def source_guard():
        if (active.retired or active.rollout_attempt is not attempt
                or active.workspace is not workspace
                or active.capture.report_store.generation != generation
                or match_rollout_binding(active, decision) != selection):
            return False
        if app_context is not None:
            with app_context.lock:
                if (app_context.managed_stateful.active_match is not active
                        or app_context.saved_match_analyses is not archive_owner):
                    return False
        return True

    def cancelled():
        # Match -> app lock order matches publication/retention. Only inspect
        # in-memory ownership here; final disk freshness remains authoritative.
        with active.capture.lock:
            return not source_guard()

    dependencies = build_match_rollout_dependencies_v1(cancelled=cancelled)
    value = execute_match_decision_analysis_v1(workspace, match_position=position,
        decision_index=decision, options=options, execution_observer=observe,
        dependencies=dependencies)
    report = build_match_analysis_report_v1(value)
    with active.capture.lock:
        active.require_attached()
        try:
            require_recording_fresh_v1(active, "matches")
        except RecordingOpenConflict:
            active.capture.report_store.clear()
            raise
        if not source_guard():
            raise RecordingOpenConflict()
        complete = (value.result is not None
                    and value.result.document["whole_game_rollout_result"]["status"] == "complete")
        retained = next((old for old in reversed(active.capture.report_store.list())
            if old.match_position == position and old.decision_index == decision
            and old.value.status == "executed"
            and old.value.options.recommendation_method == "whole_game_rollout"
            and old.value.result.document["whole_game_rollout_result"]["status"] == "complete"),
            None)
        if not complete:
            active.rollout_notice = (report, generation)
        if complete or retained is None:
            active.capture.report_store.put(report)
        active.selected_review_decision = decision
        active.review_selection_native_ready = True
    display_report = report if complete or retained is None else retained
    if document is not None and value.status == "executed" and len(captured) == 1:
        from .match_evidence_retention import retain_published_rollout

        retain_published_rollout(app_context, active, document, attempt, workspace, report,
            *captured[0], source_guard=source_guard, display_report=display_report)
    return report, display_report
