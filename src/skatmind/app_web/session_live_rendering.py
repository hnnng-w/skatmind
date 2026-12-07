"""Native card entry with party outcomes from the admitted whole-game simulation."""

import re
from html import escape

from skatmind.errors import SkatMindError

from .analysis_controls import effort_select
from .compact_card_rendering import _card_face, compact_recorded_card
from .forced_card_guidance import ForcedCardGuidance
from .live_effort_preferences import cent_scope
from .live_pickup_draft import PICKUP_OWNER
from .ordinary_result_numbers import ordinary_scalar
from .recorded_trick_rendering import render_recorded_summary
from .session_live_advice import LIVE_ROUTES, control_binding
from .stateful_localization import card_name, text, translated
from .task_first_rendering import disclosure, form, hidden, paragraph
from .workflow_state import StaleFrontendWorkflowRevisionError


def live_controls(active, locale, ended, *, bid_draft=None, bidding=False, hand_owner=None):
    scope = None
    if active.live.effort is not None and not ended:
        try:
            scope = cent_scope(active)
        except (OSError, ValueError, SkatMindError, StaleFrontendWorkflowRevisionError):
            pass  # Do not offer a round scope when its recording cannot be verified.

    def fields(route):
        return (hidden("managed_handle", active.handle)
                + hidden("expected_revision", active.state.revision)
                + hidden("live_binding", control_binding(active, route,
                         scope=scope if route == LIVE_ROUTES[1] else None)))
    return render_live_controls(locale, active.live.effort, ended, LIVE_ROUTES, fields,
                                block_label="analysis.live.apply_cent" if scope else None,
                                bid_draft=bid_draft, bidding=bidding, hand_owner=hand_owner)


def render_live_controls(locale, effort, ended, routes, binding_fields, *,
                         block_label=None, bid_draft=None, bidding=False, hand_owner=None):
    status = paragraph(locale, "analysis.live.inactive" if effort is None
                       else "analysis.live.active")

    def control(route, label, fields=""):
        bindings = binding_fields(route)
        markup = form(locale, route, bindings + fields, label,
                      submitter=("_bid_draft", bid_draft) if bid_draft else None)
        if hand_owner:
            token = re.search(r'name="live_binding" value="([0-9a-f]{64})"', bindings)[1]
            marker = f'form="{hand_owner}" data-hand-native'
            markup = markup.replace('<select ', f'<select {marker} ').replace(
                '<input type="checkbox"', f'<input {marker} type="checkbox"')
            action = "pickup_action" if hand_owner == PICKUP_OWNER else "hand_action"
            markup = markup.replace('<button ', f'<button {marker} formnovalidate '
                f'name="{action}" value="{route.rsplit("-", 1)[1]}.{token}" ')
        return markup

    if effort is None:
        return status if ended else status + control(routes[0], "analysis.live.start")
    choices = effort_select(locale, "analysis_effort", "analysis.effort", effort)
    if block_label:
        choices += ('<label><input type="checkbox" name="apply_block" value="on"> '
                    + translated(locale, block_label) + '</label>')
    effort_control = "" if ended else control(routes[1], "analysis.live.apply", choices)
    if bidding:
        label = translated(locale, "bidding.effort",
                           effort=text(locale, "analysis.effort." + effort))
        return (f'<details class="bid-effort"><summary>{label}</summary>{effort_control}</details>'
                + control(routes[2], "analysis.live.stop"))
    return status + effort_control + control(routes[2], "analysis.live.stop")


def _tile(locale, card, *, marker=None, best=False, metrics=""):
    badge = ""
    if marker:
        star = '<span aria-hidden="true">★ </span>' if best else ''
        badge = f'<span class="live-badge">{star}{translated(locale, marker)}</span>'
    return (f'<div class="live-tile" data-card="{card}"' + (' data-best' if best else '') + '>'
            + badge + '<span class="live-identity">' + _card_face(card)
            + '<span>' + escape(card_name(locale, card)) + '</span></span>'
            + (f'<span class="live-result">{metrics}</span>' if metrics else '') + '</div>')


def _compared_choices(locale, outcome):
    best = outcome.tied_best_cards
    candidates = {c.card: c for c in outcome.candidates}
    shown = outcome.ranked_cards
    leader = candidates[best[0]]
    same_count = [candidates[card] for card in shown if card not in best
                  and candidates[card].successes == leader.successes]
    show_score = any(c.total_game_score != leader.total_game_score for c in same_count)
    show_margin = any(c.total_game_score == leader.total_game_score for c in same_count)
    objective = translated(locale, "analysis.live." + outcome.settings.objective,
                           party=text(locale, "trick_progress." + outcome.local_side))
    money = outcome.money_basis in ("net", "gross")
    if money:
        objective = translated(locale, "analysis.live.money_objective") + " " + objective
    elif outcome.money_basis == "unavailable":
        objective += " " + translated(locale, "analysis.live.money_missing_bid")
    result = ""
    alternatives = ""
    count = outcome.completed_common_worlds
    for card in shown:
        row = candidates[card]
        successes = row.successes
        # The three common counts (25/100/400) need at most two decimal places.
        percentage = ordinary_scalar(100 * successes / count, "g", locale=locale)
        metrics = ('<span class="live-frequency"><b>'
                   + translated(locale, "analysis.live.percent", value=percentage)
                   + '</b><span>' + translated(locale, "analysis.live.samples",
                                               successes=successes, count=count)
                   + '</span></span>')
        marker = "analysis.live.alternative"
        if card in best:
            marker = "rollout.marker.tied" if len(best) > 1 else "rollout.marker.recommended"
        if money:
            # Half a cent / 400 = 0.0000125 EUR. Seven places cover every native
            # effort exactly; Fraction formatting never passes through a float.
            units, decimals = format(row.expected_personal_eur, ".7f").split(".")
            amount = units + text(locale, "rollout.number.decimal_separator") + (
                decimals.rstrip("0").ljust(2, "0"))
            metrics = ('<span class="live-return"><b>' + translated(
                locale, "analysis.live.money_" + outcome.money_basis, amount=amount)
                + '</b></span>') + metrics
        elif successes == leader.successes:
            for show, key, total in ((show_score, "result.mean_score", row.total_game_score),
                                     (show_margin, "analysis.live.final_margin",
                                      row.total_point_margin)):
                if show and total is not None:
                    metrics += ('<span class="live-secondary">' + translated(locale, key)
                                + ': <b>' + ordinary_scalar(total / count, locale=locale)
                                + '</b></span>')
        tile = _tile(locale, card, marker=marker, best=card in best, metrics=metrics)
        if card in best:
            result += tile
        else:
            alternatives += tile
    result += f'<p class="live-objective">{objective}</p>'
    if alternatives:
        result += disclosure(locale, "analysis.live.other_choices", alternatives)
    calculation = paragraph(locale, "live_capture.calculation", count=count,
                            seed=outcome.settings.random_seed)
    if same_count and not money:
        calculation += paragraph(locale, "analysis.live.tie_" + outcome.settings.objective)
    return result + disclosure(locale, "batch.calculation", calculation)


def render_card_advice(locale, live, cards, *, own_turn):
    outcome = live.outcome
    identity = ""
    if live.effort is None:
        body = paragraph(locale, "analysis.live.inactive")
    elif not own_turn:
        body = paragraph(locale, "live_capture.observation")
    elif live.card_running:
        body = paragraph(locale, "guided.running")
    elif live.unavailable:
        body = paragraph(locale, "analysis.live.unavailable")
    elif isinstance(outcome, ForcedCardGuidance) and tuple(cards) == (outcome.card,):
        identity = ' id="forced-card-guidance"'
        body = _tile(locale, outcome.card, marker="analysis.live.forced")
    elif getattr(outcome, "status", None) == "complete" and set(cards) == set(outcome.ranked_cards):
        identity = ' id="live-recommendation"'
        body = _compared_choices(locale, outcome)
    else:
        body = paragraph(locale, "analysis.live.unavailable")
    return f'<aside class="card-advice"{identity}>' + body + '</aside>'


def _direct_card_order(cards, game_type):
    """Order only the supplied choices for the native Live buttons."""
    if game_type == "null":
        ranks = ("A", "K", "Q", "J", "10", "9", "8", "7")
        jacks = ()
    else:
        ranks = ("A", "10", "K", "Q", "9", "8", "7")
        jacks = tuple(card for card in ("CJ", "SJ", "HJ", "DJ") if card in cards)
    suits = "CSHD"
    if game_type in ("clubs", "spades", "hearts", "diamonds"):
        trump = game_type[0].upper()
        suits = trump + suits.replace(trump, "")
    return jacks + tuple(suit + rank for suit in suits for rank in ranks if suit + rank in cards)


def direct_recorder(locale, *, declaration, progress, actor, perspective, live, cards, scope_help,
                    route, fields, anchor, completion=""):
    players = progress.players
    names = {p.player_id: p.player_label or text(locale, "task.player", number=p.fallback_number)
             for p in players}
    # Equal saved display names are valid. Identify those seats explicitly on the table.
    table_names = names.copy()
    for p in players:
        if tuple(names.values()).count(names[p.player_id]) > 1:
            table_names[p.player_id] += " — " + text(locale, "creation.seat." + p.seat)
    actor_index = next(i for i, player in enumerate(players) if player.player_id == actor)
    current = progress.tricks[-1] if progress.tricks else None
    accepted = current.plays if current and current.prefix is None else ()
    contract = [translated(locale, "task.value." + progress.game_type)]
    contract.extend(translated(locale, "declaration." + flag)
                    for flag in ("hand_game", "schneider_announced", "schwarz_announced", "ouvert")
                    if declaration[flag])
    title = " · ".join((*contract, translated(locale, "recovery.trick",
                                             number=progress.completed_count + 1)))
    rows = []
    for i in range(3):
        if i < len(accepted):
            play = accepted[i]
            name, face = table_names[play.player_id], compact_recorded_card(locale, play.card)
        else:
            name = table_names[players[(actor_index + i - len(accepted)) % 3].player_id]
            face = "—"
        marker = ' aria-current="step"' if i == len(accepted) else ''
        rows.append(f'<li{marker}><span>{escape(name)}</span> <b>{face}</b></li>')
    player = names[actor] + " — " + text(locale, "creation.seat." + players[actor_index].seat)
    buttons = ''.join('<button class="secondary" type="submit" name="cards" '
                      + f'value="{card}" aria-label="'
                      + escape(card_name(locale, card), quote=True) + '">' + _card_face(card)
                      + '</button>' for card in _direct_card_order(cards, progress.game_type))
    family = "session" if route == "/sessions/play" else "match"
    play_count = progress.completed_count * 3 + len(accepted)
    history_link = (f'<a href="#{family}-play-{play_count}">'
                    + translated(locale, "trick_progress.title") + '</a>' if play_count else '')
    if family == "session":
        history_link += (' <a href="#session-history">'
                         + translated(locale, "task.session.corrections") + '</a>')
    return ('<section class="direct-capture"><h2>' + title + '</h2>'
            + paragraph(locale, "task.session.perspective",
                        player=table_names.get(perspective, text(locale, "task.unknown")))
            + '<div class="capture-progress"><ol class="capture-trick">' + ''.join(rows) + '</ol>'
            + render_recorded_summary(progress, locale, live=True) + '</div>'
            + render_card_advice(locale, live, cards, own_turn=actor == perspective)
            + f'<h3 tabindex="-1" id="{anchor}">' + translated(locale, "task.record_next_card",
                                                               player=player) + '</h3>'
            + f'<form class="direct-cards" method="post" action="{route}">' + fields
            + f'<fieldset class="compact-cards" data-card-mode="play" data-card-locale="{locale}"'
            + ' data-validation-group="cards"><legend>' + translated(locale, "live_capture.direct")
            + '</legend>' + scope_help + '<div class="card-buttons">' + buttons + '</div>'
            + '<p class="compact-rejected"></p></fieldset></form>' + completion
            + '<p class="capture-links">' + history_link + '</p></section>')
