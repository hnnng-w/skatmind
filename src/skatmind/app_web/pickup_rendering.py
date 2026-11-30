from html import escape

from skatmind.bidding import replay_bidding
from skatmind.deck import get_full_deck
from skatmind.pickup_comparison import CONTRACTS, PickupComparison

from .compact_card_rendering import card_set_display_order, compact_recorded_card
from .ordinary_result_numbers import ordinary_scalar
from .pickup_recording import pickup_binding
from .stateful_localization import card_name, player_name, text, translated
from .task_first_rendering import disclosure, form, hidden, input_field, paragraph, select_field


def contract_name(locale, contract):
    return (
        text(locale, "task.value.null") + " Ouvert"
        if contract == "null_ouvert"
        else text(locale, "task.value." + contract)
    )


def card_faces(locale, cards):
    return " ".join(
        compact_recorded_card(locale, c, show_code=False) for c in card_set_display_order(cards)
    )


def _card_selects(locale, cards, *, required):
    options = [("", "—"), *((c, card_name(locale, c)) for c in card_set_display_order(cards))]
    return (
        '<div class="pickup-pair">'
        + "".join(
            select_field(locale, name, "pickup." + name, options, required=required)
            for name in ("card_one", "card_two")
        )
        + "</div>"
    )


def render_comparison(locale, result, *, draft=False):
    unsupported = ""
    if result.unsupported_contracts:
        unsupported = paragraph(
            locale,
            "pickup.unsupported",
            contracts=", ".join(
                contract_name(locale, contract) for contract in result.unsupported_contracts
            ),
        )
    if result.status != "complete":
        reason = "" if result.status == "net_unavailable" else paragraph(
            locale, "rollout.reason." + result.status)
        return (
            paragraph(
                locale,
                "pickup.net_unavailable"
                if result.status == "net_unavailable"
                else "pickup.incomplete",
                count=result.common_samples,
            )
            + reason + unsupported
        )
    count = result.common_samples
    ranked = result.ranked
    best = ranked[0].total_value
    tied = sum(row.total_value == best for row in ranked)

    def row_html(row):
        label = "rollout.marker.tied" if tied > 1 else "rollout.marker.recommended"
        marker = label if row.total_value == best else "analysis.live.alternative"
        choice = row.choice
        amount = ordinary_scalar(float(row.total_value / count), ".6g", locale=locale)
        value = translated(locale, "pickup." + result.decision.objective, value=amount)
        frequency = ordinary_scalar(100 * row.successes / count, "g", locale=locale)
        body = (
            '<div class="pickup-row"><div><small>'
            + translated(locale, marker)
            + "</small><strong>"
            + escape(contract_name(locale, choice.contract))
            + "</strong><small>"
            + translated(locale, "match_evidence.discarded_cards")
            + "</small>"
            + card_faces(locale, choice.discards)
            + "</div><div><b>"
            + value
            + "</b><br>"
            + translated(locale, "pickup.success", percent=frequency, count=count)
            + "</div>"
        )
        if draft:
            body += (
                f'<button type="button" hidden data-draft-pickup="{choice.contract} '
                + " ".join(choice.discards)
                + '">'
                + translated(locale, "pickup.use")
                + "</button>"
            )
        return body + "</div>"

    body = row_html(ranked[0])
    actual = result.decision.actual
    if actual and actual != ranked[0].choice:
        observed = next((row for row in ranked if row.choice == actual), None)
        if observed:
            body += "<h3>" + translated(locale, "pickup.actual") + "</h3>" + row_html(observed)
    details = paragraph(locale, "pickup.coverage", count=len(ranked), total=result.legal_count)
    details += "".join(row_html(row) for row in ranked[1:])
    return body + unsupported + disclosure(locale, "pickup.alternatives", details)


def render_preparation(active, locale, *, session, title, facts=None):
    if session:
        actor = facts.local_player_id
        if (
            not actor
            or facts.declarer_player_id not in (None, actor)
            or facts.declaration
            or facts.phase not in ("deal", "declaration")
        ):
            return ""
        seats, players = facts.player_ids, facts.players
        events, picked, bid = facts.bidding, facts.picked_up, facts.pickup_bid
        hand, skat = facts.initial_hand_for(actor) or (), facts.known_skat
        route = "/sessions/command"
    else:
        slot = active.workspace.slots[active.selected_position - 1]
        game = slot.observed_game
        if (
            game is None
            or game.declaration is not None
            or not game.perspective_player_id
            or game.declarer_player_id not in (None, game.perspective_player_id)
        ):
            return ""
        actor, seats = game.perspective_player_id, tuple(p.player_id for p in game.players)
        players = active.workspace.match_definition.participants
        events, picked, bid = slot.bidding, slot.picked_up, slot.pickup_bid
        hand, skat = game.perspective_initial_hand or (), game.original_skat or ()
        route = "/matches/api/v1/operation"
    if events:
        turn = replay_bidding(seats, events)
        if turn.declarer != actor:
            return ""
        bid = turn.effective_value
    seat = ("forehand", "middlehand", "rearhand")[seats.index(actor)]
    fields = hidden("managed_handle", active.handle) + hidden(
        "selection", pickup_binding(active, session)
    )
    body = (
        '<section id="prepare-game" class="pickup panel" tabindex="-1" data-unavailable="'
        + translated(locale, "analysis.live.unavailable")
        + '"><h2>'
        + translated(locale, "pickup.title")
        + "</h2><p>"
        + escape(title)
        + " · "
        + escape(player_name(locale, players, actor))
        + " · "
        + translated(locale, "creation.seat." + seat)
        + "</p>"
    )
    if bid is not None:
        body += "<p>" + translated(locale, "task.field.bid_value") + f": <b>{bid}</b></p>"
    if hand:
        body += (
            "<p><b>"
            + translated(locale, "pickup.hand")
            + "</b><br>"
            + card_faces(locale, hand)
            + "</p>"
        )
    if skat:
        body += "<p><b>" + translated(locale, "pickup.skat" if picked else "unplayed.original_skat")
        body += "</b><br>" + card_faces(locale, skat) + "</p>"
    if not picked or len(skat) < 2 or bid is None:
        controls = fields + hidden("pickup_form", "pickup")
        if bid is None:
            controls += input_field(locale, "pickup_bid", "task.field.bid_value", kind="number")
        if len(skat) < 2:
            controls += _card_selects(
                locale, [c for c in get_full_deck() if c not in (*hand, *skat)], required=False
            )
        body += form(locale, route, controls, "pickup.save", primary=True)
        if not picked or session and len(skat) < 2:
            return body + "</section>"
    if session and (len(hand) != 10 or facts.phase != "declaration"):
        return body + paragraph(locale, "pickup.missing") + "</section>"
    attempt = active.live.attempt
    outcome = active.live.outcome
    if attempt is not None and attempt.pickup:
        body += f'<div data-pickup-attempt="{attempt.presentation_id}" aria-live="polite">'
    if isinstance(outcome, PickupComparison):
        body += render_comparison(locale, outcome, draft=True)
    elif attempt and attempt.pickup and not active.live.unavailable:
        body += (
            '<p data-pickup-working role="status">' + translated(locale, "pickup.running") + "</p>"
        )
    elif active.live.unavailable or bid is None or len(hand) != 10 or len(skat) != 2:
        body += paragraph(locale, "pickup.missing")
    if attempt is not None and attempt.pickup:
        body += "</div>"
    controls = fields + hidden("pickup_form", "choice")
    if bid is None:
        controls += input_field(locale, "pickup_bid", "task.field.bid_value", kind="number")
    controls += select_field(
        locale,
        "contract",
        "task.field.game_type",
        [("", "—"), *((c, contract_name(locale, c)) for c in CONTRACTS)],
        required=True,
    )
    candidates = (*hand, *skat) if len(hand) == 10 and len(skat) == 2 else get_full_deck()
    controls += _card_selects(locale, candidates, required=True)
    return body + form(locale, route, controls, "pickup.save_choice", primary=True) + "</section>"
