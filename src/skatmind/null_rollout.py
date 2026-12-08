"""Trick-only continuation and fixed-value settlement at a decisive Null trick."""

from .final_settlement import calculate_basic_settlement_score
from .game_value import get_null_game_value
from .rules import get_card_strength, get_effective_suit

NULL_POLICY = "null_avoid_or_force_trick"


def select_null_card(observation):
    """Duck as declarer; lead low or keep the declarer winning as defender."""
    legal = observation.legal_cards  # Canonical order breaks equal preferences.
    trick = observation.current_trick

    def rank(card):
        return get_card_strength(card, "null", get_effective_suit(card, "null"))

    if not trick:
        return min(legal, key=rank)
    suit = get_effective_suit(trick[0].card, "null")

    def strength(card):
        return get_card_strength(card, "null", suit)

    winning = max(trick, key=lambda play: strength(play.card))
    below = [card for card in legal if strength(card) < strength(winning.card)]
    if below and (observation.actor_side == "declarer"
                  or winning.player == observation.declarer_player):
        return max(below, key=rank)
    return min(legal, key=rank)


def null_terminal(state, card, objective, side):
    """Score only the first declarer trick or ten actual defender tricks."""
    won = state.defender_completed_tricks == 10
    if state.current_trick or (not won and state.declarer_completed_tricks != 1):
        raise ValueError("Null outcome requires a decisive completed trick.")
    score = None
    if objective == "complete_settlement":
        value = get_null_game_value(state.declaration)
        bid = state.declaration.bid_value
        if bid is None or bid > value:
            raise ValueError("Null settlement requires a known, supported bid.")
        score = calculate_basic_settlement_score(value, won)
        if side == "defenders":
            score = -score
    return int(won == (side == "declarer")), score, None
