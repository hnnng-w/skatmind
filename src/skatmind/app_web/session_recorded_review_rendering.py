from __future__ import annotations

from html import escape

from skatmind.errors import SkatMindError
from skatmind.recorded_cent import CENT_OBJECTIVE
from skatmind.rollout_derivation import missing_rollout_settlement_inputs

from .analysis_controls import (
    DEFAULT_ANALYSIS_EFFORT,
    remembered_controls,
    session_scope,
    values_dict,
)
from .rollout_form_rendering import rollout_basic_fields, rollout_technical_fields
from .session_frontend import GuidedSessionContextV1
from .session_recorded_cent import recorded_cent_authority
from .session_recorded_review import (
    RecordedDecisionV1,
    RecordedReviewProjectionV1,
    project_recorded_session_decisions_v1,
)
from .session_recorded_review_form import recorded_rollout_notice_feedback_v1
from .stateful_localization import player_name, translated
from .task_first_rendering import hidden, paragraph


def _decision_label(locale: str, players, row: RecordedDecisionV1) -> str:
    checkpoint = row.checkpoint
    return translated(
        locale, "recorded_review.decision",
        player=player_name(locale, players, checkpoint.acting_player_id),
        trick=checkpoint.trick_number, position=checkpoint.play_index,
        card=row.observation.actual_card,
    )


def render_recorded_session_decisions_v1(
    context: GuidedSessionContextV1, *, locale: str,
    view: RecordedReviewProjectionV1 | None = None,
    selected=None,
    default_effort=DEFAULT_ANALYSIS_EFFORT,
) -> str:
    view = project_recorded_session_decisions_v1(context) if view is None else view
    content = ""
    if context.state.local_player_id is None:
        content += paragraph(locale, "recorded_review.no_perspective")
    elif not view.local_play_count:
        content += paragraph(locale, "recorded_review.no_observations")
    else:
        content += paragraph(locale, "recorded_review.coverage", available=len(view.decisions),
                             recorded=view.local_play_count)
    if view.local_play_count and not context.decision_checkpoints:
        content += paragraph(locale, "recorded_review.no_snapshots")
    elif view.missing_snapshot_count:
        content += paragraph(locale, "recorded_review.missing", count=view.missing_snapshot_count)
    missing_inputs = {row.checkpoint.decision_index: missing_rollout_settlement_inputs(
        row.checkpoint.request.to_dict()["document"]) for row in view.decisions}
    try:
        cent = bool(view.decisions and recorded_cent_authority(context))
    except (ValueError, OSError, SkatMindError):
        cent = False
        content += paragraph(locale, "validation.rollout.cent_binding")
    if view.decisions and not cent:
        content += '<p id="recorded-objective-help">' + translated(
            locale, "rollout.objective_help") + '</p>'
    if any(missing_inputs.values()) and not cent:
        content += '<p id="recorded-settlement-help">' + translated(
            locale, "rollout.supplement_help") + '</p>'
    if any("matadors" in missing for missing in missing_inputs.values()) and not cent:
        content += '<p id="recorded-matadors-help">' + translated(
            locale, "declaration.count_examples") + '</p>'
    content += '<ul class="recorded-decisions">' if view.decisions else ""
    for row in view.decisions:
        if selected is not None and row != selected:
            continue
        index = row.checkpoint.decision_index
        label_id = f"recorded-decision-{index}"
        legacy_id = f"recorded-legacy-{index}"
        fields = (hidden("managed_handle", context.handle)
                  + hidden("expected_revision", context.state.revision)
                  + hidden("decision_selection", row.selection))
        # Presentation initialization only; core and public defaults are independent.
        settings = {"objective": CENT_OBJECTIVE if cent else "complete_settlement",
                    "requested_worlds": 100, "random_seed": 0,
                    "settings_mode": "ordinary", "analysis_effort": default_effort}
        if (context.rollout_review_source is not None
                and context.rollout_review_source.decision.selection == row.selection):
            settings = dict(context.rollout_execution.request.document[
                "whole_game_rollout_settings"])
            settings["settings_mode"] = "custom"
        remembered, timeout = remembered_controls(context, "session.review_whole_game",
            (*session_scope(context), row.selection))
        settings.update(values_dict(remembered))
        if timeout is not None:
            settings["wall_clock_timeout_ms"] = timeout
        missing = missing_inputs[index]
        supplied = {}
        if (context.rollout_review_source is not None
                and context.rollout_review_source.decision.selection == row.selection):
            supplied = context.rollout_execution.request.document.get(
                "whole_game_rollout_derivation", {}).get("supplements", {})
        supplied = dict(supplied)
        supplied.update({name: settings["analysis_" + name] for name in missing
                         if "analysis_" + name in settings})
        basic = rollout_basic_fields(locale, settings, missing, supplied, cent=cent)
        advanced = rollout_technical_fields(locale, settings)
        method = row.checkpoint.request.document.get(
            "recommendation_method", "immediate_expected_value")
        content += (
            '<li>'
            + f'<p id="{label_id}" tabindex="-1">'
            + _decision_label(locale, context.state.players, row) + '</p>'
            + '<form novalidate class="recorded-rollout-form" method="post" '
            + 'action="/sessions/review-whole-game">' + fields
            + '<div class="recorded-basic">' + basic + '</div>'
            + '<div class="recorded-actions">'
            + f'<button type="submit" class="primary" aria-describedby="{label_id}">'
            + translated(locale, "rollout.action") + '</button>'
            + '</div>' + advanced + '</form><details><summary>'
            + translated(locale, "match_rollout.legacy") + '</summary>'
            + f'<form id="{legacy_id}" method="post" action="/sessions/review-decision">'
            + fields + '<button type="submit" class="secondary" '
            + f'aria-describedby="{label_id}">'
            + translated(locale, "rollout.legacy_action", method=translated(
                locale, f"task.value.{method}"))
            + '</button></form></details></li>'
        )
    content += '</ul>' if view.decisions else ""
    for status, count in view.unavailable_counts:
        if count:
            content += paragraph(locale, f"recorded_review.{status}", count=count)
    if any(count for _, count in view.unavailable_counts) or view.missing_snapshot_count:
        content += '<p><a href="#session-history">' + translated(
            locale, "recorded_review.history") + '</a></p>'
    if not view.local_play_count:
        return ('<section id="recorded-decisions" tabindex="-1" aria-label="'
                + translated(locale, "recorded_review.title")
                + '"><div id="recorded-review-feedback"></div>' + content + '</section>')
    return ('<section id="recorded-decisions" class="panel" tabindex="-1" '
            'aria-labelledby="recorded-review-title"><h2 id="recorded-review-title">'
            + translated(locale, "recorded_review.title" if view.decisions
                         else "recorded_review.inspect")
            + '</h2><div id="recorded-review-feedback"></div>' + content + '</section>')


def render_recorded_review_source_v1(
    context: GuidedSessionContextV1, *, locale: str, game_label: str,
    rollout: bool = False, decision_page: bool = False,
) -> str:
    source = context.rollout_review_source if rollout else context.recorded_review_source
    if source is None:
        return ""
    target = "/sessions/decisions/" + source.decision.selection if decision_page else ""
    return (
        '<p class="recorded-review-source"><strong>'
        + translated(locale, "recorded_review.result", game=game_label) + '</strong><br>'
        + _decision_label(locale, source.document.state.players, source.decision) + '</p>'
        + ("" if rollout else paragraph(locale, "recorded_review.limit"))
        + f'<p><a class="button-link" href="{target}#recorded-decision-'
        + escape(str(source.decision.checkpoint.decision_index)) + '">'
        + translated(locale, "recorded_review.back", trick=source.decision.checkpoint.trick_number,
                     position=source.decision.checkpoint.play_index) + '</a></p>'
    )


def render_rollout_notice_v1(context: GuidedSessionContextV1, *, locale: str) -> str:
    notice = context.rollout_notice
    if notice is None:
        return ""
    feedback = recorded_rollout_notice_feedback_v1(notice)
    return (paragraph(locale, feedback.message_key)
            + '<p>' + _decision_label(locale, notice.source.document.state.players,
                                     notice.source.decision) + '</p>'
            + paragraph(locale, "rollout.objective." + notice.settings.objective)
            + paragraph(locale, "rollout.coverage", completed=notice.completed_worlds,
                        requested=notice.settings.requested_worlds)
            + ("" if notice.missing_inputs else paragraph(
                locale, "rollout.reason." + notice.reason)))
