# ruff: noqa: E501 - Keep complete server-rendered elements legible.
"""Shared declaration controls and accepted-only summaries, without rule decisions."""

from __future__ import annotations

from html import escape

from skatmind.game_declaration import VALID_DECLARATION_GAME_TYPES

from .stateful_localization import text, translated
from .task_first_rendering import disclosure, hidden, input_field, paragraph, select_field

_ANNOUNCEMENT_PRESENTATION_ORDER = (
    "hand_game", "schneider_announced", "schwarz_announced", "ouvert",
)


def compact_declaration_fields(locale, values=None, *, count_id, session=False, derived_bid=False,
                               short_selector=None, live_hand=False):
    values = values or {}
    core = select_field(locale, "game_type", "declaration.game_type",
        (("", text(locale, "declaration.choose")), *(
            (value, text(locale, "task.value." + value)) for value in VALID_DECLARATION_GAME_TYPES)),
        values.get("game_type", ""), required=True)
    if live_hand:
        core = ('<fieldset class="hand-contracts"><legend>' + translated(locale, "declaration.game_type")
                + '</legend><div>' + ''.join(
                    f'<label><input type="radio" name="game_type" value="{game}" required'
                    + (' checked' if values.get("game_type") == game else '') + '>'
                    + translated(locale, "task.value." + game) + '</label>'
                    for game in VALID_DECLARATION_GAME_TYPES) + '</div></fieldset>')
    if derived_bid:
        bid = values.get("bid_value")
        core += hidden("bid_value", "" if bid is None else bid)
        if bid is not None and not live_hand:
            core += paragraph(locale, "bidding.final", value=bid)
    else:
        bid = input_field(locale, "bid_value", "declaration.bid_value", values.get("bid_value"))
        core += (bid if short_selector is None else
                 disclosure(locale, "bidding.short", short_selector + bid))
    flags = ''.join(
        '<label><input type="checkbox" name="' + name + '" value="true"'
        + (' checked' if values.get(name) is True else '') + '><span>'
        + translated(locale, "declaration." + name) + '</span></label>'
        for name in _ANNOUNCEMENT_PRESENTATION_ORDER if not live_hand or name != "hand_game")
    count_id = escape(count_id, quote=True)
    help_id = count_id + "-help"
    session_id = count_id + "-evidence"
    described_by = help_id + (" " + session_id if session else "")
    value = values.get("matadors")
    details = ('<label>' + translated(locale, "declaration.matadors")
        + f' <input name="matadors" type="text" class="declaration-matadors" id="{count_id}"'
        + f' aria-describedby="{described_by}" value="{escape(str(value) if value is not None else "", quote=True)}"></label>')
    details += (f'<p id="{help_id}">' + translated(locale, "declaration.count_help")
        + ' ' + translated(locale, "declaration.count_examples") + '</p>')
    if session:
        details += f'<p id="{session_id}">' + translated(locale, "declaration.session_count") + '</p>'
    explanation = ('<p class="declaration-dependencies">' + translated(locale, "declaration.dependencies") + '</p>'
                   + '<p class="declaration-null">' + translated(locale, "declaration.null") + '</p>'
                   + paragraph(locale, "declaration.announced"))
    if live_hand:
        core += hidden("hand_game", "true")
        explanation = disclosure(locale, "hand.announcement_help", explanation)
    return ('<div class="compact-declaration"><div class="declaration-core">' + core + '</div>'
        + '<fieldset class="declaration-options"><legend>' + translated(locale, "declaration.options")
        + '</legend><div class="declaration-checks">' + flags + '</div>'
        + explanation + '</fieldset>'
        + '<details class="declaration-count"' + (' open' if value is not None and (not live_hand or value != "") else '')
        + '><summary>' + translated(locale, "declaration.count_summary") + '</summary>'
        + details + '</details></div>')


def accepted_declaration_summary(locale, values, declarer, *, actions=None):
    if values is None:
        return ""
    actions = actions or {}
    rows = [("task.field.declarer_player_id", escape(declarer) + actions.get("set_declarer", "")),
            ("declaration.game_type", translated(locale, "task.value." + values["game_type"])
             + actions.get("set_declaration", ""))]
    for name in ("bid_value", "matadors"):
        value = values[name]
        rendered = (translated(locale, "declaration.not_applicable")
                    if name == "matadors" and values["game_type"] == "null" else
                    translated(locale, "declaration.not_entered") if value is None else escape(str(value)))
        rows.append(("declaration." + name, rendered))
    flags = [("declaration." + name, translated(locale,
        "common.answer.yes" if values[name] else "common.answer.no"))
        for name in _ANNOUNCEMENT_PRESENTATION_ORDER]
    return ('<section class="accepted-declaration"><h3>' + translated(locale, "declaration.accepted")
        + '</h3>' + ''.join('<dl>' + ''.join('<div><dt>' + translated(locale, key) + '</dt><dd>'
            + value + '</dd></div>' for key, value in group) + '</dl>' for group in (rows, flags))
        + '</section>')
