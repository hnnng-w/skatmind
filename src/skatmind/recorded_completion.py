"""Recording-time observations and postgame accounting, without completing hidden hands."""

from dataclasses import dataclass, replace
from itertools import combinations

from .deck import get_full_deck
from .euroskat_observation import GIFT_ENDINGS, EuroSkatObservation
from .final_settlement import (
    build_final_settlement_summary,
    calculate_basic_settlement_score,
    is_schneider_announcement_failed,
    is_schwarz_announced,
)
from .game_declaration import GameDeclaration
from .game_result import build_game_result_summary_from_points
from .game_value import build_game_value_summary
from .matador_inference import get_trump_order_for_matadors, infer_matadors_from_known_ownership
from .overbid import build_overbid_summary
from .rules import get_card_points, get_trick_winner
from .session_incremental_validation import _has_exact_playable_hand


@dataclass(frozen=True)
class RecordingBoundary:
    declaration: GameDeclaration
    declarer: str
    plays: tuple[tuple[str, str], ...]
    initial_hands: tuple[tuple[str, tuple[str, ...]], ...]
    skat: tuple[str, ...]
    discards: tuple[str, ...]
    events: tuple[EuroSkatObservation, ...]
    end: str | None
    known_remaining: tuple[str, ...] | None

    @classmethod
    def session(cls, facts):
        actor = facts.declarer_player_id
        end = "null_failure" if facts.recording_rule_end else facts.game_end_reason
        hand = facts.public_hand_for(actor)
        if hand is None and _has_exact_playable_hand(facts, actor):
            hand = facts.remaining_hand_for(actor)
        return cls(
            facts.declaration,
            actor,
            facts.plays,
            facts.initial_known_hands,
            facts.known_skat,
            facts.discarded_cards,
            facts.observations,
            end,
            hand,
        )

    @classmethod
    def match(cls, game, rule_end):
        plays = tuple((p.player_id, p.card) for p in game.plays)
        hands = (
            ((game.perspective_player_id, game.perspective_initial_hand),)
            if game.perspective_initial_hand
            else ()
        )
        hand = game.exposed_hand_at(len(plays))
        if hand is None and game.perspective_player_id == game.declarer_player_id and hands:
            owned = set(game.perspective_initial_hand)
            if game.declaration.hand_game or game.original_skat and game.discarded_cards:
                if not game.declaration.hand_game:
                    owned.update(game.original_skat)
                    owned.difference_update(game.discarded_cards)
                hand = tuple(
                    c for c in get_full_deck() if c in owned and c not in {c for _, c in plays}
                )
        end = game.gift_ending or (
            "null_failure" if rule_end else "normal_completion" if len(plays) == 30 else None
        )
        return cls(
            game.declaration,
            game.declarer_player_id,
            plays,
            hands,
            game.original_skat or (),
            game.discarded_cards or (),
            game.observations,
            end,
            hand,
        )

    def unavailable(self, action):
        played = {c for _, c in self.plays}
        opponents = {c for p, h in self.initial_hands if p != self.declarer for c in h}
        if action == "original_skat":
            public = set(self.known_remaining or ()) if self.declaration.hand_game else set()
            return (
                public
                | {c for _, h in self.initial_hands for c in h}
                | {c for p, c in self.plays if p != self.declarer or self.declaration.hand_game}
            )
        if action == "final_discards":
            return played | opponents | set(self.known_remaining or ())
        return (
            played
            | opponents
            | set(self.discards)
            | (set(self.skat) if self.declaration.hand_game else set())
        )

    def _captured(self):
        captured = [0, 0]
        tricks = [0, 0]
        for i in range(0, len(self.plays) - 2, 3):
            trick = self.plays[i : i + 3]
            cards = [c for _, c in trick]
            winner = trick[get_trick_winner(cards, self.declaration.game_type)][0]
            side = int(winner != self.declarer)
            tricks[side] += 1
            captured[side] += sum(map(get_card_points, cards))
        return captured, tricks

    def _ownership(self):
        owned = {c for p, h in self.initial_hands if p == self.declarer for c in h}
        owned.update(c for p, c in self.plays if p == self.declarer)
        owned.update((*self.skat, *self.discards, *(self.known_remaining or ())))
        others = {c for p, h in self.initial_hands if p != self.declarer for c in h}
        others.update(c for p, c in self.plays if p != self.declarer)
        if len(owned) == 12:
            others = set(get_full_deck()) - owned
        elif len(others) == 20:
            owned = set(get_full_deck()) - others
        return owned, others

    def _matador_assignments(self):
        """Minimum ownership sets for each direction consistent with known cards."""
        count = self.declaration.matadors
        trumps = get_trump_order_for_matadors(self.declaration.game_type)
        run, stop = set(trumps[:count]), set(trumps[count:count + 1])
        owned, others = self._ownership()
        for required, opposing in ((run, stop), (stop, run)):
            if required.isdisjoint(others) and opposing.isdisjoint(owned):
                yield owned | required, others | opposing

    @property
    def matador_conflict(self):
        if self.declaration is None or self.declaration.matadors is None:
            return False
        return not any(len(owned) <= 12 and len(others) <= 20
                       for owned, others in self._matador_assignments())

    def result(self):
        """Allocate sides for scoring; the played trace and its counts stay literal."""
        given = self.end in GIFT_ENDINGS.values()
        if not (given or self.end in ("null_failure", "normal_completion")):
            return None
        if self.declaration.game_type == "null":
            won = self.end == GIFT_ENDINGS["accept"] or (
                self.end == "normal_completion" and self._captured()[1][0] == 0
            )
            return _null_result(self.declaration, won)

        decl = self.declaration
        if decl.matadors is None:
            owned, others = self._ownership()
            decl = replace(decl, matadors=infer_matadors_from_known_ownership(
                decl.game_type, list(owned), list(others)))
        elif self.matador_conflict:
            # Keep factual allocations, but never price a contradicted declaration.
            decl = replace(decl, matadors=None)
        return self._point_result(decl)

    def _point_result(self, decl):
        captured, tricks = self._captured()
        given = self.end in GIFT_ENDINGS.values()
        count = len(self.plays)
        recipient = None
        if given:
            recipient = "declarer" if self.end == GIFT_ENDINGS["accept"] else "defenders"
            tricks[int(recipient == "defenders")] += 10 - count // 3
        pair = set(self.skat if self.declaration.hand_game else self.discards)
        if count == 30:
            pair = set(get_full_deck()) - {c for _, c in self.plays}
        missing = []
        if decl.matadors is None:
            missing.append("matadors")
        if decl.bid_value is None:
            missing.append("bid")
        value = build_game_value_summary(decl)
        bid = build_overbid_summary(value, decl.bid_value)
        pair_name = "original_skat" if decl.hand_game else "final_discards"
        if recipient == "declarer":
            possible_points = {120 - captured[1]}
        else:
            candidates = set(get_full_deck()) - self.unavailable(pair_name) - pair
            possible_points = {
                captured[0] + sum(map(get_card_points, (*pair, *rest)))
                for rest in combinations(candidates, 2 - len(pair))
            }
        # A missing pair may affect exact points without changing winner or settlement.
        allocations = [
            {"winner_role": side}
            for side, n in zip(("declarer", "defenders"), tricks, strict=True)
            for _ in range(n)
        ]
        winners, scores = set(), set()
        for points in possible_points:
            result = build_game_result_summary_from_points(points, 120 - points)
            won = (
                points > 60
                and not is_schneider_announcement_failed(value, result)
                and (not is_schwarz_announced(value) or tricks[0] == 10)
            )
            winners.add("declarer" if won else "defenders")
            if not missing:
                scores.add(
                    build_final_settlement_summary(value, result, bid, allocations)[
                        "settlement_score"
                    ]
                )
        if len(possible_points) != 1 and len(scores) != 1:
            missing.append(pair_name)
        return CompletionResult(
            _single(winners),
            _single(possible_points),
            recipient,
            (30 - count // 3 * 3) if given else 0,
            _single(scores),
            bid["is_overbid"] is True,
            tuple(missing),
        )


def _single(values):
    return next(iter(values)) if len(values) == 1 else None


def _null_result(declaration, won):
    value = build_game_value_summary(declaration)
    bid = build_overbid_summary(value, declaration.bid_value)
    overbid = bid["is_overbid"] is True
    amount = bid["required_game_value"] if overbid else value["game_value"]
    missing = (
        ("bid",) if declaration.bid_value is None else ("null_overbid",) if amount is None else ()
    )
    score = None if missing else calculate_basic_settlement_score(amount, won and not overbid)
    return CompletionResult(
        "declarer" if won else "defenders", None, None, 0, score, overbid, missing
    )


@dataclass(frozen=True)
class CompletionResult:
    winner: str | None
    declarer_points: int | None
    recipient: str | None
    awarded_cards: int
    score: int | None
    overbid: bool
    missing: tuple[str, ...]
