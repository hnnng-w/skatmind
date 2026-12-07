"""Inline exposure, remainder gifts and postgame card-pair presentation."""

from skatmind.deck import get_full_deck
from skatmind.euroskat_observation import exposed_hand, unanswered_proposals

from .compact_card_rendering import compact_card_selector
from .stateful_localization import text, translated
from .task_first_rendering import card_set_summary, hidden, paragraph


def completion_panel(locale, boundary, names, *, handle, selection, session):
    count = len(boundary.plays)
    declarer = boundary.declarer
    defenders = [p for p in names if p != declarer]
    route = "/sessions/command" if session else "/matches/api/v1/operation"
    common = (
        hidden("managed_handle", handle)
        + hidden("selection", selection)
        + hidden("play_count", count)
    )
    title = "saved" if boundary.end else "actions"
    body = '<section class="completion-panel"><h3 id="observed-completion" tabindex="-1">'
    body += translated(locale, "completion." + title) + "</h3>"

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
    if boundary.end:
        body += paragraph(locale, "task.session.play_progress", plays=count, tricks=count // 3)
        result = boundary.result()
        if result:
            if result.recipient:
                body += paragraph(
                    locale,
                    "completion.allocation",
                    cards=result.awarded_cards,
                    partial=count % 3,
                    tricks=10 - count // 3,
                    party=text(locale, "completion." + result.recipient),
                )
            if result.winner:
                body += paragraph(
                    locale, "completion.winner", party=text(locale, "completion." + result.winner)
                )
            if result.declarer_points is not None:
                body += paragraph(locale, "completion.points", points=result.declarer_points)
            if result.overbid:
                body += paragraph(locale, "completion.overbid")
            if result.missing:
                body += paragraph(
                    locale,
                    "completion.open",
                    missing=", ".join(text(locale, "completion." + key) for key in result.missing),
                )
            if result.score is not None:
                body += paragraph(locale, "completion.score", score=result.score)
        if session:
            for action, pair in (
                ("original_skat", boundary.skat),
                ("final_discards", boundary.discards),
            ):
                label = translated(locale, "completion." + action)
                body += "<h4>" + label + "</h4>"
                if action == "final_discards" and boundary.declaration.hand_game:
                    body += paragraph(locale, "unplayed.no_discards")
                    continue
                body += "<p>" + card_set_summary(locale, pair if len(pair) == 2 else None) + "</p>"
                if len(pair) < 2:
                    body += (
                        "<details><summary>"
                        + label
                        + "</summary>"
                        + button(
                            action,
                            translated(locale, "compact.save"),
                            editor=selector(action, 2, pair),
                        )
                        + "</details>"
                    )
    else:
        body += (
            '<div class="completion-groups"><div><h4>'
            + translated(locale, "completion.exposure")
            + "</h4>"
        )
        remaining = exposed_hand(boundary.events, boundary.plays, count)
        capacity = 10 - sum(p == declarer for p, _ in boundary.plays)
        if remaining is not None:
            body += paragraph(locale, "completion.exposed") + card_set_summary(locale, remaining)
        elif capacity:
            label = translated(locale, "completion.expose", name=names[declarer])
            if boundary.known_remaining is not None and len(boundary.known_remaining) == capacity:
                body += button("expose", label, declarer, cards=boundary.known_remaining)
            else:
                body += (
                    "<details><summary>"
                    + label
                    + "</summary>"
                    + button("expose", label, declarer, editor=selector("expose", capacity))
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
            for action in ("accept", "decline"):
                body += button(
                    action,
                    translated(locale, "completion." + action, name=names[other]),
                    other,
                    proposal=index,
                )
        else:
            for p in defenders:
                body += button(
                    "propose", translated(locale, "completion.propose", name=names[p]), p
                )
        null = boundary.declaration.game_type == "null"
        body += "</div><div><h4>" + translated(locale, "completion.gift") + "</h4>"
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
    for event in boundary.events:
        if boundary.end and event.action == "expose":
            body += paragraph(locale, "completion.exposure_history", name=names[event.player_id],
                              count=event.play_count)
            body += card_set_summary(locale, exposed_hand(boundary.events, boundary.plays, count))
        if event.action in ("accept", "decline"):
            proposer = boundary.events[event.proposal - 1].player_id
            body += paragraph(locale, "completion.accepted" if event.action == "accept"
                              else "completion.refused", proposer=names[proposer],
                              name=names[event.player_id], count=event.play_count)
    for _, event in unanswered:
        if event.play_count < count or boundary.end:
            body += paragraph(
                locale, "completion.unanswered", name=names[event.player_id], count=event.play_count
            )
    return body + "</section>"
