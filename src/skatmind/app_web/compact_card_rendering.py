"""Native Card presentation only; callers own availability and set/trace semantics."""

from __future__ import annotations

from html import escape

from skatmind.deck import get_full_deck

from .stateful_localization import card_name, text, translated

_SYMBOLS = {"C": "♣", "S": "♠", "H": "♥", "D": "♦"}
_DISPLAY_RANKS = ("J", "A", "10", "K", "Q", "9", "8", "7")


def _card_face(card):
    """Validated printed identity, shared by native choices and read-only labels."""
    if card not in get_full_deck():
        raise ValueError("Card face requires a canonical Card code.")
    return (f'<span class="card-face" data-card-suit="{card[0]}" aria-hidden="true">'
            f'<span class="card-suit">{_SYMBOLS[card[0]]}</span> '
            f'<span class="card-rank">{card[1:]}</span></span>')


def compact_recorded_card(locale, card, *, show_code=True):
    """Read-only Card label with the same symbols, exact code and full accessible name."""
    face = _card_face(card)
    suffix = f" ({card})" if show_code else ""
    return ('<span class="recorded-card" role="img" aria-label="'
            + escape(f"{card_name(locale, card)}{suffix}", quote=True) + '">'
            + face
            + (f'<span aria-hidden="true">{suffix}</span>' if suffix else '') + '</span>')


def card_display_groups(cards, game_type=None):
    """Printed suits, not effective suits; game_type is retained for caller compatibility."""
    groups = []
    for suit in "CSHD":
        group = tuple(suit + rank for rank in _DISPLAY_RANKS if suit + rank in cards)
        if group:
            groups.append((f"task.card.suit.{suit}", group))
    return tuple(groups)


def card_set_display_order(cards):
    """A display copy for explicitly set-like hands/evidence, never ordered Plays or ranks."""
    return tuple(card for _, group in card_display_groups(cards) for card in group)


def compact_card_groups(groups, *, mode, name, selected, card_label, recommended=(),
                        recommendation_label=""):
    """Render caller-ordered, localized suit groups without set sorting or form behavior."""
    if mode not in {"set", "play"}:
        raise ValueError("Card selector mode must be set or play.")
    rendered = []
    for heading, group in groups:
        if not group:
            continue
        choices = []
        for card in group:
            best = card in recommended
            label = escape(card_label(card) + (" — " + recommendation_label if best else ""),
                           quote=True)
            choices.append(
                '<label class="compact-card"><input type="'
                + ("checkbox" if mode == "set" else "radio")
                + f'" name="{escape(name, quote=True)}" value="{card}" aria-label="{label}"'
                + (' checked' if card in selected else '')
                + (' required' if mode == "play" else '')
                + '>' + _card_face(card)
                + ('<b class="live-card-marker" aria-hidden="true">★</b>' if best else '')
                + '</label>')
        rendered.append('<div class="compact-card-group"><h4>' + escape(heading, quote=True)
                        + '</h4><div class="compact-card-choices">'
                        + ''.join(choices) + '</div></div>')
    return '<div class="compact-card-groups">' + ''.join(rendered) + '</div>'


def compact_card_selector(locale, *, mode, cards=None, selected=(), game_type=None, capacity=1,
                          name="cards", legend_key=None, guidance_key=None, guidance_values=None,
                          balanced_grid=False, recommended=()):
    cards = tuple(get_full_deck() if cards is None else cards)
    selected = tuple(selected or ())
    groups = compact_card_groups(
        ((text(locale, key), group) for key, group in card_display_groups(cards, game_type)),
        mode=mode, name=name, selected=selected, card_label=lambda card: card_name(locale, card),
        recommended=recommended, recommendation_label=text(locale, "rollout.marker.recommended")
        if recommended else "")
    summary = ''
    if mode == "set":
        codes = escape(', '.join(card for card in card_set_display_order(cards)
                                 if card in selected))
        summary = (f'<p class="compact-selection" data-capacity="{capacity}" data-count-template="'
            + translated(locale, "compact.pending", count="{count}") + '">'
            '<span class="compact-count">' + translated(locale, "compact.snapshot") + '</span> '
            '<span class="compact-selected">' + codes + '</span></p>')
    return (
        '<fieldset class="compact-cards"' + (' data-balanced-grid' if balanced_grid else '')
        + f' data-card-mode="{mode}" data-card-locale="{locale}">'
        '<legend>' + translated(locale, legend_key or "compact.choose_" + mode) + '</legend>'
        '<p class="compact-guidance">' + translated(
            locale, guidance_key or "compact.capacity_" + mode,
            **(guidance_values if guidance_values is not None else
               {} if guidance_key else {"capacity": capacity})) + '</p>'
        + groups
        + summary + '<p class="compact-rejected"></p></fieldset>')
