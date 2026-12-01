"""General original-ten continuation policy v1; no personal bidding history assumed."""

from dataclasses import dataclass
from itertools import combinations

from .bidding import BID_VALUES, BidAction, replay_bidding
from .game_declaration import SUIT_GAME_BASE_VALUES
from .matador_inference import infer_matadors_from_declarer_cards
from .pickup_comparison import _priority
from .public_hand_constraint import canonicalize_cards
from .rules import get_effective_suit


@dataclass(frozen=True, slots=True)
class Plan:
    game: str
    ceiling: int
    hand_game: bool


def plan(cards):
    """Count own trump length, high trumps and side winners. A behavioral estimate only."""

    def control(game):
        trumps = [c for c in cards if get_effective_suit(c, game) == "TRUMP"]
        return (
            len(trumps)
            + sum(1 for c in trumps if c in ("CJ", "SJ"))
            + sum(2 for c in cards if c.endswith("A"))
            + sum(1 for c in cards if c.endswith("10") and c[0] + "A" in cards)
            + (3 if game == "grand" and len(trumps) >= 3 else 0)
        )

    game = max(SUIT_GAME_BASE_VALUES, key=control)
    strength = control(game)
    # In Null a low card in each occupied suit protects higher cards.
    ranks = ("7", "8", "9", "10", "J", "Q", "K", "A")
    holes = sum(
        max(0, ranks.index(card[1:]) - 2 * index)
        for suit in "CSHD"
        for index, card in enumerate(
            sorted((c for c in cards if c[0] == suit), key=lambda c: ranks.index(c[1:]))
        )
    )
    if strength < 9 and holes <= 3:
        return Plan("null", 35 if holes == 0 else 23, holes == 0)
    hand_game = strength >= 13
    base = SUIT_GAME_BASE_VALUES[game]
    count = infer_matadors_from_declarer_cards(game, cards)
    ceiling = base * (count + 1 + hand_game) if strength >= 8 else 0
    return Plan(game, ceiling, hand_game)


def pickup_plan(hand, skat, bid):
    """Decide game and burial from these twelve alone, before simulating a card."""
    cards = canonicalize_cards((*hand, *skat))
    game = plan(cards).game
    if game == "null" and bid > 23:
        game = max(
            SUIT_GAME_BASE_VALUES,
            key=lambda g: sum(get_effective_suit(c, g) == "TRUMP" for c in cards),
        )
    buried = max(combinations(cards, 2), key=lambda pair: _priority(cards, pair, game))
    return game, buried


def deal_for_prefix(decision, unknown, rng, work):
    """Small positive-likelihood resample. No public bid excludes a deal."""
    seats = decision.seats
    others = tuple(p for p in seats if p != decision.actor)
    spoken = {
        p: max((e.value or 0 for e in decision.prefix if e.player_id == p), default=0)
        for p in others
    }
    draws, weights = [], []
    for _ in range(4 if any(spoken.values()) else 1):
        work.prepare_unit()
        cards = rng.sample(unknown, len(unknown))
        hands = {
            others[0]: canonicalize_cards(cards[:10]),
            others[1]: canonicalize_cards(cards[10:20]),
            decision.actor: decision.starting_hand,
        }
        plans = {p: plan(cards) for p, cards in hands.items()}
        weight = 1.0
        for player, value in spoken.items():
            weight /= 1 + max(0, value - plans[player].ceiling) / 12
        weights.append(weight)
        draws.append((hands, plans, canonicalize_cards(cards[20:])))
    return rng.choices(draws, weights=weights, k=1)[0]


def finish_auction(decision, root, plans, willingness, work):
    """Following the root, speak legal single increments while within own modeled willingness."""
    kind, _, value = root.partition(":")
    events = (*decision.prefix, BidAction(decision.actor, kind, int(value) if value else None))
    while True:
        work.prepare_unit()
        turn = replay_bidding(decision.seats, events)
        actor = turn.actor
        if actor is None:
            return turn
        ceiling = plans[actor].ceiling + willingness[actor]
        action, value = "pass", None
        if "take" in turn.actions and ceiling >= 18:
            action = "take"
        elif "hold" in turn.actions and turn.value <= ceiling:
            action, value = "hold", turn.value
        elif "bid" in turn.actions:
            following = next(v for v in BID_VALUES if v > (turn.value or 0))
            if following <= ceiling:
                action, value = "bid", following
        events += (BidAction(actor, action, value),)
