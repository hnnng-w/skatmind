"""Shared-world auction and Hand comparisons under the recording's personal objective."""

from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from random import Random
from time import monotonic

from .auction_decision import LIST_POINTS, AuctionDecision
from .auction_policy import Plan, deal_for_prefix, finish_auction, pickup_plan, plan
from .bounded_search_information import build_live_search_information_view
from .coherent_hidden_world import derive_simulation_child_seed
from .deck import get_full_deck
from .empirical_tournament_sources import score_game
from .exact_terminal_utility import _settled_terminal_utility
from .game_declaration import GameDeclaration
from .game_state import GameState
from .matador_inference import infer_matadors_from_declarer_cards
from .mode_accounting import cent_transfers
from .pickup_comparison import play_declaration_to_terminal
from .public_hand_constraint import DECLARED_OUVERT_SOURCE, PublicHandConstraint
from .tournament_money_valuation import ListGame
from .whole_game_rollout import _Stopped, _Work


@dataclass(frozen=True, slots=True)
class AuctionRow:
    action: str
    expected: Fraction
    wins: int
    defended: int
    passed_out: int


@dataclass(frozen=True, slots=True)
class ListPointsRow(AuctionRow):
    expected_downside: Fraction
    preference: Fraction

    @classmethod
    def from_means(cls, action, mean, wins, defended, passed, downside, weight):
        preference = mean if weight is None else mean - weight * downside
        return cls(action, mean, wins, defended, passed, downside, preference)


@dataclass(frozen=True, slots=True)
class AuctionComparison:
    decision: AuctionDecision
    status: str
    common_samples: int
    rows: tuple[AuctionRow, ...]
    plan: Plan
    transitions: int
    money_basis: str | None
    score_context: tuple[int, int, int] | None
    conditional_rows: tuple[AuctionRow, ...] = ()
    net_gaps: tuple[str, ...] = ()

    @property
    def ranked(self):
        return tuple(sorted(self.rows, key=self.rank_value, reverse=True))

    @staticmethod
    def rank_value(row):
        return row.preference if isinstance(row, ListPointsRow) else row.expected

    @property
    def best(self):
        ranked = self.ranked
        return tuple(r.action for r in ranked if self.rank_value(r) == self.rank_value(ranked[0]))


def _play(seat, game, hand, buried, hand_game, ouvert, left, right, work):
    forehand = ("me", "right", "left")[seat]
    declaration = GameDeclaration(game, hand_game=hand_game, ouvert=ouvert)
    state = GameState(
        game,
        "declarer",
        list(hand),
        [],
        skat=[] if hand_game else list(buried),
        declarer_player="me",
        next_player=forehand,
        trick_leader=forehand,
    )
    public = (PublicHandConstraint("me", hand, source=DECLARED_OUVERT_SOURCE),) if ouvert else ()
    view = build_live_search_information_view(
        state=state,
        declaration=declaration,
        left_hand_size=10,
        right_hand_size=10,
        skat_visibility=("unknown" if hand_game else "known_to_declarer"),
        public_hand_constraints=public,
    )
    return play_declaration_to_terminal(view, left, right, buried, work)


def _common_deal(decision, actions, unknown, rng, work):
    hands, plans, skat = deal_for_prefix(decision, unknown, rng, work)
    willingness = {p: rng.choice((-6, 0, 6)) if p != decision.actor else 0 for p in decision.seats}

    @lru_cache(maxsize=6)
    def pickup(player, null_overbid):
        return pickup_plan(hands[player], skat, 24 if null_overbid else 18)

    @lru_cache(maxsize=96)
    def terminal(player, game, buried, hand_game, ouvert):
        seat = decision.seats.index(player)
        cards = (
            hands[player]
            if hand_game
            else tuple(c for c in (*hands[player], *skat) if c not in buried)
        )
        return _play(
            seat,
            game,
            cards,
            buried,
            hand_game,
            ouvert,
            hands[decision.seats[(seat + 1) % 3]],
            hands[decision.seats[(seat + 2) % 3]],
            work,
        )

    batch = {}
    for action in actions:
        work.prepare_unit()
        choice = action
        if decision.phase == "bidding":
            turn = finish_auction(decision, action, plans, willingness, work)
            player, bid = turn.declarer, turn.effective_value
            if player is None:
                batch[action] = ListGame(None, None)
                continue
            strategy = plans[player]
            use_hand = strategy.hand_game and (strategy.game != "null" or bid <= 35)
            choice = f"hand:{strategy.game}:plain" if use_hand else "pickup"
        else:
            player, bid = decision.actor, decision.turn.effective_value
        hand_game = choice != "pickup"
        if hand_game:
            _, game, level = choice.split(":")
            buried = skat
        else:
            game, buried = pickup(player, bid > 23)
            level = "plain"
        declaration = GameDeclaration(
            game,
            hand_game=hand_game,
            ouvert=level == "ouvert",
            schneider_announced=game != "null" and level != "plain",
            schwarz_announced=game != "null" and level in ("schwarz", "ouvert"),
            bid_value=bid,
        )
        facts = terminal(player, game, buried, hand_game, declaration.ouvert)
        count = infer_matadors_from_declarer_cards(game, (*hands[player], *skat))
        score = _settled_terminal_utility(
            facts, replace(declaration, matadors=count), "declarer", game == "null"
        ).local_side_game_score
        batch[action] = ListGame(player, score)
    return batch


def _actor_score(decision, game):
    if game.declarer_id is None:
        return 0
    return game.settlement_score if game.declarer_id == decision.actor else -game.settlement_score


def _cent_values(decision, batches, work):
    """Choose one basis only after accounting for every alternative on every deal."""
    terms = decision.cent
    actor_seat = decision.seats.index(decision.actor)
    transfers = {}
    gaps = set()
    gross = dict.fromkeys(decision.actions, Fraction())
    net = dict.fromkeys(decision.actions, Fraction())
    for batch in batches:
        for action, game in batch.items():
            work.check()
            if game.declarer_id is None:
                # No game transfer. The corresponding provider posting is not established.
                gaps.add("passed_posting_unknown")
                continue
            if game not in transfers:
                offset = (decision.seats.index(game.declarer_id) - actor_seat) % 3
                transfers[game] = cent_transfers(
                    terms.players, terms.players[offset], game.settlement_score, terms.tariff,
                    provider_fees=terms.provider_fees,
                )[0]
            personal = transfers[game]
            gross[action] += personal.gross.value
            if personal.net is None:
                gaps.update(personal.unresolved)
            else:
                net[action] += personal.net.value
    totals = gross if gaps else net
    return {action: total / len(batches) for action, total in totals.items()}, tuple(sorted(gaps))


def compare_auction(decision, *, tournament=None, cancelled=None, clock=monotonic):
    work = _Work(decision.settings, clock, cancelled)
    actions = decision.actions
    batches, rows = [], []
    status, basis, score_context = "complete", None, decision.table_score
    conditional = ()
    gaps = ()
    unknown = tuple(c for c in get_full_deck() if c not in decision.starting_hand)
    rng = Random(derive_simulation_child_seed(decision.settings.random_seed, decision.method))
    points = decision.objective == LIST_POINTS
    actor_index = decision.seats.index(decision.actor)
    weight = decision.downside_weight

    @lru_cache(maxsize=256)
    def personal_points(game):
        return score_game(decision.seats, game)[actor_index]

    try:
        work.check()
        if points and decision.event_terms and decision.event_terms.status == "conflict":
            raise _Stopped("unavailable", "score_conflict")
        if tournament is not None and decision.objective != "tournament_net":
            raise ValueError("A monetary scenario requires the tournament net objective.")
        money = None
        if decision.objective == "tournament_net" and tournament is not None:
            money = tournament.prepare(decision, work)
            basis = money.model.scenario_set_id
            p = money.prefix.prepared
            score_context = (p.personal_points, p.own_losses, p.remaining_including_current)
        for _ in range(decision.settings.requested_worlds):
            batch = _common_deal(decision, actions, unknown, rng, work)
            work.check()
            batches.append(batch)
        values = money.values(batches, work) if money else {}
        if decision.cent:
            values, gaps = _cent_values(decision, batches, work)
            basis = "gross" if gaps else "net"
        for action in actions:
            games = [b[action] for b in batches]
            total = downside = 0
            wins = defended = passed = 0
            for game in games:
                work.check()
                score = _actor_score(decision, game)
                wins += score > 0
                passed += game.declarer_id is None
                defended += game.declarer_id is not None and game.declarer_id != decision.actor
                delta = personal_points(game) if points else score
                total += delta
                if points:
                    downside += max(-delta, 0)
            mean = Fraction(total, len(games))
            if points:
                loss = Fraction(downside, len(games))
                rows.append(ListPointsRow.from_means(
                    action, mean, wins, defended, passed, loss, weight))
            else:
                expected = values[action] if money or decision.cent else mean
                rows.append(AuctionRow(action, expected, wins, defended, passed))
        work.check()
        if decision.objective == "tournament_net" and money is None:
            # Keep complete hand-only comparisons explicitly outside the monetary ranking.
            conditional = tuple(rows)
            rows.clear()
            status = "field_facts_missing"
    except _Stopped as stop:
        status = stop.reason
        rows.clear()
        if decision.cent:
            basis, gaps = None, ()
    return AuctionComparison(
        decision,
        status,
        len(batches),
        tuple(rows),
        plan(decision.starting_hand),
        work.card_transitions,
        basis,
        score_context,
        conditional,
        gaps,
    )
