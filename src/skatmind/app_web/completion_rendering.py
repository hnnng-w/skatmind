"""Inline exposure, remainder gifts and postgame card-pair presentation."""

from skatmind.deck import get_full_deck
from skatmind.euroskat_observation import exposed_hand, unanswered_proposals

from .compact_card_rendering import (
    card_set_display_order,
    compact_card_selector,
    compact_recorded_card,
)
from .stateful_localization import text, translated
from .task_first_rendering import disclosure, hidden, paragraph


def table_names(locale, players):
    names = {p.player_id: p.player_label or text(locale, "task.player", number=p.fallback_number)
             for p in players}
    labels = names.copy()
    # HTML collapses whitespace. A saved name may even equal a seat-qualified
    # label from the first pass. The three distinct seats resolve either case.
    while True:
        normalized = [" ".join(labels[p.player_id].casefold().split()) for p in players]
        if len(set(normalized)) == len(labels):
            return labels
        for player, label in zip(players, normalized, strict=True):
            if normalized.count(label) > 1:
                seat = text(locale, "creation.seat." + player.seat)
                labels[player.player_id] = f"{names[player.player_id]} — {seat}"


def _cards(locale, cards):
    if not cards:
        return translated(locale, "task.known_empty")
    return '<span class="observed-cards">' + ' '.join(
        compact_recorded_card(locale, card, show_code=False)
        for card in card_set_display_order(cards)) + '</span>'


def _outcome(locale, boundary, names, count):
    declaration = boundary.declaration
    contract = [translated(locale, "task.value." + declaration.game_type)]
    contract.extend(translated(locale, "declaration." + flag)
                    for flag in ("hand_game", "schneider_announced", "schwarz_announced", "ouvert")
                    if getattr(declaration, flag))
    reason = "task.value." + boundary.end
    if boundary.end == "null_failure":
        reason = "recording.null_end.title"
    elif boundary.end == "euroskat_declarer_gift" and declaration.game_type == "null":
        reason = "task.value.declarer_concession"
    contract.append(translated(locale, "task.session.declarer", player=names[boundary.declarer]))
    body = '<div class="completion-outcome"><p>' + ' · '.join(contract) + '</p>'
    body += '<h3 id="observed-completion" tabindex="-1">' + translated(locale, reason) + '</h3>'
    result = boundary.result()
    if result:
        body += '<div class="completion-result">'
        if result.winner:
            body += paragraph(locale, "completion.winner", party=text(
                locale, "completion." + result.winner))
        if result.score is not None:
            body += paragraph(locale, "completion.score", score=f"{result.score:+d}")
        body += '</div>'
        if result.overbid:
            body += paragraph(locale, "completion.overbid")
        if result.missing:
            body += paragraph(locale, "completion.open", missing=", ".join(
                text(locale, "completion." + key) for key in result.missing))
    body += paragraph(locale, "task.session.play_progress", plays=count, tricks=count // 3)
    if result and result.recipient:
        body += paragraph(locale, "completion.allocation", cards=result.awarded_cards,
                          partial=count % 3, tricks=10 - count // 3,
                          party=text(locale, "completion." + result.recipient))
    if result and result.declarer_points is not None:
        body += paragraph(locale, "completion.points", points=result.declarer_points)
    return body + '</div>'


def completion_panel(locale, boundary, names, *, handle, selection, session, navigation="",
                     match_evidence=""):
    count = len(boundary.plays)
    declarer = boundary.declarer
    defenders = [p for p in names if p != declarer]
    route = "/sessions/command" if session else "/matches/api/v1/operation"
    common = (
        hidden("managed_handle", handle)
        + hidden("selection", selection)
        + hidden("play_count", count)
    )
    body = '<section class="completion-panel">'

    def button(action, label, player=None, *, proposal=None, editor="", cards=()):
        fields = common + hidden("observation_form", action)
        if player is not None:
            fields += hidden("player_id", player)
        if proposal is not None:
            fields += hidden("proposal", proposal)
        fields += "".join(hidden("cards", c) for c in cards)
        return (
            f'<form method="post" action="{route}">'
            + fields
            + editor
            + '<button class="secondary" type="submit">'
            + label
            + "</button></form>"
        )

    def selector(action, capacity, selected=()):
        unavailable = boundary.unavailable(action)
        return compact_card_selector(
            locale,
            mode="set",
            capacity=capacity,
            selected=selected,
            cards=[c for c in get_full_deck() if c not in unavailable],
        )

    unanswered = unanswered_proposals(boundary.events)
    history = ""
    for event in boundary.events:
        if boundary.end and event.action == "expose":
            history += paragraph(locale, "completion.exposure_history", name=names[event.player_id],
                                 count=event.play_count)
            history += _cards(locale, exposed_hand(boundary.events, boundary.plays, count))
        if event.action in ("accept", "decline"):
            proposer = boundary.events[event.proposal - 1].player_id
            history += paragraph(locale, "completion.accepted" if event.action == "accept"
                                 else "completion.refused", proposer=names[proposer],
                                 name=names[event.player_id], count=event.play_count)
    for _, event in unanswered:
        if event.play_count < count or boundary.end:
            history += paragraph(locale, "completion.unanswered", name=names[event.player_id],
                                 count=event.play_count)
    if boundary.end:
        body += _outcome(locale, boundary, names, count) + navigation + match_evidence
        if session:
            for action, pair in (
                ("original_skat", boundary.skat),
                ("final_discards", boundary.discards),
            ):
                label = translated(locale, "completion." + action)
                anchor = "session-skat" if action == "original_skat" else "session-discards"
                body += f'<div class="completion-pair" id="{anchor}" tabindex="-1"><h4>'
                body += label + "</h4>"
                if action == "final_discards" and boundary.declaration.hand_game:
                    body += paragraph(locale, "unplayed.no_discards") + "</div>"
                    continue
                body += "<p>" + (_cards(locale, pair) if pair else
                                 translated(locale, "unplayed.not_recorded")) + "</p>"
                if len(pair) < 2:
                    body += (
                        "<details><summary>"
                        + translated(locale, "completion.enter_" + action)
                        + "</summary>"
                        + button(
                            action,
                            translated(locale, "compact.save"),
                            editor=selector(action, 2, pair),
                        )
                        + "</details>"
                    )
                body += "</div>"
        if history:
            body += disclosure(locale, "completion.history", history)
    else:
        body += ('<h3 id="observed-completion" tabindex="-1">'
            + translated(locale, "completion.actions") + '</h3><div class="completion-rows">'
            + '<div><h4>'
            + translated(locale, "completion.exposure")
            + "</h4>"
        )
        remaining = exposed_hand(boundary.events, boundary.plays, count)
        capacity = 10 - sum(p == declarer for p, _ in boundary.plays)
        if remaining is not None:
            body += paragraph(locale, "completion.exposed") + _cards(locale, remaining)
        elif capacity:
            label = translated(locale, "completion.expose", name=names[declarer])
            if boundary.known_remaining is not None and len(boundary.known_remaining) == capacity:
                body += button("expose", label, declarer, cards=boundary.known_remaining)
            else:
                body += (
                    "<details><summary>"
                    + label
                    + "</summary>"
                    + button("expose", translated(locale, "compact.save"), declarer,
                             editor=selector("expose", capacity))
                    + "</details>"
                )
        body += "</div><div><h4>" + translated(locale, "completion.offer") + "</h4>"
        current = next(((i, e) for i, e in unanswered if e.play_count == count), None)
        if current:
            index, event = current
            other = next(p for p in defenders if p != event.player_id)
            body += paragraph(
                locale, "completion.pending", name=names[event.player_id], other=names[other]
            )
            body += '<div class="observation-buttons">'
            for action in ("accept", "decline"):
                body += button(
                    action,
                    translated(locale, "completion." + action, name=names[other]),
                    other,
                    proposal=index,
                )
        else:
            body += '<div class="observation-buttons">'
            for p in defenders:
                body += button(
                    "propose", translated(locale, "completion.propose", name=names[p]), p
                )
        null = boundary.declaration.game_type == "null"
        body += "</div>" + history + "</div><div><h4>" + translated(
            locale, "completion.null_concession" if null else "completion.gift") + "</h4>"
        body += paragraph(locale, "completion.concede_help" if null else "completion.give_help")
        body += (
            button(
                "give",
                translated(
                    locale,
                    "completion.concede" if null else "completion.give",
                    name=names[declarer],
                ),
                declarer,
            )
            + "</div></div>"
        )
    return body + "</section>"
