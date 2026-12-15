# ruff: noqa: E501 - Keep complete server-rendered elements legible.
from __future__ import annotations

from .compact_declaration_rendering import accepted_declaration_summary
from .match_navigation import match_navigation
from .match_report_rendering import render_match_reports_v1
from .recorded_trick_rendering import render_recorded_history, render_recorded_summary
from .stateful_localization import text, translated
from .task_first_match_rendering import (
    _hand_editor_owner,
    _name,
    _named_seat,
    operation_form,
)
from .task_first_rendering import disclosure, hidden, paragraph, section, select_field
from .unplayed_card_rendering import render_unplayed_cards
from .whole_match_routes import PAGE, WHOLE_SETUP


def _recording(state, position, target):
    path = state.get("report_returns", {}).get(target, f"/matches/position/{position}")
    return f"{path}#match-{target}"


def render_match_analysis_v1(state, view, handle, locale):
    game = state["game"]
    if game is None:
        if view.selected.slot_kind == "result_only":
            return paragraph(locale, "task.match.blocker.result_only")
        return paragraph(locale, f"task.match.status.{view.selected.slot_kind}")
    if not view.selected.play_count:
        return paragraph(locale, "recordings.match.no_observations")
    coverage = paragraph(locale, "recordings.match.coverage")
    preparation = state["decision_preparation"]
    ready = preparation["prepared_decision_count"] > 0
    if "decision_source_scope" in state and state.get("rollout_form") is None:
        ready = False
    coverage += paragraph(locale, "recordings.match.prepared",
                         prepared=preparation["prepared_decision_count"], total=preparation["source_play_count"])
    content = "" if state.get("rollout_form") is not None else coverage
    if ready:
        from .match_rollout_rendering import render_match_rollout_form

        legacy = operation_form(state, handle, locale, "analyze_decision", analysis=True,
            primary=state.get("rollout_form") is None, values={
            "immediate_sample_count": 100, "immediate_random_seed": 0, "search_random_seed": 0,
            "search_budget_profile": "historical_review_v1", "recommendation_method": "immediate_expected_value",
             "use_profile_presets": True})
        content += (render_match_rollout_form(state, handle, locale,
            legacy=disclosure(locale, "match_rollout.legacy", coverage + legacy))
            if state.get("rollout_form") is not None else legacy)
    else:
        content += paragraph(locale, "task.match.decision_blocked")
    skipped = ''
    for row in preparation["decisions"]:
        if row["state"] == "skipped":
            skipped += '<li>' + translated(locale, "recordings.match.decision",
                trick=(row["decision_index"] - 1) // 3 + 1,
                player=_named_seat(state, locale, row["acting_player_id"]), card=row["actual_card"])
            skipped += ' — ' + translated(locale, f"recordings.skip.{row['reason']}") + '</li>'
    if skipped:
        content += disclosure(locale, "recordings.match.skipped", '<ul>' + skipped + '</ul>')
    owner = _hand_editor_owner(state)
    if (owner is not None and game["perspective_initial_hand"] is None and any(
            row["state"] == "skipped" and row["reason"] == "acting_hand_unavailable"
            and row["acting_player_id"] == owner for row in preparation["decisions"])):
        content += '<p><a href="' + _recording(state, view.selected_position, "initial-hand") + '">' + translated(
            locale, "task.match.initial_hand_remedy", player=_name(state, locale, owner)) + '</a></p>'
    evidence = view.selected.evidence_summary
    historical_ready = (evidence is not None and evidence.complete_initial_deal_reconstructable
                        and game["declaration"] is not None and game["declaration"]["bid_value"] is not None
                        and state["match"]["played_at"] is not None)
    historical = paragraph(locale, "recordings.match.historical")
    if not historical_ready:
        historical += paragraph(locale, "task.match.historical_blocked")
    historical += operation_form(state, handle, locale, "analyze_historical_game", analysis=True,
        disabled=not historical_ready, values={"immediate_sample_count": 100,
            "immediate_random_seed": 0, "search_random_seed": 0,
            "search_budget_profile": "historical_review_v1", "immediate_review": True,
            "use_profile_presets": True})
    return content + disclosure(
        locale, "task.match.action.analyze_historical_game", historical)


def render_match_review_v1(state, view, *, managed_handle, locale, transfer="", event_score=""):
    position = view.selected_position
    body = '<div id="match-review" tabindex="-1">'
    report = state["selected_report"]
    decision = (state.get("rollout_form") or {}).get("decision")
    if report is not None:
        decision = report["decision_index"] if report["match_position"] == position else None
    body += match_navigation(locale, state.get("display_name") or state["match"]["title"] or
        text(locale, "task.identity.matches"), position, recording=_recording(state, position, "recording"),
        decision=decision)
    body += event_score
    body += paragraph(locale, "creation.match.recording_perspective",
                      player=_name(state, locale, state.get("perspective_player_id")))
    body += '<p><a href="' + WHOLE_SETUP + '">' + translated(locale, "whole_review.title") + '</a></p>'
    body += f'<p><a href="{PAGE}/game/{position}">' + translated(
        locale, "batch.game", number=position) + '</a></p>'
    body += '<h2>' + translated(locale, "match_nav.single") + '</h2>'
    body += state.get("pickup_review", "")
    body += '<form method="get" class="match-review-selector" action="/matches/review/' + str(position) + '">'
    body += select_field(locale, "position", "recordings.match.select", tuple(
        (item.match_position, text(locale, "task.match.position", number=item.match_position)
         + ' — ' + text(locale, f"task.match.status.{item.game_state}")) for item in view.positions), position)
    body += '<button type="submit">' + translated(locale, "recordings.match.show") + '</button></form>'
    if state["selected_report"] is not None:
        body += section(locale, "recordings.match.result", render_match_reports_v1(state, locale))
    game = state["game"]
    if game is not None:
        declaration = game["declaration"]
        if declaration is not None:
            body += paragraph(locale, "match_rollout.context",
                contract=text(locale, "task.value." + declaration["game_type"]),
                declarer=_name(state, locale, game["declarer_player_id"]),
                bid=declaration["bid_value"] if declaration["bid_value"] is not None
                    else text(locale, "task.unknown"))
    body += section(locale, "task.match.action.analyze_decision" if state[
        "decision_preparation"]["prepared_decision_count"] else "recordings.match.inspect",
                      render_match_analysis_v1(state, view, managed_handle, locale))
    if game is not None:
        body += disclosure(locale, "match_rollout.recording_summary",
            accepted_declaration_summary(locale, game["declaration"],
                _named_seat(state, locale, game["declarer_player_id"]))
            + render_unplayed_cards(state.get("unplayed_cards"), locale,
                original_skat=game["original_skat"], discarded_cards=game["discarded_cards"], review=True)
            + render_recorded_summary(state["recorded_progress"], locale))
    recorded = state["recorded_progress"]
    body += render_recorded_history(recorded, locale, anchor_prefix="match-play", actions={
        play.decision_index: '<p><a href="' + _recording(state, position, f"play-{play.decision_index}") + '">' + translated(
            locale, "recovery.correct") + '</a></p>'
        for trick in recorded.tricks for play in trick.plays})
    if state["selected_report"] is None:
        body += section(locale, "recordings.match.result", render_match_reports_v1(state, locale))
    body += disclosure(locale, "task.match.action.prepare_materialization",
        paragraph(locale, "recordings.match.materialization")
        + render_match_reports_v1(state, locale, results=False, materialization_form=operation_form(
            state, managed_handle, locale, "prepare_materialization", analysis=True)))
    body += transfer
    body += disclosure(locale, "recordings.reload.matches", paragraph(locale, "recordings.reload_help")
        + '<form method="post" action="/matches/api/v1/reload">'
        + hidden("managed_handle", managed_handle) + hidden("match_position", position)
        + '<button type="submit">' + translated(locale, "common.action.reload") + '</button></form>')
    body += '<p><a href="/review/recorded">' + translated(locale, "recordings.choose_another") + '</a></p>'
    return body + '</div>'
