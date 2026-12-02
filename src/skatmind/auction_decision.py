"""Own original-ten decisions. A recorded action labels its prefix; it never completes it."""

from dataclasses import dataclass
from fractions import Fraction

from .bidding import BID_VALUES, BidAction, replay_bidding
from .deck import get_full_deck
from .game_declaration import SUIT_GAME_TYPES
from .live_cent import LiveCentTerms
from .public_hand_constraint import canonicalize_cards
from .session_history import _reconstruct_session_prefix_v1
from .session_transitions import replay_session_state_v1
from .whole_game_rollout_contracts import WholeGameRolloutSettingsV1

LIST_POINTS = "personal_list_points_v1"
SCORE_POLICY = "score_preservation_v1"
REFERENCE_POINTS = 1100


@dataclass(frozen=True, slots=True)
class AuctionEventTerms:
    preparation: str
    status: str


def action_key(event):
    return event.action if event.value is None else f"{event.action}:{event.value}"


def hand_key(declaration):
    level = (
        "ouvert"
        if declaration.ouvert
        else "schwarz"
        if declaration.schwarz_announced
        else "schneider"
        if declaration.schneider_announced
        else "plain"
    )
    return f"hand:{declaration.game_type}:{level}"


@dataclass(frozen=True, slots=True, kw_only=True)
class AuctionDecision:
    source_id: str
    source_revision: int
    source_fingerprint: str
    game_id: str
    position: int | None
    actor: str
    seats: tuple[str, ...]
    starting_hand: tuple[str, ...]
    prefix: tuple[BidAction, ...]
    phase: str
    objective: str
    settings: WholeGameRolloutSettingsV1
    cent: LiveCentTerms | None = None
    terms_identity: tuple | None = None
    actual: str | None = None
    observation_revision: int | None = None
    table_score: tuple[int, int, int] | None = None
    event_terms: AuctionEventTerms | None = None
    method = "original_ten_auction_rollout_v1"

    def __post_init__(self):
        turn = self.turn
        if (
            len(self.starting_hand) != 10
            or len(set(self.starting_hand)) != 10
            or not set(self.starting_hand) <= set(get_full_deck())
            or self.settings.objective != "complete_settlement"
        ):
            raise ValueError("An original-ten decision requires ten known cards and settlement.")
        expected = {"bidding": turn.actor, "before_pickup": turn.declarer}
        if self.actor not in self.seats or expected.get(self.phase) != self.actor:
            raise ValueError("Not the perspective player's auction decision.")
        objectives = (("personal_net",) if self.cent else
                      (LIST_POINTS, "tournament_net") if self.position is not None else
                      ("signed_settlement",))
        if (
            self.objective not in objectives
            or (self.cent is None) != (self.terms_identity is None)
            or self.cent
            and self.position is not None
        ):
            raise ValueError("The objective must belong to this recording.")
        if self.objective == LIST_POINTS and (
            not 1 <= self.position <= 36 or self.table_score is not None
            and self.table_score[2] != 37 - self.position
        ):
            raise ValueError("List-point context must precede the selected game.")
        object.__setattr__(self, "starting_hand", canonicalize_cards(self.starting_hand))
        if self.actual is not None and self.actual not in self.actions + self.unsupported:
            raise ValueError("The observed action is not legal at its own cutoff.")

    @property
    def turn(self):
        return replay_bidding(self.seats, self.prefix)

    @property
    def key(self):
        return f"{self.phase}:{len(self.prefix)}"

    @property
    def downside_weight(self):
        if self.objective != LIST_POINTS or self.table_score is None:
            return None
        score, _, remaining = self.table_score
        positive = max(0, score)
        return Fraction(positive, REFERENCE_POINTS + positive) * Fraction(37 - remaining, 36)

    @property
    def unsupported(self):
        if self.phase != "before_pickup":
            return ()
        return tuple(
            f"hand:null:{level}"
            for level, limit in (("plain", 35), ("ouvert", 59))
            if self.turn.effective_value > limit
        )

    @property
    def actions(self):
        turn = self.turn
        if self.phase == "before_pickup":
            hands = tuple(
                f"hand:{game}:{level}"
                for game in (*SUIT_GAME_TYPES, "grand")
                for level in ("plain", "schneider", "schwarz", "ouvert")
            )
            return (
                "pickup",
                *hands,
                *(
                    key
                    for key in ("hand:null:plain", "hand:null:ouvert")
                    if key not in self.unsupported
                ),
            )
        bids = tuple(f"bid:{v}" for v in BID_VALUES if v > (turn.value or 0))
        return (
            (*bids, "pass")
            if "bid" in turn.actions
            else tuple(
                f"hold:{turn.value}" if action == "hold" else action for action in turn.actions
            )
        )


def auction_phase(seats, actor, events, hand):
    turn = replay_bidding(seats, events)
    if actor is None:
        return "missing_perspective"
    if turn.actor is None and turn.declarer is None:
        return "passed_out"
    if turn.actor is None and turn.declarer != actor:
        return "other_declarer"
    if any(e.action == "pass" and e.player_id == actor for e in events):
        return "own_pass"
    if len(hand or ()) != 10:
        return "missing_hand"
    if turn.actor is None:
        return "before_pickup"
    return "bidding" if turn.actor == actor else "other_turn"


def session_auction_decision(document, settings, *, binding=None, revision=None):
    """Return a decision or its presentation gap. Revision selects an actual command."""
    state = document.state
    actual = None
    if revision is None:
        facts = replay_session_state_v1(state)
    else:
        if not 1 <= revision <= state.revision:
            raise ValueError("Unknown Session revision.")
        command = state.command_log[revision - 1].command
        if command.kind == "record_bid" and command.observation.player_id == state.local_player_id:
            actual = action_key(command.observation)
        elif command.kind == "record_pickup" and command.player_id == state.local_player_id:
            actual = "pickup"
        elif command.kind == "set_declaration" and command.declaration.hand_game:
            actual = hand_key(command.declaration)
        else:
            return "not_own_decision"
        _, facts = _reconstruct_session_prefix_v1(state, target_revision=revision - 1)
    if facts.picked_up or facts.declaration:
        return "after_decision"
    if actual and actual.startswith("hand:") and facts.declarer_player_id != facts.local_player_id:
        return "other_declarer"
    if not facts.bidding and (
        facts.declarer_player_id or actual == "pickup" or actual and actual.startswith("hand:")
    ):
        return "missing_auction"
    actor = facts.local_player_id
    hand = facts.initial_hand_for(actor)
    phase = auction_phase(facts.player_ids, actor, facts.bidding, hand)
    if phase not in ("before_pickup", "bidding"):
        return phase
    return AuctionDecision(
        source_id=state.session_id,
        source_revision=state.revision,
        source_fingerprint=document.content_fingerprint,
        game_id=facts.game_id or state.session_id,
        position=None,
        actor=actor,
        seats=facts.player_ids,
        starting_hand=hand,
        prefix=facts.bidding,
        phase=phase,
        settings=settings,
        actual=actual,
        observation_revision=revision,
        objective="personal_net" if binding else "signed_settlement",
        cent=binding.terms if binding else None,
        terms_identity=(
            binding.round_id,
            binding.round_revision,
            binding.context_fingerprint,
            binding.position,
        )
        if binding
        else None,
    )


def match_auction_decision(
    workspace, fingerprint, position, settings, *, index=None, score_for_game=None,
    objective=LIST_POINTS,
):
    """Index is the exact number of bids already observed. No inferred legacy auction."""
    if not 1 <= position <= 36:
        raise ValueError("Invalid selected Match game.")
    slot = workspace.slots[position - 1]
    game = slot.observed_game or slot.passed_game
    if game is None:
        return "missing_auction"
    actor = game.perspective_player_id
    seats = tuple(p.player_id for p in game.players)
    events = slot.bidding
    hand = game.perspective_initial_hand
    actual = None
    if index is None:
        if not events and (slot.picked_up or game.declaration or game.declarer_player_id):
            return "missing_auction"
        if slot.picked_up or game.declaration:
            return "after_decision"
    elif not 0 <= index <= len(events):
        raise ValueError("Unknown auction observation.")
    elif index < len(events):
        event = events[index]
        if event.player_id != actor:
            return "not_own_decision"
        actual = action_key(event)
        events, hand = events[:index], slot.bidding_hands[index]
    else:
        if not events or replay_bidding(seats, events).declarer != actor:
            return "missing_auction"
        if slot.picked_up:
            actual = "pickup"
        elif game.declaration and game.declaration.hand_game:
            actual = hand_key(game.declaration)
        else:
            return "missing_observation"
        hand = slot.before_pickup_hand
    phase = auction_phase(seats, actor, events, hand)
    if phase not in ("bidding", "before_pickup"):
        return phase
    from .auction_money import recorded_table_score

    score = (
        recorded_table_score(workspace, position) if score_for_game is None else score_for_game()
    )
    return AuctionDecision(
        source_id=game.match_id,
        source_revision=workspace.revision,
        source_fingerprint=fingerprint,
        game_id=game.game_id,
        position=position,
        actor=actor,
        seats=seats,
        starting_hand=hand,
        prefix=events,
        phase=phase,
        objective=objective,
        actual=actual,
        settings=settings,
        table_score=score,
    )


def session_auction_observations(document, settings, binding=None):
    for record in document.state.command_log:
        command = record.command
        if (
            command.kind == "record_bid"
            and command.observation.player_id != document.state.local_player_id
        ):
            continue
        if (
            command.kind in ("record_bid", "record_pickup")
            or command.kind == "set_declaration"
            and command.declaration.hand_game
        ):
            decision = session_auction_decision(
                document, settings, revision=record.revision, binding=binding
            )
            if decision not in ("other_declarer", "not_own_decision", "after_decision"):
                yield record.revision, decision


def match_auction_observations(workspace, fingerprint, position, settings):
    from functools import cache

    from .auction_money import recorded_table_score

    slot = workspace.slots[position - 1]
    game = slot.observed_game or slot.passed_game
    if not game:
        return

    # All own decisions in one game have the same earlier settled table results.
    @cache
    def score_for_game():
        return recorded_table_score(workspace, position)

    def at(index):
        return match_auction_decision(
            workspace, fingerprint, position, settings, index=index, score_for_game=score_for_game
        )

    for i, event in enumerate(slot.bidding):
        if event.player_id == game.perspective_player_id:
            yield i, at(i)
    if (
        slot.picked_up
        or game.declaration
        and game.declaration.hand_game
        and game.declarer_player_id == game.perspective_player_id
    ):
        i = len(slot.bidding)
        yield i, at(i)
