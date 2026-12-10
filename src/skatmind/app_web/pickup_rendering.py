from html import escape

from skatmind.deck import get_full_deck
from skatmind.pickup_comparison import CONTRACTS, PickupComparison

from .compact_card_rendering import (
    card_set_display_order,
    compact_card_selector,
    compact_recorded_card,
)
from .live_pickup_draft import PICKUP_OWNER
from .ordinary_result_numbers import ordinary_scalar
from .pickup_recording import pickup_binding, pickup_entry
from .stateful_localization import card_name, player_name, text, translated
from .task_first_rendering import disclosure, form, hidden, input_field, paragraph, select_field


def contract_name(locale, contract):
    return (
        text(locale, "task.value.null") + " Ouvert"
        if contract == "null_ouvert"
        else text(locale, "task.value." + contract)
    )


def pickup_caption(locale, decision, document, *, session, source_name, root=None):
    if session:
        players = document.state.players
        location = source_name
        if decision.cent is not None:
            from .cent_sources import retained_member_label
            location = retained_member_label(root, document, decision.terms_identity, locale)
    else:
        workspace = document.workspace
        players = workspace.match_definition.participants
        position = next(s.match_position for s in workspace.slots if s.observed_game
                        and s.observed_game.game_id == decision.game_id)
        location = source_name + " · " + text(locale, "accounting.game_number", number=position)
    return " · ".join((location, player_name(locale, players, decision.actor),
                       text(locale, "pickup.compare")))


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


def render_comparison(locale, result, *, draft=False, compact=False):
    actual = result.decision.actual
    recorded = (('<p class="pickup-observed"><b>' + translated(locale, "pickup.actual")
                 + ':</b> ' + escape(contract_name(locale, actual.contract)) + ' '
                 + card_faces(locale, actual.discards) + '</p>') if actual else "")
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
            + reason + recorded + unsupported + paragraph(locale, "pickup.net_help"
                if result.status == "net_unavailable" else "pickup.incomplete_help")
        )
    count = result.common_samples
    ranked = result.ranked
    best = ranked[0].total_value
    tied = sum(row.total_value == best for row in ranked)

    def adopt(choice):
        return (f'<button type="button" hidden data-draft-pickup="{choice.contract} '
                + " ".join(choice.discards) + '">' + translated(locale, "pickup.use")
                + "</button>") if draft else ""

    def row_html(row, *, primary=False):
        label = "rollout.marker.tied" if tied > 1 else "rollout.marker.recommended"
        marker = label if row.total_value == best else "analysis.live.alternative"
        choice = row.choice
        marker = translated(locale, marker)
        if choice == actual:
            marker += " · " + translated(locale, "pickup.actual")
        amount = ordinary_scalar(float(row.total_value / count), ".6g", locale=locale)
        value = translated(locale, "pickup." + result.decision.objective, value=amount)
        frequency = ordinary_scalar(100 * row.successes / count, "g", locale=locale)
        body = (
            '<div class="pickup-row ' + ("pickup-primary" if primary else "pickup-compact")
            + '"><div><small>' + marker
            + "</small><strong>"
            + escape(contract_name(locale, choice.contract))
            + "</strong> "
            + ('<small>' + translated(locale, "match_evidence.discarded_cards")
               + '</small>' if primary else "")
            + card_faces(locale, choice.discards)
            + "</div><div><b>"
            + value
            + "</b><br>"
            + translated(locale, "pickup.success", percent=frequency, count=count)
            + "</div>"
        )
        return body + adopt(choice) + "</div>"

    body = row_html(ranked[0], primary=True)
    body += paragraph(locale, "pickup.coverage", count=len(ranked), total=result.legal_count)
    if tied > 1:
        body += paragraph(locale, "pickup.ties", count=tied)
        body += '<ul class="pickup-ties">'
        for row in ranked[1:tied]:
            choice = row.choice
            frequency = ordinary_scalar(100 * row.successes / count, "g", locale=locale)
            body += ('<li><span><b>' + escape(contract_name(locale, choice.contract)) + '</b> '
                     + card_faces(locale, choice.discards) + '</span><span>'
                     + translated(locale, "pickup.win_rate", percent=frequency) + '</span>'
                     + ('<small>' + translated(locale, "pickup.actual") + '</small>'
                        if choice == actual else '') + adopt(choice) + '</li>')
        body += '</ul>'
    # Show the strongest alternative from two different contracts when possible.
    alternatives = ranked[tied:]
    leading = {}
    for row in alternatives:
        leading.setdefault(row.choice.contract, row)
    visible = list(leading.values())[:2]
    observed = next((row for row in alternatives if row.choice == actual), None)
    if observed and observed not in visible:
        visible.append(observed)
    if visible:
        body += '<h3>' + translated(locale, "result.alternatives") + '</h3>'
        body += "".join(row_html(row) for row in visible)
    if actual and actual.contract in result.unsupported_contracts:
        body += recorded
    remaining = "".join(row_html(row) for row in alternatives if row not in visible)
    return body + unsupported + (disclosure(locale, "pickup.alternatives", remaining)
                                 if remaining and not compact else "")


def render_preparation(active, locale, *, session, title, facts=None, live_tools=None, score=None):
    entry = pickup_entry(active, session, facts)
    if entry is None:
        return ""
    actor, seats, players = entry.actor, entry.seats, entry.players
    hand, skat, picked, bid = entry.hand, entry.skat, entry.picked, entry.bid
    route = "/sessions/command" if session else "/matches/api/v1/operation"
    seat = ("forehand", "middlehand", "rearhand")[seats.index(actor)]
    source = pickup_binding(active, session)
    fields = hidden("managed_handle", active.handle) + hidden("selection", source)
    if picked and live_tools is not None:
        return _live_preparation(active, locale, entry, route, fields, source, title, seat,
                                 live_tools, score, session)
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
    if session and (len(hand) != 10 or not entry.can_declare):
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


def _draft_button(locale, action, label):
    return (f'<button type="submit" form="{PICKUP_OWNER}" class="secondary" formnovalidate '
            f'name="pickup_action" value="{action}">{translated(locale, label)}</button>')


def _live_result(locale, result, identity):
    if result.status != "complete":
        return render_comparison(locale, result), ""
    ranked = result.ranked
    leader = ranked[0]
    metric = {"interim_list_points": "pickup.list_metric", "personal_net": "bidding.net",
              "signed_settlement": "hand.settlement"}[result.decision.objective]

    def amount(row):
        mean = float(row.total_value / result.common_samples)
        if result.decision.objective == "personal_net":
            return ordinary_scalar(mean, ".6g", locale=locale)
        return ordinary_scalar(mean, "+.2f" if mean > 0 else ".2f", locale=locale)

    def percent(row):
        return ordinary_scalar(100 * row.successes / result.common_samples, ".3g", locale=locale)

    choice = leader.choice
    summary = ('<div class="bid-recommendation"><div><span>'
               + translated(locale, "bidding.recommend") + '</span><strong>'
               + escape(contract_name(locale, choice.contract)) + '</strong>'
               + translated(locale, "match_evidence.discarded_cards") + ': '
               + card_faces(locale, choice.discards) + '</div><div><span>'
               + translated(locale, metric) + '</span><strong>' + amount(leader) + '</strong></div>'
               + paragraph(locale, "pickup.success", percent=percent(leader),
                           count=result.common_samples)
               + _draft_button(locale, "adopt." + identity, "pickup.use") + '</div>'
               + paragraph(locale, "pickup.coverage", count=len(ranked), total=result.legal_count))
    if result.unsupported_contracts:
        summary += paragraph(locale, "pickup.unsupported", contracts=", ".join(
            contract_name(locale, c) for c in result.unsupported_contracts))
    tied = sum(row.total_value == leader.total_value for row in ranked)
    if tied > 1:
        summary += paragraph(locale, "pickup.ties", count=tied)

    def table(rows):
        return ('<table class="bid-comparison"><thead><tr>' + ''.join(
            f'<th scope="col">{translated(locale, key)}</th>'
            for key in ("bidding.option", metric, "bidding.won")) + '</tr></thead><tbody>'
            + ''.join('<tr><th scope="row">' + escape(contract_name(locale, r.choice.contract))
                      + '<br>' + card_faces(locale, r.choice.discards) + '</th><td>'
                      + amount(r) + '</td><td>' + percent(r) + '</td></tr>' for r in rows)
            + '</tbody></table>')

    leaders = {}
    for row in ranked[tied:]:
        leaders.setdefault(row.choice.contract, row)
    visible = (*ranked[:tied], *list(leaders.values())[:2])
    comparison = table(visible)
    if others := [row for row in ranked if row not in visible]:
        comparison += disclosure(locale, "pickup.alternatives", table(others))
    return summary, comparison + disclosure(locale, "bidding.calculation", paragraph(
        locale, "pickup.calculation", seed=result.decision.settings.random_seed))


def _live_preparation(active, locale, entry, route, fields, source, title, seat, tools, score,
                      session):
    stage = entry.stage
    owner = PICKUP_OWNER if stage else None
    draft = active.pickup_draft
    if draft and draft.source != source:
        draft = None
    selected = draft.cards if draft else ()
    game = draft.contract if draft else ""
    player = player_name(locale, entry.players, entry.actor) + " — " + text(
        locale, "creation.seat." + seat)
    heading = {"discards": "pickup.choose", "skat_cards": "pickup.enter"}.get(stage, "pickup.title")
    header = ('<h2 id="prepare-game" tabindex="-1">' + translated(locale, heading) + '</h2>'
              + '<p class="bid-prefix">' + escape(title) + '<br>'
              + translated(locale, "task.session.declarer", player=player))
    if entry.bid is not None:
        header += " · " + translated(locale, "hand.minimum" if entry.unbid_take else
                                     "bidding.final", value=entry.bid)
    header += '</p><div data-auction-controls>'
    if score and (standing := score(entry.actor)) is not None:
        from .auction_rendering import render_bidding_score
        header += render_bidding_score(locale, *standing,
                                       position=active.selected_position, player=player)
    header += '<div class="bid-tools">'
    header += tools(owner) + '</div></div>'
    summary = comparison = identity = ""
    attempt = active.live.attempt
    if stage == "discards" and attempt and attempt.pickup:
        identity = attempt.presentation_id
        if isinstance(active.live.outcome, PickupComparison):
            summary, comparison = _live_result(locale, active.live.outcome, identity)
        elif not active.live.unavailable:
            summary = ('<p data-auction-working data-pickup-working role="status">'
                       + translated(locale, "pickup.running") + '</p>'
                       + '<noscript>' + _draft_button(locale, "progress." + identity,
                                                      "whole_review.refresh") + '</noscript>')
    if not summary and active.live.unavailable:
        summary = paragraph(locale, "analysis.live.unavailable")
    editor = '<div class="hand-recorder"><h3>' + translated(locale, "pickup.recorded") + '</h3>'
    if entry.hand:
        editor += ('<p><b>' + translated(locale, "pickup.hand") + ':</b> '
                   + card_faces(locale, entry.hand) + '</p>')
    if len(entry.hand) != 10:
        editor += paragraph(locale, "pickup.need_hand")
    elif session and not entry.can_declare and len(entry.skat) == 2:
        editor += paragraph(locale, "pickup.finish_deal")
    editor += '<p><b>' + translated(locale, "pickup.saved_skat") + ':</b> '
    editor += (card_faces(locale, entry.skat) or translated(locale, "task.unknown")) + '</p>'
    if entry.bid is None:
        editor += paragraph(locale, "pickup.need_bid")
    if stage:
        controls = fields + hidden("pickup_form", stage) + hidden("pickup_progress", "show")
        if stage == "discards":
            controls += '<fieldset class="hand-contracts"><legend>' + translated(
                locale, "task.field.game_type") + '</legend><div>'
            for contract in CONTRACTS:
                checked = " checked" if contract == game else ""
                label = escape(contract_name(locale, contract))
                controls += (f'<label><input type="radio" name="contract" value="{contract}"'
                             f'{checked} required>{label}</label>')
            controls += '</div></fieldset>'
            if entry.bid is None:
                controls += input_field(locale, "pickup_bid", "task.field.bid_value",
                                        draft.bid if draft else "", kind="number")
        selector = compact_card_selector(locale, mode="set", cards=entry.candidates,
            selected=selected, capacity=2 if stage == "discards" else 2 - len(entry.skat),
            legend_key="pickup.draft_" + stage,
            guidance_key=("pickup.select_discards" if stage == "discards" else
                          "pickup.select_skat" if session else "pickup.select_pair"))
        controls += selector.replace(" checked>", " checked data-preview-discard>")
        if stage == "discards":
            valid = len(selected) == 2
            controls += ('<div data-hand-preview' + ('' if valid else ' hidden') + '><b>'
                         + translated(locale, "pickup.preview_hand") + ':</b> ')
            for c in card_set_display_order(entry.candidates):
                controls += (f'<span data-kept="{c}"' + (' hidden' if c in selected else '') + '>'
                             + compact_recorded_card(locale, c, show_code=False) + '</span>')
            controls += ('</div><noscript>' + _draft_button(locale, "preview", "pickup.preview")
                         + '</noscript>')
        markup = form(locale, route, controls, "pickup.save_choice" if stage == "discards"
                      else "pickup.save_skat", primary=True, submitter=("pickup_action", "save"))
        editor += markup.replace("<form ", f'<form id="{owner}" ', 1)
    editor += '</div>'
    if entry.bid is None:
        editor += disclosure(locale, "pickup.add_bid", form(locale, route, fields
            + hidden("pickup_form", "pickup") + hidden("pickup_progress", "show")
            + input_field(locale, "pickup_bid", "task.field.bid_value",
                          required=True, kind="number"), "pickup.add_bid"))
    if not session and stage != "discards":
        legacy = fields + hidden("pickup_form", "choice") + select_field(locale, "contract",
            "task.field.game_type", [(c, contract_name(locale, c)) for c in CONTRACTS],
            required=True)
        editor += disclosure(locale, "pickup.partial", form(locale, route,
            legacy + _card_selects(locale, get_full_deck(), required=True), "pickup.save_choice"))
    marker = f' data-pickup-owner="{owner}"' if owner else ''
    return ('<section class="pickup panel live-bidding live-winner live-pickup"'
            f' data-pickup-panel{marker}'
            f' data-source="{source}" data-unavailable="{translated(locale, "pickup.retry")}">'
            + header + f'<div data-auction-output="{identity}" aria-live="polite">' + summary
            + '</div>' + editor + f'<div data-auction-comparison="{identity}">' + comparison
            + '</div></section>')
