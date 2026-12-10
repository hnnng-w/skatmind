# ruff: noqa: E501 - Keep complete server-rendered elements legible.
from __future__ import annotations

from html import escape

from skatmind.bidding import replay_bidding
from skatmind.game_result import COMPLETED_TRICK_COUNT

from .analysis_controls import (
    ADDITIONAL_FIELDS,
    CONTROL_FIELDS,
    DEFAULT_ANALYSIS_EFFORT,
    effort_fields,
    mode_fields,
    native_analysis_form,
    restore_controls,
    values_dict,
)
from .bidding_capture import render_bidding, render_live_recorder
from .compact_card_rendering import compact_card_selector
from .compact_declaration_rendering import accepted_declaration_summary, compact_declaration_fields
from .form_registry import get_frontend_form_by_key_v1
from .friendly_creation_rendering import render_fixed_match_format_v1
from .local_time_rendering import render_local_time_editor
from .match_declaration_drafts import (
    MATCH_RECORDING_FORM_ID,
    MATCH_RECORDING_INPUT_ROUTE,
    fragment,
)
from .match_evidence_presentation import (
    accepted_evidence,
    card_selection_explanation,
    initial_source_editor,
    saved_hand,
)
from .match_live_advice import MATCH_LIVE_ROUTES, match_bidding_score
from .match_navigation import match_navigation
from .pickup_rendering import render_preparation
from .recorded_trick_rendering import (
    render_current_trick,
    render_recorded_history,
    render_recorded_summary,
)
from .session_live_rendering import direct_recorder, render_live_controls
from .stateful_localization import text, translated
from .task_first_rendering import (
    card_palette,
    disclosure,
    form,
    hidden,
    input_field,
    paragraph,
    select_field,
    technical_details,
)
from .unplayed_card_rendering import render_unplayed_cards


def _name(state, locale, player_id):
    return next((player["player_label"] or text(locale, "task.player", number=index)
                 for index, player in enumerate(state["participants"], 1)
                 if player["player_id"] == player_id), text(locale, "task.unknown"))


def _named_seat(state, locale, player_id):
    name = _name(state, locale, player_id)
    seat = next((seat for seat in ("forehand", "middlehand", "rearhand")
                 if state["position_view"][f"{seat}_player_id"] == player_id), None)
    return name if seat is None else name + " — " + text(locale, f"creation.seat.{seat}")


def _hidden(state, handle, operation):
    return (hidden("managed_handle", handle) + hidden("operation", operation)
            + hidden("match_position", state["selected_position"])
            + hidden("expected_revision", state["workspace_revision"]))


def _hand_editor_owner(state):
    """The captured selected Game owns this editor, independently of any Report."""
    owner = state.get("hand_editor_player_id")
    if state["game"] is not None and owner and any(
            player["player_id"] == owner for player in state["participants"]):
        return owner
    return None


def _result_only_form(state, handle, locale):
    saved = state.get("result_only")
    fields = _hidden(state, handle, "set_result_only")
    fields += hidden("review_binding", state["result_binding"])
    players = tuple(player["player_id"] for player in state["participants"])
    fields += select_field(locale, "declarer_player_id", "task.field.declarer_player_id",
        (("", "—"), *((p, _named_seat(state, locale, p)) for p in players)),
        saved.declarer_player_id if saved else None, required=True)
    fields += select_field(locale, "result", "validation.field.result",
        (("", "—"), *((value, text(locale, "result_only." + value)) for value in ("won", "lost"))),
        saved.result if saved else None, required=True)
    fields += input_field(locale, "settled_game_value", "validation.field.settled_game_value",
                          saved.settled_game_value if saved else "", required=True)
    return form(locale, "/matches/api/v1/operation", fields, "task.match.action.set_result_only")


def _options(state, locale, field, default=None):
    name = field.field_key
    game = state["game"]
    if name in {"declarer_player_id", "commentator_player_id"}:
        return (("", text(locale, "task.unknown")), *(
            (player["player_id"], _named_seat(state, locale, player["player_id"]))
            for player in state["participants"]))
    if name in {"decision_index", "response_decision_index"}:
        return tuple((play["decision_index"], text(locale, "task.match.decision_choice",
            number=play["decision_index"], player=_named_seat(state, locale, play["player_id"]),
            card=play["card"])) for play in (game or {}).get("plays", []))
    if name == "target_play_count":
        return tuple((count, text(locale, "task.match.retain_plays", count=count))
                     for count in range(len((game or {}).get("plays", [])) + 1))
    return tuple((value, text(locale, f"task.value.{value or 'unknown'}"))
                 for value in field.allowed_values)


def operation_form(state, handle, locale, operation, *, values=None, primary=False, extra="", analysis=False, disabled=False):
    values = values or {}
    if operation == "set_declaration":
        fields = _hidden(state, handle, operation) + hidden("declaration_form", "match-declaration")
        fields += hidden("declaration_selection", state.get("declaration_bindings", {}).get("match-declaration", ""))
        selector = select_field(locale, "declarer_player_id", "task.field.declarer_player_id",
            (("", text(locale, "declaration.choose_declarer")), *(
                (state["position_view"][f"{seat}_player_id"], _named_seat(
                    state, locale, state["position_view"][f"{seat}_player_id"]))
                for seat in ("forehand", "middlehand", "rearhand"))), values.get("declarer_player_id"), required=True)
        events = state.get("bidding", ())
        hand_view = state.get("hand_view")
        if hand_view:
            fields += hidden("hand_view", hand_view)
            draft = state["hand_draft"]
            values = draft.values if draft else {}
        incomplete = False
        if events:
            seats = tuple(state["position_view"][seat + "_player_id"] for seat in
                          ("forehand", "middlehand", "rearhand"))
            outcome = replay_bidding(seats, events)
            incomplete = outcome.actor is not None
            fields += hidden("declarer_player_id", outcome.declarer or "")
            values = dict(values, bid_value=outcome.effective_value)
        elif values.get("declarer_player_id"):
            fields += selector
        fields += compact_declaration_fields(locale, values, count_id="match-declaration-matadors",
            derived_bid=bool(events), live_hand=bool(hand_view), short_selector=(
                selector if not events and not values.get("declarer_player_id") else None))
        markup = form(locale, MATCH_RECORDING_INPUT_ROUTE, fields, "hand.save" if hand_view else "declaration.save",
                      primary=primary and not incomplete, disabled=incomplete,
                      submitter=("recording_action", "set_declaration"))
        return markup.replace('<form ', f'<form id="{MATCH_RECORDING_FORM_ID}" ', 1)
    definition = get_frontend_form_by_key_v1(
        f"match.{'analysis' if analysis else 'operation'}.{operation}")
    fields = _hidden(state, handle, operation) + extra
    if analysis and state.get("review_binding"):
        fields += hidden("review_binding", state["review_binding"])
    bound = state.get("rollout_form") if analysis and operation == "analyze_decision" else None
    if bound is not None:
        fields += hidden("decision_selection", bound["selection"])
        fields += hidden("visible_decision_index", bound["decision"])
    technical = ""
    advanced = ""
    additional = ""
    remembered = state.get("analysis_forms", {}).get(f"match.analysis.{operation}")
    simplified = analysis and operation in {"analyze_decision", "analyze_historical_game"}
    if simplified:
        fields += effort_fields(locale, values_dict(remembered), fresh=remembered is None,
                                default_effort=state.get("analysis_effort", DEFAULT_ANALYSIS_EFFORT))
        advanced += mode_fields(locale, values_dict(remembered), fresh=remembered is None)
    actor = next((row["acting_player_id"] for row in state.get("decision_preparation", {}).get(
        "decisions", ()) if bound is not None and row["decision_index"] == bound["decision"]), None)
    profiles_available = any(player.get("statistics_eligible_for_match_analysis")
        and player["player_id"] != actor for player in state["participants"])
    for field in definition.safe_fields:
        name = field.field_key
        if name == "decision_selection" or name in CONTROL_FIELDS:
            continue
        if name == "decision_index" and bound is not None:
            fields += hidden(name, bound["decision"])
            continue
        if operation == "update_match_metadata" and name == "played_at" and state.get("local_time_context"):
            fields += render_local_time_editor(locale, state["local_time_context"],
                original=values.get("played_at"), new=False)
            continue
        key = f"task.field.{name}"
        if name == "use_profile_presets" and profiles_available:
            key = "analysis.opponents"
        value = values.get(name, "")
        if name == "cards" and operation in {"set_perspective_hand", "set_original_skat", "set_discarded_cards"}:
            control = card_palette(locale, value)
        elif field.control_type in {"select", "radio"}:
            options = _options(state, locale, field)
            if operation == "analyze_decision" and name == "decision_index":
                prepared = {item["decision_index"] for item in state["decision_preparation"]["decisions"]
                            if item["state"] == "prepared"}
                options = tuple(option for option in options if option[0] in prepared)
                options = tuple((row["decision_index"], text(locale, "recordings.match.decision",
                    trick=(row["decision_index"] - 1) // 3 + 1,
                    player=_named_seat(state, locale, row["acting_player_id"]), card=row["actual_card"]))
                    for row in state["decision_preparation"]["decisions"] if row["state"] == "prepared")
            control = select_field(locale, name, key, options, value)
        elif field.control_type == "checkbox":
            control = (f'<label><input type="checkbox" name="{name}"'
                       f'{" checked" if value else ""}{" required" if field.clear_after_rejection else ""}>'
                       f'{translated(locale, key)}</label>')
        elif field.control_type == "textarea":
            control = f'<label>{translated(locale, key)}<textarea name="{name}">{escape(str(value))}</textarea></label>'
        else:
            control = input_field(locale, name, key, value)
        if name in {"game_id", "snapshot_id", "external_match_id", "source_player_id"} or name.endswith("_platform_id"):
            technical += control
        elif analysis and name in ADDITIONAL_FIELDS:
            additional += control
        elif analysis and name == "use_profile_presets" and profiles_available:
            fields += control
        elif analysis and name != "decision_index":
            advanced += control
        else:
            fields += control
    if simplified and not profiles_available:
        advanced += paragraph(locale, "analysis.no_opponents")
    trailing_content = (disclosure(locale, "analysis.technical", paragraph(locale, "task.analysis_help") + advanced)
                        if advanced else "")
    if additional:
        trailing_content += disclosure(locale, "analysis.additional", additional)
    if technical:
        fields += disclosure(locale, "task.technical", technical, technical=True)
    markup = restore_controls(form(locale, f"/matches/api/v1/{'analysis' if analysis else 'operation'}", fields,
                f"task.match.action.{operation}", primary=primary, disabled=disabled,
                trailing_content=trailing_content,
                destructive=operation in {"clear_position", "truncate_plays", "remove_commentary",
                    "remove_response_link", "clear_player_statistics_snapshot"},
        confirm_key="task.match.remove_note_help" if operation == "remove_commentary" else None), remembered)
    return native_analysis_form(markup) if simplified else markup


def _card_form(state, handle, locale, operation, binding, *, cards=(), play=False, guidance_key=None):
    if not play:
        prefix = operation.removeprefix("set_")
        game = state["game"]
        fields = paragraph(locale, "match_evidence.help." + prefix)
        fields += compact_card_selector(locale, mode="set", selected=cards, balanced_grid=True,
            game_type=None if game["declaration"] is None else game["declaration"]["game_type"],
            guidance_key=guidance_key or ("match_evidence.select_exact" if operation == "set_perspective_hand"
                                          else "match_evidence.select_pair"),
            guidance_values={"count": 10} if operation == "set_perspective_hand" else {},
            capacity=10 if operation == "set_perspective_hand" else 2).replace(
                'name="cards"', f'name="evidence_{prefix}"')
        fields += '<button type="submit" class="primary" name="recording_action" value="' + prefix
        fields += '_selected" formnovalidate>' + translated(locale, "compact.save") + '</button>'
        return fragment(prefix + "_selected", '<div class="form-grid">' + fields + '</div>')
    fields = hidden("managed_handle", handle) + hidden("operation", operation)
    fields += hidden("card_selection", binding)
    game = state["game"]
    fields += compact_card_selector(locale, mode="play", cards=cards, balanced_grid=True,
        game_type=None if not game or game["declaration"] is None else game["declaration"]["game_type"],
        capacity=1)
    return form(locale, "/matches/cards", fields, "compact.record", primary=True)


def _evidence_action(handle, locale, operation, binding, intent):
    marker = operation.removeprefix("set_") + "_" + intent
    return fragment(marker, '<div class="form-grid"><button type="submit" class="secondary" name="recording_action" value="' + marker
        + '" formnovalidate>' + translated(locale, "compact.evidence." + marker) + '</button></div>')


def _evidence(state, handle, locale, bindings, *, hand_only=None, completion=False):
    game = state["game"]
    if game is None:
        return ""
    content = ""
    opened = initial_source_editor(game, state.get("perspective_player_id"))
    for operation, name in (("set_perspective_hand", "perspective_initial_hand"),
                             ("set_original_skat", "original_skat"),
                             ("set_discarded_cards", "discarded_cards")):
        if hand_only is not None and (name == "perspective_initial_hand") != hand_only:
            continue
        if completion and name == "discarded_cards" and saved_hand(game):
            continue
        cards = game[name]
        owner = _hand_editor_owner(state) if operation == "set_perspective_hand" else None
        if operation == "set_perspective_hand" and owner is None:
            continue
        pair = completion and owner is None
        if pair:
            content += '<div class="match-completion-pair">'
        content += accepted_evidence(locale, game, name,
            **({"player": _name(state, locale, owner)} if owner is not None else {}))
        if name == "discarded_cards" and saved_hand(game):
            continue
        binding = bindings.get(operation, "")
        editor = _card_form(state, handle, locale, operation, binding, cards=cards,
            guidance_key="completion.select_pair" if pair else None)
        if cards is not None and name == "perspective_initial_hand":
            editor += _evidence_action(handle, locale, operation, binding, "unknown")
        identity = "match-initial-hand" if owner is not None else "match-" + name.replace("_", "-")
        caption = (translated(locale, "task.match.initial_hand", player=_name(state, locale, owner))
                   if owner is not None else translated(locale, f"task.match.action.{operation}"))
        if completion and owner is None:
            action = "original_skat" if name == "original_skat" else "final_discards"
            caption = translated(locale, "completion.edit_" + action if cards else "completion.enter_" + action)
        content += (f'<details class="advanced-settings match-source-editor" data-source="{name}"'
            + (' open' if name == opened and not completion else '') + f'><summary id="{identity}">'
            + caption + '</summary>' + editor + '</details>')
        if pair:
            content += '</div>'
    identity = "match-original-ten" if hand_only else "match-evidence"
    return (f'<section id="{identity}" class="match-sources" tabindex="-1">' + content
            + '</section>') if content else ""


def _explicit_hand_evidence(state, handle, locale, bindings):
    game = state["game"]
    if not saved_hand(game) or game["discarded_cards"] != []:
        return ""
    return ('<div id="match-hand-evidence">' + paragraph(locale, "match_evidence.legacy_empty")
        + _evidence_action(handle, locale, "set_discarded_cards",
            bindings.get("set_discarded_cards", ""), "unknown") + '</div>')


def _annotations(state, handle, locale):
    game = state["game"]
    if game is None or not game["plays"]:
        return paragraph(locale, "task.match.annotations_blocked")
    content = paragraph(locale, "task.match.annotations_help")
    content += operation_form(state, handle, locale, "set_commentary")
    for note in game["commentaries"]:
        content += '<article><p>' + escape(note["text"]) + '</p>'
        identity = hidden("commentary_id", note["commentary_id"])
        content += operation_form(state, handle, locale, "set_commentary", values=note, extra=identity)
        content += operation_form(state, handle, locale, "remove_commentary", extra=identity)
        content += paragraph(locale, "task.match.remove_note_help")
        content += operation_form(state, handle, locale, "set_response_link", extra=identity)
        for link in game["response_links"]:
            if link["commentary_id"] == note["commentary_id"]:
                content += operation_form(state, handle, locale, "set_response_link", values=link,
                                           extra=identity + hidden("link_id", link["link_id"]))
                content += operation_form(state, handle, locale, "remove_response_link",
                                           extra=hidden("link_id", link["link_id"]))
        content += '</article>'
    return content


def _statistics(state, handle, locale):
    content = paragraph(locale, "task.match.statistics_help")
    for player in state["participants"]:
        snapshot = player["statistics_snapshot"]
        record = {} if snapshot is None else snapshot["statistics_record"]
        source = record.get("source", {})
        values = {**record.get("statistics", {}), **(record.get("exact_counts") or {}),
                  "games_played": record.get("games_played", ""),
                  "observed_at": source.get("captured_at", ""),
                  "source_type": source.get("source_type", "manual_entry"),
                  "source_name": source.get("source_name", ""), "notes": source.get("notes", "")}
        content += '<article><h3>' + escape(_name(state, locale, player["player_id"])) + '</h3>'
        content += paragraph(locale, "task.statistics.temporal." + player["statistics_temporal_status"])
        content += paragraph(locale, "task.statistics.profile")
        content += operation_form(state, handle, locale, "set_player_statistics_snapshot",
                                   values=values, extra=hidden("player_id", player["player_id"]))
        if snapshot is not None:
            content += operation_form(state, handle, locale, "clear_player_statistics_snapshot",
                                       extra=hidden("player_id", player["player_id"]))
        content += technical_details(locale, {key: player[key] for key in (
            "statistics_snapshot", "normalized_profile", "profile_confidence",
            "profile_classification", "profile_derivation_status", "recommended_policy_preset",
            "actionable_policy_preset", "profile_explanations")}) + '</article>'
    return content


def _recording_status(position, locale):
    """Format captured accepted counts only; completion remains the position's status."""
    if position.game_state != "play_in_progress":
        return translated(locale, f"task.match.status.{position.game_state}")
    plays, tricks = position.play_count, position.completed_trick_count
    if (type(plays) is not int or type(tricks) is not int
            or not 0 < plays < 3 * COMPLETED_TRICK_COUNT or tricks != plays // 3):
        raise ValueError("Partial recording counts must describe a normal incomplete play trace.")
    remainder = plays - 3 * tricks
    caption = translated(locale, "task.match.partial", count=tricks, total=COMPLETED_TRICK_COUNT)
    if remainder:
        caption += translated(locale, f"task.match.partial.cards_{remainder}", trick=tricks + 1)
    return caption


def _game_overview(state, view, locale):
    positions = ''
    for round_number in range(1, 13):
        positions += '<section><h3 class="match-round-heading">' + translated(locale, "task.match.round", number=round_number) + '</h3><div class="round-slots">'
        for position in view.positions[(round_number - 1) * 3:round_number * 3]:
            selected = position.match_position == view.selected_position
            following = position.match_position == view.next_position
            positions += (f'<a class="match-tile{" selected" if selected else ""}" '
                f'href="/matches/position/{position.match_position}#match-recording" data-status="{position.game_state}"'
                f'{" aria-current=\"page\"" if selected else ""}>'
                + '<strong class="match-tile-title">'
                + translated(locale, "task.match.position", number=position.match_position)
                + '</strong><span class="match-tile-status">'
                + _recording_status(position, locale) + '</span>'
                + '<span class="match-tile-markers">')
            if selected:
                positions += '<span>' + translated(locale, "task.match.selected") + '</span>'
            if following:
                positions += '<span>' + translated(locale, "task.match.next") + '</span>'
            positions += '</span><span class="match-tile-participants">'
            for seat in ("forehand", "middlehand", "rearhand"):
                positions += '<span><b>' + translated(locale, f"creation.seat.{seat}") + ':</b> ' + escape(
                    _name(state, locale, getattr(position, f"{seat}_player_id"))) + '</span>'
            positions += '</span></a>'
        positions += '</div></section>'
    return ('<section id="match-games" class="panel" tabindex="-1" aria-labelledby="match-games-heading">'
        + '<h2 id="match-games-heading">' + translated(locale, "task.match.overview") + '</h2>'
        + paragraph(locale, "task.match.navigation_help")
        + '<p><a href="#match-recording">' + translated(locale, "task.match.selected") + '</a></p>'
        + positions + '</section>')


def _recording_navigation(view, locale, *, terminal):
    content = ""
    if view.next_position is None:
        content += paragraph(locale, "task.match.all_complete")
    elif view.next_position != view.selected_position:
        content += '<p>' + translated(locale, "task.match.next") + ': '
        content += ('<a' + (' class="button-link"' if terminal else '')
            + f' href="/matches/position/{view.next_position}#match-recording">'
            + translated(locale, "task.match.open_game" if terminal else "task.match.first_unfinished",
                         number=view.next_position) + '</a></p>')
    content += '<p><a href="#match-games">' + translated(locale, "task.match.overview") + '</a></p>'
    return '<div class="content-stack">' + content + '</div>' if terminal else content


def _match_live_controls(state, locale, handle, terminal=False, **options):
    def fields(route):
        return (hidden("managed_handle", handle) + hidden("expected_revision", state["workspace_revision"])
                + hidden("live_binding", state["live_bindings"][route]))
    return render_live_controls(locale, state["live"].effort, terminal, MATCH_LIVE_ROUTES, fields,
                                block_label="analysis.live.apply_match", **options)


def match_preparation(app, active, state, locale, number, *, score_for=None):
    title = active.workspace.match_definition.title
    slot = active.workspace.slots[active.selected_position - 1]
    live = "live" in state and slot.picked_up
    caption = (state.get("display_name") or title or number) if live else (
        f"{title} · {number}" if title else number)
    state["pickup_section"] = render_preparation(active, locale, session=False, title=caption,
        live_tools=(lambda owner: _match_live_controls(state, locale, active.handle, bidding=True,
                    hand_owner=owner)) if live else None,
        score=lambda actor: None if score_for == (active.selected_position, actor)
        else match_bidding_score(app, active, actor))
    state["live_pickup"] = bool(live and state["pickup_section"])


def render_task_first_match_v1(state, view, *, managed_handle: str, locale="en", transfer="",
                               recovery=None, card_bindings=None, event_score="", event_setup="", event_archive=""):
    card_bindings = card_bindings or {}
    handle = managed_handle
    progress = state["progress"]
    body = '<p><strong>' + translated(locale, "task.match.progress") + ':</strong> ' + translated(
        locale, "task.match.progress_value", observed=progress["observed_game_count"],
        complete=progress["complete_play_trace_count"], passed=progress["passed_deal_count"]) + '</p>'
    short_ended = sum(position.recording_rule_end is not None and position.play_count < 30
                      for position in view.positions)
    if short_ended:
        body += paragraph(locale, "recording.null_end.match_count", count=short_ended)
    if progress.get("result_only_count"):
        body += paragraph(locale, "result_only.count", count=progress["result_only_count"])
    game = state["game"]
    task = match_navigation(locale, state.get("display_name") or state["match"]["title"] or
                            text(locale, "task.identity.matches"), view.selected_position,
                            review=f"/matches/review/{view.selected_position}")
    task += '<!-- operation-feedback --><h2 id="match-recording-heading">' + translated(
        locale, "task.match.game_heading", number=view.selected_position) + '</h2>'
    task += event_score
    saved_result = state.get("result_only")
    terminal = view.selected.game_state in {"play_complete", "passed_deal", "rule_ended", "gift_ended", "result_only"}
    landing = "next-card-" + card_bindings.get("append_plays", "")
    compact_end = terminal and "completion_boundary" in state
    if saved_result:
        task += '<p class="match-recording-status">' + _recording_status(view.selected, locale)
        task += ' · ' + escape(_named_seat(state, locale, saved_result.declarer_player_id))
        task += ' · ' + translated(locale, "result_only." + saved_result.result)
        task += f' · {saved_result.settled_game_value:+d}</p>'
    elif terminal and "live" in state:
        tag = "p" if compact_end else "h3"
        task += f'<{tag} class="match-recording-status" tabindex="-1" id="{landing}">' + _recording_status(view.selected, locale) + f'</{tag}>'
    else:
        task += '<p class="match-recording-status">' + _recording_status(view.selected, locale) + '</p>'
    if terminal and not compact_end:
        task += _recording_navigation(view, locale, terminal=True)
    completion = ""
    observations = ""
    if "completion_boundary" in state:
        from .completion_rendering import completion_panel, table_names
        completion, observations = completion_panel(locale, state["completion_boundary"],
            table_names(locale, state["recorded_progress"].players),
            handle=handle, selection=state["observation_binding"], session=False,
            navigation=_recording_navigation(view, locale, terminal=True) if terminal else "",
            match_evidence=_evidence(state, handle, locale, card_bindings, hand_only=False,
                                     completion=True) if terminal else "")
        if terminal:
            task += completion
    seats_info = '<dl class="match-game-seats">' + ''.join('<div><dt>' + translated(
        locale, f"creation.seat.{seat}") + '</dt><dd>' + escape(_name(
            state, locale, getattr(view.selected, f"{seat}_player_id"))) + '</dd></div>'
        for seat in ("forehand", "middlehand", "rearhand")) + '</dl>'
    seats_info += '<p id="match-recording-perspective">' + translated(locale,
        "creation.match.recording_perspective", player=_name(
             state, locale, state.get("perspective_player_id"))) + '</p>'
    if not compact_end:
        task += seats_info
    task += '<div id="match-recovery-feedback"></div>' + ("" if recovery is None else recovery[0])
    if compact_end:
        recording = task
        task = observations + seats_info
    recorded = state.get("recorded_progress")
    preparation = state.get("pickup_section", "")
    auction = ""
    preplay = game and game["declaration"] is None and "live" in state
    controls = ""
    draft_token = (f'{state["bidding_binding"]}.{state["bid_draft"]}'
                   if state.get("bid_draft") is not None else None)
    recorder = None
    winner = state.get("winner")
    pickup = state.get("live_pickup")
    if preplay and not winner and not pickup:
        task += _evidence(state, handle, locale, card_bindings, hand_only=True)
    bidding = ""
    if state.get("bidding") or game and game["declaration"] is None and "bidding_binding" in state:
        seats = tuple(getattr(view.selected, seat + "_player_id") for seat in
                      ("forehand", "middlehand", "rearhand"))
        fields = (hidden("managed_handle", handle) + hidden("expected_revision",
                  state["workspace_revision"]) + hidden("match_position", view.selected_position)
                  + hidden("bidding_binding", state["bidding_binding"]))
        names = {p: _named_seat(state, locale, p) for p in seats}
        if preplay and state.get("auction_phase"):
            turn = winner or replay_bidding(seats, state["bidding"])
            if turn.actor:
                recorder = render_live_recorder(locale, turn, names=names,
                    events=state["bidding"], fields=fields, route="/matches/api/v1/operation",
                    path=f"/matches/position/{view.selected_position}", binding=state["bidding_binding"],
                    draft=state.get("bid_draft"))
        bidding = render_bidding(locale, seats=seats, names=names,
            events=state["bidding"], route="/matches/api/v1/operation", fields=fields,
            history_only=bool(recorder or winner))
        if "live" in state and game and game["declaration"]:
            bidding = disclosure(locale, "bidding.title", bidding)
    elif game and game["declaration"] or view.selected.slot_kind == "passed_deal":
        bidding = paragraph(locale, "bidding.unknown")
    if "live" in state and game and not pickup:
        controls = _match_live_controls(state, locale, handle, terminal,
            bid_draft=draft_token, bidding=bool(recorder or winner),
            hand_owner=MATCH_RECORDING_FORM_ID if state.get("hand_draft") else None)
    if state.get("auction_phase") and "live" in state:
        from .auction_rendering import live_auction_panel, render_bidding_score, winner_panel
        caption = (state.get("display_name") or state["match"]["title"] or text(locale, "task.identity.matches"))
        score = ""
        if (recorder or winner) and "bidding_score" in state:
            score = render_bidding_score(locale, *state["bidding_score"], position=view.selected_position,
                player=_named_seat(state, locale, state["perspective_player_id"]))
        if winner:
            preparation = ""
            auction = winner_panel(locale, live=state["live"], turn=winner,
                caption=caption,
                player=_named_seat(state, locale, winner.declarer), view=state["hand_view"],
                handle=handle, pickup_selection=state["pickup_selection"], session=False,
                editor=operation_form(state, handle, locale, "set_declaration", primary=True),
                draft=state["hand_draft"], controls=controls, score=score,
                path=f"/matches/position/{view.selected_position}", missing_hand=not game["perspective_initial_hand"])
        else:
            caption += " · " + text(locale, "accounting.game_number", number=view.selected_position)
            caption += " · " + _name(state, locale, state.get("perspective_player_id"))
            auction = live_auction_panel(locale, state["live"], state["auction_phase"], controls,
                caption, state["bidding_binding"], f"/matches/position/{view.selected_position}",
                recorder=recorder, draft_token=draft_token, score=score)
        task += auction
        if winner:
            task += _evidence(state, handle, locale, card_bindings, hand_only=True)
    if preparation:
        if controls and not auction and not pickup:
            preparation = preparation.removesuffix("</section>") + controls + "</section>"
        if not auction or state["bidding"]:
            task += preparation
    secondary = bidding
    if pickup:
        secondary += _evidence(state, handle, locale, card_bindings, hand_only=True)
    live_play = "live" in state and view.workflow.primary_action == "append_plays"
    if game is not None:
        if not auction and not preparation and not live_play:
            task += controls
        if auction and preparation and not state["bidding"]:
            task += disclosure(locale, "bidding.short", preparation)
        if game["declaration"] is None and not winner:
            secondary += '<div id="match-declaration"><h3>' + translated(locale, "declaration.title") + '</h3>'
            secondary += operation_form(state, handle, locale, "set_declaration", primary=True) + '</div>'
        elif game["declaration"] is not None:
            secondary += accepted_declaration_summary(locale, game["declaration"],
                _named_seat(state, locale, game["declarer_player_id"]))
        if compact_end:
            secondary += _evidence(state, handle, locale, card_bindings, hand_only=True, completion=True)
        else:
            secondary += _evidence(state, handle, locale, card_bindings, hand_only=False if preplay else None)
    if not live_play:
        task += disclosure(locale, "pickup.other_entry", secondary) if pickup else secondary
    task += '<div><div>' if live_play or compact_end else '<div class="recording-progress-layout"><div>'
    if recorded is not None and recorded.rule_end is not None:
        if not compact_end:
            task += '<h3>' + translated(locale, "recording.null_end.title") + '</h3>'
        task += paragraph(locale, "recording.null_end.detail", player=_name(
            state, locale, recorded.rule_end.declarer_player_id),
            trick=recorded.rule_end.trick_number)
    elif view.workflow.primary_action == "start_game":
        task += '<h3>' + translated(locale, "task.match.action.start_game") + '</h3>'
        task += form(locale, "/matches/api/v1/operation", _hidden(state, handle, "start_game"),
                     "task.match.action.start_game", primary=True)
        task += form(locale, "/matches/api/v1/operation", _hidden(state, handle, "mark_passed_deal"),
                     "task.match.action.mark_passed_deal")
        if "result_binding" in state:
            task += disclosure(locale, "result_only.record", _result_only_form(state, handle, locale))
    elif live_play:
        actor = view.selected.next_player_id
        perspective = state.get("perspective_player_id")
        help_key = card_selection_explanation(game, perspective, actor, view.selected.card_selection_scope)
        help_text = translated(locale, help_key, player=_name(state, locale, actor))
        fields = hidden("managed_handle", handle) + hidden("operation", "append_plays")
        fields += hidden("card_selection", card_bindings["append_plays"])
        task += direct_recorder(locale, declaration=game["declaration"],
            completion=completion,
            progress=recorded, actor=actor, perspective=perspective,
            live=state["live"], cards=view.selected.selectable_cards,
            scope_help=f'<p id="match-card-selection-help">{help_text}</p>',
            route="/matches/cards", fields=fields, anchor=landing)
    elif view.workflow.primary_action == "append_plays":
        task += '<h3>' + translated(locale, "task.record_next_card",
            player=_named_seat(state, locale, view.selected.next_player_id)) + '</h3>'
        task += '<p id="match-card-selection-help">' + translated(locale,
            card_selection_explanation(game, state.get("perspective_player_id"), view.selected.next_player_id,
                                       view.selected.card_selection_scope),
            player=_name(state, locale, view.selected.next_player_id)) + '</p>'
        task += paragraph(locale, "recovery.trick", number=view.selected.completed_trick_count + 1)
        if recorded is not None:
            task += render_current_trick(recorded, locale)
        task += _card_form(state, handle, locale, "append_plays", card_bindings.get("append_plays", ""),
                           cards=view.selected.selectable_cards, play=True)
    totals = "" if live_play or recorded is None or saved_result else render_recorded_summary(recorded, locale)
    task += '</div>' + totals + '</div>'
    if live_play:
        task += controls + secondary
    if game is not None:
        derived = render_unplayed_cards(state.get("unplayed_cards"), locale,
            original_skat=game["original_skat"], discarded_cards=game["discarded_cards"])
        task += derived
        history = (recovery[1] if recovery is not None else "" if recorded is None
                   else render_recorded_history(recorded, locale))
        task += disclosure(locale, "trick_progress.title", history) if live_play and history else history
    if not terminal:
        task += _recording_navigation(view, locale, terminal=False)
    variant = "panel live-completion" if compact_end else "panel"
    if compact_end:
        task = recording + disclosure(locale, "completion.details", task)
    body += f'<section id="match-recording" class="{variant}" tabindex="-1" aria-labelledby="match-recording-heading">' + task + '</section>'
    body += _game_overview(state, view, locale)
    body += transfer
    body += disclosure(locale, "task.match.annotations", _annotations(state, handle, locale))
    metadata = {**state["match"], **state["source"],
        "match_timecode_start": state["source"]["match_timecode"]["start"],
        "match_timecode_end": state["source"]["match_timecode"]["end"]}
    for index, player in enumerate(state["participants"], 1):
        metadata[f"player_{index}_label"] = player["player_label"]
        metadata[f"player_{index}_platform_id"] = player["platform_player_id"]
    body += '<div id="match-metadata" tabindex="-1"><!-- metadata-operation-feedback -->' + disclosure(locale, "task.match.metadata", render_fixed_match_format_v1(locale) + paragraph(locale, "task.match.metadata_help")
        + event_setup + operation_form(state, handle, locale, "update_match_metadata",
                                      values=metadata)) + '</div>'
    body += disclosure(locale, "task.match.statistics", _statistics(state, handle, locale))
    corrections = paragraph(locale, "task.match.correction_help")
    if saved_result and "result_binding" in state:
        corrections += _result_only_form(state, handle, locale)
    if view.selected.slot_kind == "empty":
        corrections += operation_form(state, handle, locale, "start_game")
        corrections += operation_form(state, handle, locale, "mark_passed_deal")
    if game is not None:
        if game["declaration"] is not None:
            corrections += '<div id="match-declaration"><h3>' + translated(locale, "declaration.title") + '</h3>'
            corrections += operation_form(state, handle, locale, "set_declaration", values={
                **game["declaration"], "declarer_player_id": game["declarer_player_id"]}) + '</div>'
            corrections += _explicit_hand_evidence(state, handle, locale, card_bindings)
            corrections += disclosure(locale, "declaration.clear", form(locale,
                "/matches/api/v1/operation", _hidden(state, handle, "set_declaration")
                + hidden("declaration_form", "match-clear")
                + hidden("declaration_selection", state.get("declaration_bindings", {}).get("match-clear", ""))
                + '<label><input type="checkbox" name="confirm_clear" required>'
                + translated(locale, "declaration.confirm_clear") + '</label>', "declaration.clear"))
        corrections += operation_form(state, handle, locale, "set_game_timecode", values={
            "game_timecode_start": game["game_timecode"]["start"], "game_timecode_end": game["game_timecode"]["end"]})
        if view.selected.can_record_play:
            corrections += operation_form(state, handle, locale, "append_plays")
        corrections += operation_form(state, handle, locale, "truncate_plays")
        corrections += operation_form(state, handle, locale, "mark_passed_deal", extra=(
            '<label><input type="checkbox" name="confirm_replace" required>'
            + translated(locale, "task.field.confirm_replace") + '</label>'))
    corrections += operation_form(state, handle, locale, "clear_position")
    corrections += form(locale, "/matches/api/v1/reload", hidden("managed_handle", handle)
                        + hidden("match_position", view.selected_position), "common.action.reload")
    body += disclosure(locale, "task.match.corrections", event_archive + corrections)
    body += '<section class="recording-file"><h3>' + translated(locale, "result.match_recording_file")
    body += '</h3><p><a href="/matches/downloads/workspace.json" download>' + translated(locale, "task.match.download") + '</a></p>'
    body += technical_details(locale, {"match_id": state["match"]["match_id"],
        "workspace_revision": state["workspace_revision"], "position_view": state["position_view"]},
        caption_key="result.match_recording_details") + '</section>'
    # HTML implicit submission uses the first associated submit button in tree
    # order, even when the visible correction editor follows the evidence panels.
    default_submitter = ('' if game is None or state.get("hand_draft") else
        f'<button type="submit" form="{MATCH_RECORDING_FORM_ID}" name="recording_action" '
        'value="set_declaration" hidden tabindex="-1" aria-hidden="true"></button>')
    return '<div id="task-first-match">' + default_submitter + body + '</div>'
