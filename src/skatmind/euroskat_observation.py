"""Observed EuroSkat actions at the boundary after a chronological play prefix."""

from dataclasses import dataclass

from .deck import get_full_deck
from .public_hand_constraint import canonicalize_cards
from .rules import get_legal_cards

GIFT_ENDINGS = {"accept": "euroskat_defender_gift", "give": "euroskat_declarer_gift"}
PAIR_ACTIONS = ("original_skat", "final_discards")


@dataclass(frozen=True, slots=True, kw_only=True)
class EuroSkatObservation:
    action: str
    play_count: int
    player_id: str | None = None
    proposal: int | None = None
    cards: tuple[str, ...] = ()

    def __post_init__(self):
        if self.action not in ("expose", "propose", "accept", "decline", "give", *PAIR_ACTIONS):
            raise ValueError("Unknown observation.")
        if type(self.play_count) is not int or not 0 <= self.play_count <= 30:
            raise ValueError("Expected a play boundary.")
        if self.action in PAIR_ACTIONS:
            if self.player_id is not None:
                raise ValueError("Postgame evidence has no acting player.")
        elif not isinstance(self.player_id, str) or not self.player_id.strip():
            raise ValueError("An observed action requires its actual player.")
        if self.action in ("accept", "decline"):
            if type(self.proposal) is not int or self.proposal < 1:
                raise ValueError("A response must identify its proposal.")
        elif self.proposal is not None:
            raise ValueError("Only a response can reference a proposal.")
        if (
            not isinstance(self.cards, (tuple, list))
            or any(c not in get_full_deck() for c in self.cards)
            or len(set(self.cards)) != len(self.cards)
        ):
            raise ValueError("Expected distinct cards.")
        if self.action in PAIR_ACTIONS and len(self.cards) != 2:
            raise ValueError("Expected a pair.")
        if self.action == "expose" and not 1 <= len(self.cards) <= 10:
            raise ValueError("Exposure needs a nonempty remaining hand.")
        if self.action not in ("expose", *PAIR_ACTIONS) and self.cards:
            raise ValueError("A gift cannot supply card knowledge.")
        object.__setattr__(self, "cards", canonicalize_cards(tuple(self.cards)))

    def to_dict(self):
        return {
            "action": self.action,
            "play_count": self.play_count,
            "player_id": self.player_id,
            "proposal": self.proposal,
            "cards": list(self.cards),
        }


def unanswered_proposals(events):
    answered = {e.proposal for e in events if e.proposal is not None}
    return tuple(
        (i, e) for i, e in enumerate(events, 1) if e.action == "propose" and i not in answered
    )


def exposed_hand(events, plays, count):
    exposure = next((e for e in events if e.action == "expose" and e.play_count <= count), None)
    if exposure is None:
        return None
    used = {c for _, c in plays[exposure.play_count : count]}
    return tuple(c for c in exposure.cards if c not in used)


def validate_observation(
    event, events, *, players, declarer, declaration, plays, ended, initial_hands, skat, discards
):
    if declaration is None or event.play_count != len(plays):
        raise ValueError("This observation belongs to a different play boundary.")
    if event.action in PAIR_ACTIONS:
        if not ended:
            raise ValueError("Later evidence requires a completed recording.")
        pair = set(event.cards)
        if event.action == "original_skat":
            invalid = {c for hand in initial_hands.values() for c in hand}
            invalid.update(c for p, c in plays if declaration.hand_game or p != declarer)
            if declaration.hand_game:
                invalid.update(exposed_hand(events, plays, len(plays)) or ())
            existing = skat
        else:
            if declaration.hand_game:
                raise ValueError("A Hand game has no final discards.")
            invalid = {c for _, c in plays}
            invalid.update(c for p, hand in initial_hands.items() if p != declarer for c in hand)
            invalid.update(exposed_hand(events, plays, len(plays)) or ())
            existing = discards
        if len(existing) == 2 or not set(existing) <= pair or pair & invalid:
            raise ValueError("The pair conflicts with accepted evidence.")
        known_skat = pair if event.action == "original_skat" else set(skat)
        known_discards = pair if event.action == "final_discards" else set(discards)
        if len(initial_hands.get(declarer, ())) == 10 and len(known_skat) == 2:
            owned = set(initial_hands[declarer]) | known_skat
            known_playable = {c for p, c in plays if p == declarer}
            known_playable.update(exposed_hand(events, plays, len(plays)) or ())
            if not (known_discards | known_playable) <= owned:
                raise ValueError("The cards contradict the declarer's pickup.")
        playable = {c for p, c in plays if p == declarer}
        playable.update(exposed_hand(events, plays, len(plays)) or ())
        if len(playable | known_discards | known_skat | set(initial_hands.get(declarer, ()))) > 12:
            raise ValueError("The supplied cards exceed possible declarer ownership.")
        return
    if ended or len(plays) >= 30 or event.player_id not in players:
        raise ValueError("Expected an active game and a seated player.")
    if (event.action in ("expose", "give")) != (event.player_id == declarer):
        raise ValueError("The observed action belongs to a different player.")
    pending = dict(unanswered_proposals(events))
    if event.action == "propose" and any(p.play_count == len(plays) for p in pending.values()):
        raise ValueError("This boundary already has an unanswered proposal.")
    if event.action in ("accept", "decline"):
        proposal = pending.get(event.proposal)
        if (
            not proposal
            or proposal.play_count != len(plays)
            or proposal.player_id == event.player_id
        ):
            raise ValueError("Only the other defender can answer this current proposal.")
    if event.action == "expose":
        if any(e.action == "expose" for e in events):
            raise ValueError("Exposure has already been recorded.")
        used = {c for _, c in plays}
        held = set(event.cards)
        if (
            len(held) != 10 - sum(p == declarer for p, _ in plays)
            or held & (used | set(discards) | (set(skat) if declaration.hand_game else set()))
            or any(held.intersection(hand) for p, hand in initial_hands.items() if p != declarer)
        ):
            raise ValueError("Expected the complete remaining declarer hand.")
        # Replay the declarer's own now-known playable hand to check prior failures to follow.
        starting = held | {c for p, c in plays if p == declarer}
        known = initial_hands.get(declarer, ())
        if len(starting | set(known) | set(skat) | set(discards)) > 12:
            raise ValueError("Exposure conflicts with known ownership.")
        if known and (declaration.hand_game or len(skat) == len(discards) == 2):
            expected = (
                set(known) if declaration.hand_game else (set(known) | set(skat)) - set(discards)
            )
            if len(known) == 10 and starting != expected:
                raise ValueError("Exposure conflicts with the known hand.")
        for i, (p, c) in enumerate(plays):
            if p == declarer:
                trick = [card for _, card in plays[i - i % 3 : i]]
                if c not in get_legal_cards(list(starting), trick, declaration.game_type):
                    raise ValueError("Exposure contradicts an earlier failure to follow.")
                starting.remove(c)
