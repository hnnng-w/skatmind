"""Compare an own declarer's joint declaration and discard at the actual pickup."""

from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import combinations
from random import Random
from time import monotonic

from .bounded_search_information import build_live_search_information_view
from .coherent_hidden_world import derive_simulation_child_seed
from .deck import get_full_deck
from .exact_search_state import build_exact_search_state, get_exact_search_terminal_facts
from .exact_terminal_utility import _settled_terminal_utility, has_supported_terminal_utility_inputs
from .game_declaration import SUIT_GAME_TYPES, GameDeclaration
from .game_state import GameState
from .hidden_card_inference import CompatibleAssignmentProblem, iter_compatible_hidden_worlds
from .information_set_search_state import (
    apply_information_set_search_card_v1,
    build_information_set_search_observation_v1,
    build_information_set_search_world_state_v1,
)
from .live_cent import LiveCentTerms
from .live_whole_game import _null_card
from .matador_inference import infer_matadors_from_declarer_cards
from .performance_rating import calculate_isko_list_performance_points
from .public_hand_constraint import DECLARED_OUVERT_SOURCE, PublicHandConstraint, canonicalize_cards
from .rules import get_card_points, get_effective_suit
from .whole_game_rollout import _Stopped, _Work
from .whole_game_rollout_contracts import WholeGameRolloutSettingsV1
from .whole_game_rollout_policy import select_whole_game_rollout_card_v1

CONTRACTS = (*SUIT_GAME_TYPES, "grand", "null", "null_ouvert")


@dataclass(frozen=True, slots=True)
class PickupChoice:
    contract: str
    discards: tuple[str, str]

    def __post_init__(self):
        if (
            self.contract not in CONTRACTS
            or len(self.discards) != 2
            or len(set(self.discards)) != 2
            or not set(self.discards) <= set(get_full_deck())
        ):
            raise ValueError("Expected a pickup contract and two distinct discards.")
        object.__setattr__(self, "discards", canonicalize_cards(self.discards))


@dataclass(frozen=True, slots=True, kw_only=True)
class PickupDecision:
    source_id: str
    source_revision: int
    source_fingerprint: str
    game_id: str
    actor: str
    seats: tuple[str, str, str]
    starting_hand: tuple[str, ...]
    skat: tuple[str, str]
    bid: int
    objective: str
    settings: WholeGameRolloutSettingsV1
    cent: LiveCentTerms | None = None
    terms_identity: tuple | None = None
    actual: PickupChoice | None = None
    phase = "after_pickup_before_declaration_and_discards"
    method = "joint_pickup_rollout_v1"

    def __post_init__(self):
        own = set(self.starting_hand) | set(self.skat)
        if (
            len(self.starting_hand) != 10
            or len(self.skat) != 2
            or len(own) != 12
            or not own <= set(get_full_deck())
            or len(self.seats) != 3
            or len(set(self.seats)) != 3
            or self.actor not in self.seats
            or type(self.bid) is not int
            or self.bid < 18
        ):
            raise ValueError("An own pickup decision needs the actual twelve cards, seats and bid.")
        if self.actual and not set(self.actual.discards) <= own:
            raise ValueError("Actual discards must belong to the pickup hand.")
        if self.objective not in ("signed_settlement", "personal_net", "interim_list_points"):
            raise ValueError("Unknown pickup objective.")
        if self.settings.objective != "complete_settlement":
            raise ValueError("A pickup comparison requires complete settlement.")
        if (self.objective == "personal_net") != (self.cent is not None):
            raise ValueError("Personal net needs the bound Cent terms.")
        object.__setattr__(self, "starting_hand", canonicalize_cards(self.starting_hand))
        object.__setattr__(self, "skat", canonicalize_cards(self.skat))

    @property
    def cards(self):
        return canonicalize_cards((*self.starting_hand, *self.skat))


@dataclass(frozen=True, slots=True)
class PickupRow:
    choice: PickupChoice
    successes: int
    total_value: Fraction


@dataclass(frozen=True, slots=True)
class PickupComparison:
    decision: PickupDecision
    status: str
    common_samples: int
    rows: tuple[PickupRow, ...]
    unsupported_contracts: tuple[str, ...]
    transitions: int
    legal_count = len(CONTRACTS) * 66

    @property
    def ranked(self):
        if self.status != "complete":
            return ()
        return tuple(sorted(self.rows, key=lambda row: row.total_value, reverse=True))


def _priority(cards, pair, game):
    """Own-card shortlist only: bury dangerous Null ranks or protect trump and bank points."""
    if game == "null":
        return sum("789TJQKA".index(card[1:].replace("10", "T")) for card in pair)
    trump = sum(get_effective_suit(card, game) == "TRUMP" for card in pair)
    voids = sum(all(card in pair for card in cards if card[0] == suit) for suit in "CSHD")
    return -trump, sum(get_card_points(card) for card in pair), voids


def pickup_shortlist(decision):
    shortlist = []
    unsupported = []
    cards = decision.cards
    for contract in CONTRACTS:
        game = "null" if contract == "null_ouvert" else contract
        declaration = GameDeclaration(
            game, ouvert=contract == "null_ouvert", bid_value=decision.bid
        )
        matadors = None if game == "null" else infer_matadors_from_declarer_cards(game, list(cards))
        settlement = replace(declaration, matadors=matadors)
        if not has_supported_terminal_utility_inputs(settlement):
            unsupported.append(contract)
            continue
        pairs = sorted(
            combinations(cards, 2), key=lambda p: _priority(cards, p, game), reverse=True
        )
        choices = [PickupChoice(contract, pair) for pair in pairs[:2]]
        if (
            decision.actual
            and decision.actual.contract == contract
            and decision.actual not in choices
        ):
            choices.append(decision.actual)
        shortlist.append((choices, declaration, settlement))
    return shortlist, tuple(unsupported)


def _plans(decision, work):
    plans = {}
    cards = decision.cards
    forehand = ("me", "right", "left")[decision.seats.index(decision.actor)]
    shortlist, unsupported = pickup_shortlist(decision)
    for choices, declaration, settlement in shortlist:
        game = declaration.game_type
        for choice in choices:
            work.prepare_unit()
            hand = tuple(card for card in cards if card not in choice.discards)
            public = (
                (PublicHandConstraint("me", hand, source=DECLARED_OUVERT_SOURCE),)
                if declaration.ouvert
                else ()
            )
            state = GameState(
                game,
                "declarer",
                list(hand),
                [],
                skat=list(choice.discards),
                declarer_player="me",
                next_player=forehand,
                trick_leader=forehand,
            )
            view = build_live_search_information_view(
                state=state,
                declaration=declaration,
                left_hand_size=10,
                right_hand_size=10,
                skat_visibility="known_to_declarer",
                public_hand_constraints=public,
            )
            plans[choice] = (view, settlement)
    return plans, tuple(unsupported)


def _value(decision, score):
    if decision.cent is not None:
        net = decision.cent.personal_transfer("me", score)[1]
        if net is None:
            raise _Stopped("unavailable", "net_unavailable")
        return net
    if decision.objective == "interim_list_points":
        return calculate_isko_list_performance_points(
            player_game_points=score,
            own_games_won=int(score > 0),
            own_games_lost=int(score < 0),
            other_players_lost_games=0,
        )["total_performance_points"]
    return score


def _play(view, settlement, draw, work):
    facts = play_declaration_to_terminal(view, draw.left_hand, draw.right_hand,
                                         view.known_skat_cards, work)
    return _settled_terminal_utility(
        facts, settlement, "declarer", settlement.game_type == "null"
    ).local_side_game_score


def play_declaration_to_terminal(view, left_hand, right_hand, buried, work):
    """Run the observation-only policy; the true buried cards enter exact scoring only."""
    exact = build_exact_search_state(
        declaration=view.declaration,
        declarer_player="me",
        remaining_hands={
            "me": view.local_remaining_hand,
            "left": left_hand,
            "right": right_hand,
        },
        current_trick=(),
        next_player=view.next_player,
        declarer_trick_points=0,
        defender_trick_points=0,
        declarer_completed_tricks=0,
        defender_completed_tricks=0,
        out_of_play_cards=buried,
    )
    state = build_information_set_search_world_state_v1(information_view=view, exact_state=exact)
    policy = _null_card if view.game_type == "null" else select_whole_game_rollout_card_v1
    while not state.exact_state.is_terminal:
        work.transition()
        card = policy(build_information_set_search_observation_v1(state))
        state = apply_information_set_search_card_v1(state, card)
    return get_exact_search_terminal_facts(state.exact_state)


def compare_pickup(decision: PickupDecision, *, cancelled=None, clock=monotonic):
    work = _Work(decision.settings, clock, cancelled)
    rows = {}
    completed = 0
    unsupported = ()
    status = "complete"
    try:
        work.prepare_unit()
        plans, unsupported = _plans(decision, work)
        rows = {c: PickupRow(c, 0, Fraction()) for c in plans}
        unknown = tuple(c for c in get_full_deck() if c not in decision.cards)
        problem = CompatibleAssignmentProblem(
            unknown, 10, 10, 0, tuple((c, ("left", "right")) for c in unknown)
        )
        rng = Random(derive_simulation_child_seed(decision.settings.random_seed, decision.method))
        for draw in iter_compatible_hidden_worlds(
            problem, decision.settings.requested_worlds, rng, work_hook=work.prepare_unit
        ):
            batch = {}
            for choice, (view, settlement) in plans.items():
                score = _play(view, settlement, draw, work)
                prior = rows[choice]
                batch[choice] = PickupRow(
                    choice,
                    prior.successes + int(score > 0),
                    prior.total_value + _value(decision, score),
                )
            work.check()
            rows = batch
            completed += 1
    except _Stopped as stop:
        status = stop.reason
    return PickupComparison(
        decision, status, completed, tuple(rows.values()), unsupported, work.card_transitions
    )
