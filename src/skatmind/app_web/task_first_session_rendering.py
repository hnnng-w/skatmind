# ruff: noqa: E501 - Keep complete server-rendered elements legible.
from __future__ import annotations

from html import escape

from skatmind.bidding import replay_bidding
from skatmind.deck import get_full_deck
from skatmind.game_declaration import build_serializable_game_declaration
from skatmind.session_commands import SESSION_COMMAND_KINDS

from .analysis_controls import DEFAULT_ANALYSIS_EFFORT
from .auction_rendering import live_auction_panel, winner_panel
from .bidding_capture import bidding_binding, render_bidding, render_live_recorder
from .card_entry_http import card_landing, session_card_binding
from .compact_card_rendering import compact_card_selector
from .compact_declaration_http import declaration_binding
from .compact_declaration_rendering import (
    accepted_declaration_summary,
    compact_declaration_fields,
)
from .frontend_profile_contracts import effort_preferences
from .live_analysis_downloads import session_href
from .live_hand_draft import SESSION_FORM_ID, current_draft, hand_view, winner_turn
from .local_time_http import local_time_context
from .local_time_rendering import render_local_time_editor
from .pickup_recording import pickup_binding
from .pickup_rendering import render_preparation
from .primary_tasks import session_live_play
from .recorded_decision_context_sources import session_decision_context, session_information_source
from .recorded_trick_progress import project_session_trick_progress
from .recorded_trick_rendering import (
    render_current_trick,
    render_recorded_history,
    render_recorded_summary,
)
from .result_presentation import build_result_presentation_v1
from .result_rendering import render_result_presentation_v1
from .session_card_entry import project_session_card_task
from .session_declaration_correction_rendering import (
    correction_actions,
    render_session_correction,
)
from .session_frontend import GuidedSessionContextV1
from .session_live_advice import control_binding
from .session_live_rendering import direct_recorder, live_controls, render_card_advice
from .session_recorded_review import project_recorded_session_decisions_v1
from .session_recorded_review_rendering import (
    render_recorded_review_source_v1,
    render_recorded_session_decisions_v1,
    render_rollout_notice_v1,
)
from .stateful_localization import player_name, text, translated
from .task_first_contracts import TaskFirstSessionV1
from .task_first_projections import project_task_first_session_v1
from .task_first_rendering import (
    boolean_field,
    card_select,
    card_set_summary,
    disclosure,
    form,
    hidden,
    input_field,
    paragraph,
    select_field,
    technical_details,
)
from .unplayed_card_rendering import recorded_cards_summary, render_unplayed_cards
from .unplayed_card_summary import project_unplayed_cards


def _players(locale, facts):
    return tuple((player.player_id, player_name(locale, facts.players, player.player_id)
                  + " — " + text(locale, f"creation.seat.{player.seat}"))
                 for player in facts.players)


def _set_entry_variant(view):
    """Presentation only; the existing projection owns the task and authorized Cards."""
    action = view.workflow.primary_action
    if action == "record_dealt_card":
        if view.deal_destination == "skat":
            return "original_skat"
        if view.deal_destination == "player_hand" and view.facts.phase in {"setup", "deal"}:
            return "initial_hand"
    if action == "record_discard":
        return "discard"
    return None


def _hand_summary(locale, facts, player_id, *, public=False):
    """Use only this replay's accepted Plays to prove current exhaustion, not initial knowledge."""
    cards = facts.public_hand_for(player_id) if public else facts.remaining_hand_for(player_id)
    if cards:
        return card_set_summary(locale, cards)
    exhausted = (facts.declaration is not None and facts.phase in {"play", "ended"}
                 and sum(owner == player_id for owner, _ in facts.plays) == 10)
    return translated(locale, "task.session.hand_empty" if exhausted else "task.session.hand_unknown")


def _choice(locale, name, values, current=None):
    return select_field(locale, name, f"task.field.{name}",
                        tuple((value, text(locale, f"task.value.{value}")) for value in values),
                        current)


def session_command_fields(locale: str, view: TaskFirstSessionV1, kind: str, *, normal=False):
    facts = view.facts
    players = _players(locale, facts)
    player = select_field(locale, "player_id", "task.field.player_id", players,
                          view.entry_player_id)
    if kind == "set_game_metadata":
        identity = hidden("game_id", facts.session_id) if normal else input_field(
            locale, "game_id", "task.field.game_id", "")
        timing = input_field(locale, "played_at", "task.field.played_at")
        return paragraph(locale, "task.session.metadata_help") + (
            identity + disclosure(locale, "task.technical", timing, technical=True) if normal
            else disclosure(locale, "task.technical", identity + timing, technical=True))
    if kind == "record_dealt_card":
        if normal:
            player = hidden("player_id", view.entry_player_id or "") + paragraph(
                locale, "task.session.deal_for", player=(text(locale, "task.skat")
                    if view.deal_destination == "skat" else
                    player_name(locale, facts.players, view.entry_player_id)))
            destination = hidden("destination", view.deal_destination)
        else:
            destination = _choice(locale, "destination", ("player_hand", "skat"))
        used = {card for _, cards in facts.initial_known_hands for card in cards} | set(facts.known_skat)
        return destination + player + card_select(locale, cards=(
            tuple(card for card in get_full_deck() if card not in used) if normal else None))
    if kind == "set_declarer":
        return select_field(locale, "player_id", "task.field.declarer_player_id", players)
    if kind == "set_declaration":
        return compact_declaration_fields(locale, count_id="session-command-matadors", session=True)
    if kind == "record_discard":
        cards = facts.remaining_hand_for(facts.declarer_player_id) if normal else None
        return card_select(locale, cards=cards)
    if kind == "record_play":
        return player + card_select(locale) + paragraph(locale, "task.session.card_help")
    if kind == "set_public_hand":
        return player + input_field(locale, "cards", "task.field.cards") + paragraph(
            locale, "task.session.public_help")
    if kind == "promote_to_retrospective":
        return paragraph(locale, "task.session.promotion_help")
    if kind == "set_game_end" and normal:
        return hidden("game_end_reason", "normal_completion") + paragraph(
            locale, "task.session.normal_end")
    from .form_registry import get_frontend_form_by_key_v1
    definition = get_frontend_form_by_key_v1(f"session.command.{kind}")
    fields = []
    for field in definition.safe_fields:
        name = field.field_key
        if name == "target_revision":
            continue
        if name.endswith("player_id"):
            fields.append(select_field(locale, name, f"task.field.{name}",
                                       (("", text(locale, "task.unknown")), *players)))
        elif name == "consenting_player_ids":
            from itertools import combinations
            fields.append(select_field(locale, name, f"task.field.{name}",
                ((" ".join(item[0] for item in group), ", ".join(item[1] for item in group)
                  or text(locale, "task.known_empty"))
                 for size in range(4) for group in combinations(players, size))))
        elif field.allowed_values:
            fields.append(_choice(locale, name, field.allowed_values))
        else:
            control = input_field(locale, name, f"task.field.{name}",
                                  "explicit" if name.endswith("_form") else "")
            fields.append(disclosure(locale, "task.technical", control, technical=True)
                if name.endswith("_form") or name in {"consent_status", "statement_classification"}
                else control)
    return paragraph(locale, "task.session.event_help") + ''.join(fields)


def _metadata_command(context, locale, view, app, *, normal=False, record=None):
    if record is None and not normal and view.facts.played_at is not None:
        return paragraph(locale, "local_time.correction_help") + '<p><a href="#session-history">' + translated(
            locale, "task.session.corrections") + '</a></p>'
    marker = "session-metadata" if record is None else "session-metadata-correction"
    target = "" if record is None else str(record.revision)
    original = view.facts.played_at if record is None else record.command.played_at
    game_id = ((view.facts.session_id if view.facts.game_id is None else None)
               if record is None else record.command.game_id)
    fields = hidden("managed_handle", context.handle) + hidden("expected_revision", context.state.revision)
    fields += hidden("kind", "set_game_metadata")
    if record is not None:
        fields += hidden("target_revision", target) + paragraph(locale, "local_time.correction", revision=target)
    fields += (hidden("game_id", game_id) if normal else disclosure(locale, "task.technical",
        input_field(locale, "game_id", "task.field.game_id", game_id), technical=True))
    fields += paragraph(locale, "task.session.metadata_help") + render_local_time_editor(locale,
        local_time_context(app, context, marker, target), original=original,
        new=record is None and original is None)
    return form(locale, "/sessions/command", fields, "task.command.set_game_metadata", primary=normal)


def _command(context, locale, view, kind, *, normal=False, correction=False, progress=None, app=None,
             hand_view=None, hand_values=None):
    if kind == "set_game_metadata":
        if correction:
            return ''.join(_metadata_command(context, locale, view, app, record=record)
                for record in context.state.command_log if record.command.kind == kind)
        return _metadata_command(context, locale, view, app, normal=normal)
    if normal and kind in {"record_dealt_card", "record_discard", "record_play"}:
        task = project_session_card_task(context.state, view=view)
        facts = view.facts
        play = kind == "record_play"
        set_entry = _set_entry_variant(view)
        fields = hidden("managed_handle", context.handle) + hidden(
            "card_selection", session_card_binding(context, task))
        player = dict(_players(locale, facts)).get(task.player_id, text(locale, "task.skat"))
        if play and session_live_play(app, context.state):
            return direct_recorder(locale, progress=progress, actor=task.player_id,
                completion=_observations(locale, context, facts, progress)[0],
                declaration=build_serializable_game_declaration(facts.declaration),
                perspective=facts.local_player_id, live=context.live, cards=task.selectable_cards,
                scope_help=paragraph(locale, "task.match.scope." + task.scope),
                route="/sessions/play", fields=fields, anchor=card_landing(context, session=True))
        if set_entry:
            if (set_entry == "initial_hand" and facts.local_player_id is not None
                    and facts.local_player_id != task.player_id):
                fields += paragraph(locale, "task.session.perspective",
                    player=dict(_players(locale, facts))[facts.local_player_id])
            if task.accepted_cards:
                fields += '<div class="session-set-accepted"><p><strong>' + translated(
                    locale, f"session.{set_entry}.saved") + '</strong> '
                fields += card_set_summary(locale, task.accepted_cards) + '</p><a href="#session-history">'
                fields += translated(locale, "task.session.corrections") + '</a></div>'
        elif not play:
            fields += paragraph(locale, "compact.for", player=player)
        if not set_entry and kind == "record_dealt_card" and facts.phase in {"setup", "deal"}:
            if facts.capture_mode == "live":
                fields += paragraph(locale, "session.knowledge.local_hand", player=player)
            else:
                fields += paragraph(locale, "session.knowledge.all_hands",
                    players=", ".join(label for _, label in _players(locale, facts)))
        if play:
            if context.live.effort is not None:
                fields += render_card_advice(locale, context.live, task.selectable_cards,
                                             own_turn=task.player_id == facts.local_player_id)
            fields += paragraph(locale, "recovery.trick", number=len(facts.completed_tricks) + 1)
            fields += render_current_trick(progress, locale)
            fields += paragraph(locale, "task.match.scope." + task.scope)
        elif not set_entry:
            fields += paragraph(locale, "compact.append") + paragraph(locale, "compact.accepted")
            fields += '<p>' + card_set_summary(locale, task.accepted_cards) + '</p>'
        fields += compact_card_selector(locale, mode="play" if play else "set",
            cards=task.selectable_cards, capacity=task.capacity,
            guidance_key=(f"session.{set_entry}.more" if task.accepted_cards else
                          f"session.{set_entry}.start") if set_entry else None,
            guidance_values={"capacity": task.capacity} if set_entry else None,
            game_type=None if facts.declaration is None else facts.declaration.game_type)
        return form(locale, "/sessions/play" if play else "/sessions/cards", fields,
                    "compact.record" if play else "compact.save", primary=True)
    fields = hidden("managed_handle", context.handle) + hidden("expected_revision", context.state.revision)
    fields += hidden("kind", kind)
    if kind == "set_declaration":
        marker = "session-correction" if correction else "session-declaration"
        target = ""
        values = hand_values
        declarer = view.facts.declarer_player_id
        if correction:
            record = next((record for record in context.state.command_log
                           if record.command.kind == kind), None)
            if record is None:
                return ""
            target = str(record.revision)
            values = build_serializable_game_declaration(record.command.declaration)
            fields += hidden("target_revision", target) + paragraph(
                locale, "declaration.correction", revision=target)
        fields += hidden("declaration_form", marker) + hidden(
            "declaration_selection", declaration_binding(context, marker, target))
        if hand_view:
            fields += hidden("hand_view", hand_view)
        else:
            fields += paragraph(locale, "task.session.declarer",
                player=player_name(locale, view.facts.players, declarer))
        if view.facts.bidding:
            values = dict(values or {}, bid_value=view.facts.bidding_turn.effective_value)
        fields += compact_declaration_fields(locale, values, count_id=marker + "-matadors", session=True,
                                             derived_bid=bool(view.facts.bidding), live_hand=bool(hand_view))
        markup = form(locale, "/sessions/command", fields, "hand.save" if hand_view else "declaration.save",
                      primary=normal, disabled=bool(hand_view and view.facts.phase != "declaration"))
        return markup.replace('<form ', f'<form id="{SESSION_FORM_ID}" ', 1) if hand_view else markup
    if correction:
        fields += paragraph(locale, "task.session.correction_help") + input_field(
            locale, "target_revision", "task.field.target_revision", kind="number", required=True)
    if not (normal and kind == "set_game_end"):
        fields += hidden("input_binding", control_binding(context, "/sessions/command"))
    fields += session_command_fields(locale, view, kind, normal=normal)
    label = ("task.session.finish_recording" if normal and kind == "set_game_end"
             else f"task.command.{kind}")
    return form(locale, "/sessions/command", fields, label, primary=normal)


def _analysis_controls(context, locale, view, default_effort=DEFAULT_ANALYSIS_EFFORT):
    from .analysis_controls import (
        ADDITIONAL_FIELDS,
        effort_fields,
        mode_fields,
        native_analysis_form,
        remembered_controls,
        restore_controls,
        session_scope,
        values_dict,
    )
    base = hidden("managed_handle", context.handle) + hidden("expected_revision", context.state.revision)
    position_fields = (
        input_field(locale, "sample_count", "task.field.sample_count", 100, kind="number")
        + input_field(locale, "random_seed", "task.field.random_seed", 0, kind="number")
        + _choice(locale, "opponent_strategy", ("basic", "random"))
        + select_field(locale, "recommendation_method", "task.field.recommendation_method", (
            ("", text(locale, "task.value.immediate_expected_value")),
            *((value, text(locale, f"task.value.{value}")) for value in
              ("immediate_expected_value", "bounded_search", "auto"))))
        + _choice(locale, "search_budget_profile", ("interactive_v1", "historical_review_v1")))
    historical_names = ("decision_snapshots", "immediate_review", "search_review",
                      "information_set_search_review", "replay_coaching",
                      "information_set_replay_coaching", "historical_tactical_motif_review")
    historical_fields = ''.join(boolean_field(locale, name, f"task.field.{name}",
                                               name == "immediate_review")
        for name in historical_names if name not in ADDITIONAL_FIELDS)
    additional = ''.join(boolean_field(locale, name, f"task.field.{name}")
                         for name in historical_names if name in ADDITIONAL_FIELDS)
    historical_fields += ''.join(input_field(locale, name, f"task.field.{name}", default, kind="number")
        for name, default in (("sample_count", 100), ("random_seed", 0), ("search_seed", 0)))
    historical_fields += _choice(locale, "search_budget_profile", ("historical_review_v1", "interactive_v1"))
    controls = paragraph(locale, "task.analysis_help")
    for route, fields, label, available in (
        ("analyze", position_fields, "task.session.analyze", view.position_available),
        ("review", historical_fields, "task.session.review", view.historical_available),
    ):
        if available:
            remembered, _ = remembered_controls(context, "session." + route, session_scope(context))
            values = values_dict(remembered)
            content = (effort_fields(locale, values, fresh=remembered is None, default_effort=default_effort)
                + disclosure(locale, "analysis.technical",
                    mode_fields(locale, values, fresh=remembered is None) + fields)
                + (disclosure(locale, "analysis.additional", additional) if route == "review" else ""))
            controls += native_analysis_form(form(locale, f"/sessions/{route}", base
                + restore_controls(content, remembered), label))
        else:
            controls += paragraph(locale, f"recorded_review.{route}_unavailable")
    diagnostics = context.state.validation.diagnostics
    controls += '<ul>' + ''.join('<li>' + translated(locale, "task.session.readiness."
        + ("historical" if item.blocks_historical_export else "position")
        + "." + item.path.strip("/")) + '</li>' for item in diagnostics) + '</ul>'
    return disclosure(locale, "task.session.specialist_analysis", controls)


def _analysis_result(context, locale, game_label, *, decision_page=False):
    rollout = _rollout_result(context, locale, game_label, decision_page=decision_page)
    if context.execution is None:
        return rollout
    return rollout + ('<div id="session-result" tabindex="-1">'
        + render_recorded_review_source_v1(context, locale=locale, game_label=game_label,
                                           decision_page=decision_page)
        + render_result_presentation_v1(
            build_result_presentation_v1(context.execution.result, locale=locale,
                information_source=session_information_source(context)),
            request_download_available=True, result_download_available=True,
            request_download_route=session_href(context, "request.json"),
            result_download_route=session_href(context, "result.json"),
            recorded_context=session_decision_context(
                context.recorded_review_source, context.execution.result.result),
            recorded_context_locale=locale,
            locale=locale,
        ) + '</div>')


def _rollout_result(context, locale, game_label, *, decision_page=False):
    execution = context.rollout_execution
    if execution is None:
        return ""
    notice = context.rollout_notice
    content = render_rollout_notice_v1(context, locale=locale)
    if notice is not None:
        if execution.result.result.document["whole_game_rollout_result"]["status"] == "complete":
            content += paragraph(locale, "rollout.retained")
    return ('<div id="session-rollout-result" tabindex="-1">' + content
        + render_recorded_review_source_v1(context, locale=locale, game_label=game_label,
                                           rollout=True, decision_page=decision_page)
        + render_result_presentation_v1(
            build_result_presentation_v1(execution.result, locale=locale,
                                         information_source="session_checkpoint"),
            request_download_available=True, result_download_available=True,
            request_download_route=session_href(context, "rollout-request.json"),
            result_download_route=session_href(context, "rollout-result.json"),
            recorded_context=session_decision_context(context.rollout_review_source,
                                                       execution.result.result),
            recorded_context_locale=locale, locale=locale, identity_prefix="rollout-result",
        ) + '</div>')


def _task_heading(locale, view):
    if view.facts.recording_rule_end is not None:
        return translated(locale, "recording.null_end.title")
    action = view.workflow.primary_action
    set_entry = _set_entry_variant(view)
    if set_entry == "initial_hand":
        player = next(player for player in view.facts.players if player.player_id == view.entry_player_id)
        return translated(locale, "session.initial_hand.title",
            player=player_name(locale, view.facts.players, player.player_id),
            seat=text(locale, f"creation.seat.{player.seat}"))
    if set_entry == "original_skat":
        return translated(locale, "session.original_skat.title")
    if set_entry == "discard":
        return translated(locale, "session.discard.title",
            player=player_name(locale, view.facts.players, view.facts.declarer_player_id))
    if action == "record_play":
        return translated(locale, "task.record_next_card", player=dict(
            _players(locale, view.facts))[view.entry_player_id])
    if action == "record_dealt_card":
        return translated(locale, "task.session.enter_skat" if view.deal_destination == "skat"
                          else "task.session.enter_hand")
    if action == "set_game_end":
        # Only the normal 30-Play task uses recording-completion wording.
        return translated(locale, "task.session.finish_recording")
    if (view.facts.phase == "ended" and view.facts.game_end_reason == "normal_completion"
            and view.facts.played_card_count == 30):
        return translated(locale, "task.session.recording_completed")
    return translated(locale, "task.session.phase.ended" if action is None else
                      "declaration.title" if action == "set_declaration" else f"task.command.{action}")


def _observations(locale, context, facts, progress, *, navigation=""):
    from skatmind.recorded_completion import RecordingBoundary

    from .completion_recording import observation_binding
    from .completion_rendering import completion_panel, table_names
    return completion_panel(locale, RecordingBoundary.session(facts),
        table_names(locale, progress.players), handle=context.handle,
        selection=observation_binding(context, True), session=True, navigation=navigation)


def _completion_content(locale, view, progress, recorded, *, separate, context=None, cent=False):
    if view.facts.game_end_reason == "passed_deal":
        return '<h2>' + translated(locale, "task.value.passed_deal") + '</h2>', ""
    content = '<h2>' + _task_heading(locale, view) + '</h2>'
    reason = ""
    if progress.rule_end is not None:
        reason = paragraph(locale, "recording.null_end.detail", player=player_name(
            locale, view.facts.players, progress.rule_end.declarer_player_id),
            trick=progress.rule_end.trick_number)
    if context is None and view.facts.game_end_reason not in {None, "normal_completion"}:
        content += paragraph(locale, "task.value." + view.facts.game_end_reason)
    totals = render_recorded_summary(progress, locale) + paragraph(
        locale, "trick_progress.null_scope" if progress.game_type == "null" else "trick_progress.scope")
    navigation = ""
    inspection = ""
    if cent:
        navigation += '<a class="button-link" href="#accounting">' + translated(locale, "completion.cent") + '</a>'
    bidding_observed = any(e.player_id == view.facts.local_player_id for e in view.facts.bidding)
    if recorded.local_play_count or separate and bidding_observed or context and any(
            n for _, n in recorded.unavailable_counts):
        href = "/sessions/decisions" if separate else "#recorded-decisions"
        label = "batch.analyze_game" if separate else "recorded_review.title"
        inspect_only = context and progress.game_type == "null" and not view.facts.played_card_count
        if not inspect_only and (recorded.decisions or separate and bidding_observed):
            style = "button-link secondary" if cent else "button-link"
            navigation += f'<a class="{style}" href="{href}">' + translated(
                locale, "completion.open_analysis" if context else label) + '</a>'
        else:
            inspection = f'<p><a href="{href}">' + translated(locale, "recorded_review.inspect") + '</a></p>'
    correction = '<a href="#session-history">' + translated(locale, "task.session.corrections") + '</a>'
    if context is not None:
        if navigation:
            navigation = '<div class="session-completion-actions">' + navigation + '</div>'
        panel, observations = _observations(locale, context, view.facts, progress, navigation=navigation)
        return panel, inspection + '<p>' + correction + '</p>' + observations + reason + totals
    navigation = '<div class="session-completion-actions">' + navigation + inspection + correction + '</div>'
    return (content + reason + paragraph(locale, "trick_progress.completed", count=progress.completed_count)
            + totals + navigation), ""


def render_task_first_session_v1(
    context: GuidedSessionContextV1, *, locale: str = "en", show_operation_notice: bool = True,
    game_label: str | None = None,
    app_context=None, pickup_context="", bid_draft=None, saved_links="",
    event_setup="", event_archive="",
) -> str:
    with context.lock:
        view = project_task_first_session_v1(context.state)
        profile = app_context.frontend_profile.document if app_context else None
        default_effort = effort_preferences(profile).analysis_effort
        correction_links = correction_actions(context, locale)
        recorded = project_recorded_session_decisions_v1(context)
        facts = view.facts
        progress = project_session_trick_progress(facts)
        unplayed = project_unplayed_cards(progress, facts.declaration)
        set_entry = _set_entry_variant(view)
        ended = facts.phase == "ended" or facts.recording_rule_end is not None
        compact_end = (ended and facts.declaration is not None and facts.game_end_reason != "passed_deal"
                       and session_live_play(app_context, context.state))
        details = ""
        mode = "perspective" if facts.capture_mode == "live" else "reconstruction"
        current = ""
        if not set_entry and not ended:
            current = paragraph(locale, "session.knowledge.accepted_mode",
                                mode=text(locale, f"session.knowledge.{mode}"))
            if facts.phase != "ended":
                current += paragraph(locale, f"task.session.phase.{facts.phase}")
            current += paragraph(locale, "task.session.perspective",
                                 player=player_name(locale, facts.players, facts.local_player_id))
        separate = app_context is not None and app_context.recording_task is not None
        if separate and not ended:
            current += '<p><a class="button-link" href="/sessions/decisions">' + translated(
                locale, "batch.analyze_game") + '</a></p>'
        elif recorded.local_play_count and not ended:
            current += '<p><a href="#recorded-decisions">' + translated(
                locale, "recorded_review.selection" if recorded.decisions else "recorded_review.inspect") + '</a></p>'
        primary = view.workflow.primary_action
        normal = current
        controls = (_command(context, locale, view, primary, normal=True, progress=progress, app=app_context)
                    if primary else '<p><a href="#session-history">' + translated(
                        locale, "recorded_review.history") + '</a></p>')
        live_play = primary == "record_play" and session_live_play(app_context, context.state)
        task_content = controls if live_play else '<h2>' + _task_heading(locale, view) + '</h2>' + controls
        bidding_details = ""
        live_page = app_context is None or app_context.recording_task != "/record-after"
        live_capture = (live_page and app_context is not None and not ended
                        and not facts.declaration and not facts.picked_up
                        and (facts.capture_mode == "live" or app_context.recording_task == "/live-play"))
        recorder = None
        winner = (winner_turn(facts.player_ids, facts.local_player_id, facts.bidding)
                  if live_capture else None)
        if ended:
            task_content, details = _completion_content(locale, view, progress, recorded, separate=separate,
                context=context if compact_end else None, cent=bool(compact_end and pickup_context))
        elif not set_entry and not live_play:
            task_content = ('<div class="recording-progress-layout"><div>' + task_content
                            + '</div>' + render_recorded_summary(progress, locale) + '</div>')
            if primary == "set_public_hand" and session_live_play(app_context, context.state):
                task_content += _observations(locale, context, facts, progress)[0]
        if (progress.rule_end or primary == "set_game_end") and session_live_play(app_context, context.state):
            anchor = card_landing(context, session=True)
            if compact_end:
                task_content = f'<div id="{anchor}" tabindex="-1">{task_content}</div>'
            else:
                task_content = task_content.replace('<h2>', f'<h2 tabindex="-1" id="{anchor}">', 1)
        if facts.bidding or (facts.phase in {"setup", "deal", "declaration"}
                             and facts.declarer_player_id is None and facts.declaration is None):
            binding = bidding_binding(context, True)
            fields = (hidden("managed_handle", context.handle) + hidden("expected_revision",
                      context.state.revision) + hidden("bidding_binding", binding))
            names = dict(_players(locale, facts))
            turn = winner or replay_bidding(facts.player_ids, facts.bidding)
            if live_capture and turn.actor and facts.declarer_player_id is None:
                recorder = render_live_recorder(locale, turn, names=names,
                    events=facts.bidding, fields=fields, route="/sessions/command",
                    path="/sessions/current", binding=binding, draft=bid_draft)
            bidding = render_bidding(locale, seats=facts.player_ids, names=names,
                events=facts.bidding, route="/sessions/command", fields=fields,
                history_only=bool(recorder or winner))
            if primary == "set_declarer":
                task_content = bidding
                if not facts.bidding:
                    bidding_details = disclosure(locale, "bidding.short", controls)
            else:
                bidding_details = (disclosure(locale, "bidding.title", bidding)
                    if facts.declaration and session_live_play(app_context, context.state) else bidding)
        elif facts.declarer_player_id or facts.declaration:
            if compact_end:
                bidding_details = paragraph(locale, "bidding.unknown")
            else:
                task_content += paragraph(locale, "bidding.unknown")
        variant = ' class="session-set-entry"' if set_entry else ''
        preparation = "" if winner else render_preparation(context, locale, session=True, facts=facts,
            title=pickup_context or game_label or text(locale, "task.identity.sessions"),
            live_tools=(lambda owner: live_controls(context, locale, ended, bidding=True,
                        hand_owner=owner)) if live_page else None)
        auction = ""
        if winner:
            draft = current_draft(context, binding)
            source_view = hand_view(binding, draft)
            draft = draft if draft and draft.opened else None
            editor = _command(context, locale, view, "set_declaration", normal=True,
                hand_view=source_view,
                hand_values=draft.values if draft else None)
            auction = winner_panel(locale, live=context.live, turn=winner,
                caption=pickup_context or game_label or text(locale, "task.identity.sessions"),
                player=dict(_players(locale, facts))[facts.local_player_id], view=source_view,
                handle=context.handle, pickup_selection=pickup_binding(context, True), session=True,
                editor=editor, draft=draft, controls=live_controls(context, locale, ended,
                    bidding=True, hand_owner=SESSION_FORM_ID if draft else None), path="/sessions/current",
                missing_hand=len(facts.initial_hand_for(facts.local_player_id) or ()) != 10)
            task_content = auction + (task_content if primary != "set_declaration" else "")
        elif live_page and not facts.declaration and not facts.picked_up and (
                facts.bidding or facts.declarer_player_id is None):
            from skatmind.auction_decision import auction_phase
            phase = auction_phase(facts.player_ids, facts.local_player_id, facts.bidding,
                           facts.initial_hand_for(facts.local_player_id))
            caption = (pickup_context or game_label or text(locale, "task.identity.sessions"))
            caption += " · " + player_name(locale, facts.players, facts.local_player_id)
            binding = bidding_binding(context, True)
            draft_token = f"{binding}.{bid_draft}" if bid_draft is not None else None
            effort_controls = live_controls(context, locale, ended, bid_draft=draft_token,
                                            bidding=bool(recorder))
            auction = live_auction_panel(locale, context.live, phase, effort_controls, caption,
                binding, "/sessions/current", recorder=recorder, draft_token=draft_token)
            if set_entry == "initial_hand":
                task_content += auction
            else:
                task_content = auction + task_content
        if preparation:
            if live_page and not auction and not facts.picked_up:
                preparation = preparation.removesuffix("</section>") + live_controls(
                    context, locale, ended) + "</section>"
            if auction and not facts.bidding:
                preparation = disclosure(locale, "bidding.short", preparation)
            task_content = (preparation + disclosure(locale, "pickup.other_entry", task_content)
                            if facts.picked_up else task_content + preparation)
        if primary == "record_play":
            variant = ' class="session-play-entry live-play"' if live_play else ' class="session-play-entry"'
        elif ended:
            variant = ' class="session-completion"'
        normal += ('<div id="session-recording"' + variant + ' tabindex="-1"><div id="session-card-feedback"></div>'
            + '<!-- operation-feedback -->'
            + '<section class="panel">' + task_content + '</section></div>')
        if compact_end:
            recording = normal
            normal = details + saved_links
        if not compact_end:
            normal += bidding_details
        if not preparation and not auction and live_page:
            normal += live_controls(context, locale, ended)
        if facts.declaration is not None:
            declaration = accepted_declaration_summary(locale,
                build_serializable_game_declaration(facts.declaration),
                player_name(locale, facts.players, facts.declarer_player_id),
                actions=correction_links)
            normal += declaration + bidding_details if compact_end else declaration
        elif facts.declarer_player_id is not None:
            normal += '<div id="session-declarer">' + paragraph(locale, "task.session.declarer",
                player=player_name(locale, facts.players, facts.declarer_player_id))
            normal += correction_links.get("set_declarer", "") + '</div>'
        normal += render_session_correction(context, locale)
        derived = render_unplayed_cards(unplayed, locale,
            original_skat=facts.known_skat or None, discarded_cards=facts.discarded_cards or None)
        normal += derived
        if not separate:
            normal += render_recorded_session_decisions_v1(context, locale=locale, view=recorded,
                                                          default_effort=default_effort)
        history = render_recorded_history(progress, locale, anchor_prefix="session-play")
        normal += disclosure(locale, "trick_progress.title", history) if live_play and history else history
        entered = ""
        if ended:
            entered += '<p>' + translated(locale, "session.knowledge.accepted_mode",
                mode=text(locale, f"session.knowledge.{mode}")) + ' · '
            entered += translated(locale, "task.session.perspective",
                player=player_name(locale, facts.players, facts.local_player_id)) + '</p>'
        if set_entry:
            entered += '<p>' + translated(locale, "session.knowledge.accepted_mode",
                mode=text(locale, f"session.knowledge.{mode}")) + ' · '
            entered += translated(locale, f"task.session.phase.{facts.phase}") + '</p>'
        hand_scope = ("initial_so_far" if facts.phase in {"setup", "deal"} else
                      "initial_hands" if facts.phase == "declaration" else
                      "current_hands" if facts.phase == "skat_and_discard" else "remaining_hands")
        entered += '<table class="session-hand-summary"><thead><tr><th scope="col">' + translated(
            locale, "task.session.initial_seating") + '</th><th scope="col">' + translated(
            locale, "task.session." + hand_scope) + '</th></tr></thead><tbody>'
        for number, player in enumerate(facts.players, 1):
            entered += '<tr><th scope="row">' + escape(player_name(locale, facts.players, player.player_id))
            entered += '<span class="session-hand-seat">' + translated(locale, f"creation.seat.{player.seat}") + '</span></th><td>'
            entered += f'<p id="session-hand-{number}" tabindex="-1">' + _hand_summary(locale, facts, player.player_id) + '</p>'
            public = facts.public_hand_for(player.player_id)
            if public is not None:
                entered += f'<div id="session-public-hand-{number}" tabindex="-1">'
                entered += paragraph(locale, "task.session.public_hand") + _hand_summary(locale, facts, player.player_id, public=True)
                entered += '</div>'
            entered += '</td></tr>'
        entered += '</tbody></table>'
        if facts.declaration is None:
            entered += paragraph(locale, "task.session.declarer",
                player=player_name(locale, facts.players, facts.declarer_player_id))
        if unplayed is None and not compact_end:
            entered += '<div id="session-skat" tabindex="-1">' + paragraph(locale, "unplayed.original_skat") + recorded_cards_summary(locale, facts.known_skat or None) + '</div>'
            discards = (translated(locale, "unplayed.no_discards")
                        if facts.declaration and facts.declaration.hand_game else
                        recorded_cards_summary(locale, facts.discarded_cards or None))
            entered += '<div id="session-discards" tabindex="-1">' + paragraph(locale, "unplayed.discards") + discards + '</div>'
        if not compact_end:
            entered += paragraph(locale, "task.session.play_progress", plays=facts.played_card_count,
                                 tricks=len(facts.completed_tricks))
        if facts.continuation_event is not None:
            entered += paragraph(locale, "task.session.event_recorded")
        if facts.game_end_reason is not None and not compact_end:
            entered += paragraph(locale, f"task.value.{facts.game_end_reason}")
        normal += (disclosure(locale, "task.session.entered", entered) if compact_end else
            '<section class="panel session-summary"><h2>' + translated(
            locale, "task.session.entered") + '</h2>' + entered + '</section>')
        if (show_operation_notice and context.last_operation is not None
                and context.recorded_review_source is None and context.last_operation.status in {
                    "conflict", "stale", "partial", "rejected", "unavailable", "reloaded"}):
            normal += paragraph(locale, "task.operation." + (
                "conflict" if context.last_operation.status in {"conflict", "stale"} else
                "partial" if context.last_operation.status == "partial" else
                "reloaded" if context.last_operation.status == "reloaded" else "rejected"))
        optional = ''.join(disclosure(locale, "task.session.metadata_title" if kind == "set_game_metadata" else f"task.command.{kind}",
            _command(context, locale, view, kind, app=app_context)) for kind in view.workflow.secondary_actions
            if kind not in correction_links and not (winner and kind == "set_declaration") and not (facts.bidding and (
                kind == "set_declarer" or kind == "set_declaration" and facts.declarer_player_id is None)))
        if optional or event_setup or not compact_end:
            normal += disclosure(locale, "task.session.optional", optional + event_setup)
        analysis_result = ""
        if not separate:
            normal += _analysis_controls(context, locale, view, default_effort)
            analysis_result = _analysis_result(context, locale, game_label or text(locale, "page.session_current.title"))
            if not compact_end:
                normal += analysis_result
        corrections = paragraph(locale, "task.session.correction_help")
        corrections += ''.join(disclosure(locale, f"task.command.{kind}",
            _command(context, locale, view, kind, correction=True, app=app_context))
            for kind in SESSION_COMMAND_KINDS if kind not in {"set_declarer", "set_declaration"})
        corrections += form(locale, "/sessions/undo", hidden("managed_handle", context.handle)
            + hidden("expected_revision", context.state.revision)
            + hidden("input_binding", control_binding(context, "/sessions/undo"))
            + input_field(locale, "target_revision", "task.field.target_revision", kind="number", required=True),
            "task.session.undo")
        corrections += form(locale, "/sessions/reload", hidden("managed_handle", context.handle), "common.action.reload")
        normal += disclosure(locale, "task.session.corrections",
            '<div id="session-history" tabindex="-1">' + event_archive + corrections + '</div>')
        normal += '<section class="recording-file"><h3>' + translated(locale, "result.recording_file")
        normal += '</h3><p><a href="/sessions/downloads/session.json" download>' + translated(
            locale, "task.session.download") + '</a></p>'
        normal += technical_details(locale, {
            "session_id": facts.session_id, "game_id": facts.game_id, "played_at": facts.played_at,
            "revision": context.state.revision, "phase": facts.phase,
            "decision_checkpoint_count": len(context.decision_checkpoints),
            "decision_checkpoint_sources": [
                {"source_revision": checkpoint.source_revision,
                 "acting_player_id": checkpoint.acting_player_id}
                for checkpoint in context.decision_checkpoints
            ],
            "last_operation_status": None if context.last_operation is None else context.last_operation.status,
            "last_operation_diagnostics": [] if context.last_operation is None else list(context.last_operation.diagnostics),
            "players": [player.to_dict() for player in facts.players],
            "command_log": [record.to_dict() for record in context.state.command_log],
        }, caption_key="result.recording_details") + '</section>'
        if compact_end:
            # Keep the selected correction and rejection feedback in view.
            opened = ' open' if context.declaration_correction.selected or not show_operation_notice else ''
            secondary = (f'<details class="completion-details"{opened}><summary>'
                         + translated(locale, "completion.details") + '</summary>' + normal
                         + '<!-- completion-context --></details>')
            return ('<div id="session-app" class="live-completion">' + recording + secondary + analysis_result
                    + ('<!-- completion-accounting -->' if pickup_context else '') + '</div>')
        return saved_links + '<div id="session-app">' + normal + '</div>'
