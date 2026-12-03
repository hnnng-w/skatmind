"""Save the actual pickup or the joint choice in one guarded recording replacement."""

from dataclasses import dataclass
from hmac import compare_digest

from skatmind.bidding import replay_bidding
from skatmind.deck import get_full_deck
from skatmind.game_declaration import GameDeclaration
from skatmind.match_capture_game_updates import rebuild_match_capture_game_v1
from skatmind.match_source_coordination import match_source_coordinator
from skatmind.match_workspace_contracts import MatchWorkspaceSlotV1
from skatmind.match_workspace_operations import _replace_slot
from skatmind.pickup_comparison import CONTRACTS, PickupChoice
from skatmind.session_commands import (
    RecordSessionDealtCardCommandV1,
    RecordSessionDiscardCommandV1,
    RecordSessionPickupCommandV3,
    SetSessionDeclarationCommandV1,
)
from skatmind.session_transitions import apply_session_command_v1, replay_session_state_v1

from .bidding_capture import _require_fresh
from .compact_declaration_http import DeclarationConflict, declaration_binding
from .session_card_entry import CardEntryError, validate_card_selection
from .session_frontend import (
    _collect_current_checkpoint,
    _persist_session_mutation,
    default_session_position_export_options_v1,
)
from .whole_match_progress import file_identity


def pickup_binding(active, session):
    marker = "session-pickup" if session else "match-pickup"
    return declaration_binding(active, marker, active.saved_file_identity)


@dataclass(frozen=True)
class PickupEntry:
    actor: str
    seats: tuple
    players: tuple
    picked: bool
    bid: int | None
    unbid_take: bool
    hand: tuple
    skat: tuple
    unavailable_cards: tuple
    can_declare: bool

    @property
    def stage(self):
        if self.picked:
            if len(self.skat) < 2:
                return "skat_cards"
            if len(self.hand) == 10 and self.can_declare:
                return "discards"
        return None

    @property
    def candidates(self):
        if self.stage == "discards":
            return self.hand + self.skat
        return tuple(c for c in get_full_deck() if c not in self.unavailable_cards)


def pickup_entry(active, session, facts=None):
    if session:
        facts = facts or replay_session_state_v1(active.state)
        actor = facts.local_player_id
        if (not actor or facts.declarer_player_id not in (None, actor) or facts.declaration
                or facts.phase not in ("deal", "declaration")
                and not (facts.phase == "setup" and (facts.bidding or facts.picked_up))):
            return None
        seats, players = facts.player_ids, facts.players
        events, picked, bid = facts.bidding, facts.picked_up, facts.pickup_bid
        hand, skat = facts.initial_hand_for(actor) or (), facts.known_skat
        unavailable = (*skat, *(c for _, cards in facts.initial_known_hands for c in cards))
        can_declare = facts.phase == "declaration"
    else:
        slot = active.workspace.slots[active.selected_position - 1]
        game = slot.observed_game
        if (not game or game.declaration or not game.perspective_player_id or game.plays
                or game.declarer_player_id not in (None, game.perspective_player_id)):
            return None
        actor, seats = game.perspective_player_id, tuple(p.player_id for p in game.players)
        players = active.workspace.match_definition.participants
        events, picked, bid = slot.bidding, slot.picked_up, slot.pickup_bid
        hand, skat = game.perspective_initial_hand or (), game.original_skat or ()
        unavailable, can_declare = (*hand, *skat), True
    unbid_take = False
    if events:
        turn = replay_bidding(seats, events)
        if turn.declarer != actor:
            return None
        bid = turn.effective_value
        unbid_take = turn.value is None
    return PickupEntry(actor, seats, players, picked, bid, unbid_take, hand, skat,
                       unavailable, can_declare)


def checked_entry(active, fields, session):
    active.require_attached()
    binding = fields.pop("selection", "")
    if (fields.pop("managed_handle", None) != active.handle or not isinstance(binding, str)
            or not binding.isascii()
            or not compare_digest(binding, pickup_binding(active, session))):
        raise DeclarationConflict()
    _require_fresh(active, session)
    entry = pickup_entry(active, session)
    if entry is None:
        raise DeclarationConflict()
    return entry


@dataclass(frozen=True)
class PickupDraft:
    source: str
    contract: str
    cards: tuple[str, ...]
    bid: str
    prior_error: object | None = None


def read_draft(source, fields, entry):
    """Only native set controls use repeated cards. Scalar legacy fields never mix in."""
    allowed = {"cards", "analysis_effort", "apply_block"}
    if entry.stage == "discards":
        allowed.add("contract")
        if entry.bid is None:
            allowed.add("pickup_bid")
    if fields.keys() - allowed:
        raise CardEntryError("fields")
    raw = fields.get("cards", [])
    cards = (raw,) if isinstance(raw, str) else tuple(raw)
    contract = fields.get("contract", "")
    if cards:
        cards = validate_card_selection(cards, capacity=len(entry.candidates))
        if not set(cards) <= set(entry.candidates):
            raise CardEntryError("unavailable")
    if contract and contract not in CONTRACTS:
        raise ValueError("Invalid contract.")
    return PickupDraft(source, contract, cards, fields.get("pickup_bid", ""))


def _apply(state, command_type, **fields):
    result = apply_session_command_v1(
        state, command_type(expected_revision=state.revision, **fields)
    )
    if result.status != "applied":
        raise ValueError(result.diagnostics[0].message)
    return result.state


def _session_save(active, cards, bid, choice):
    state = active.state
    facts = replay_session_state_v1(state)
    if choice:
        if not facts.picked_up:
            raise ValueError("Save the pickup first.")
        state = _apply(state, SetSessionDeclarationCommandV1, declaration=_declaration(choice, bid))
        for card in choice.discards:
            state = _apply(state, RecordSessionDiscardCommandV1, card=card)
    else:
        if not facts.picked_up or facts.pickup_bid is None and bid is not None:
            state = _apply(
                state, RecordSessionPickupCommandV3, player_id=facts.local_player_id, bid_value=bid
            )
        elif not cards:
            raise ValueError("No new pickup cards.")
        for card in cards:
            state = _apply(
                state,
                RecordSessionDealtCardCommandV1,
                destination="skat",
                player_id=None,
                card=card,
            )
    checkpoints = _collect_current_checkpoint(
        state=state,
        checkpoints=active.decision_checkpoints,
        export_options=default_session_position_export_options_v1(),
    )
    active.operation_feedback.begin()
    result = _persist_session_mutation(
        active,
        state=state,
        checkpoints=checkpoints,
        result_status="applied",
        diagnostics=(),
        verify_file_identity=True,
    )
    if result.status != "applied":
        raise DeclarationConflict()


def _declaration(choice, bid):
    ouvert = choice.contract == "null_ouvert"
    return GameDeclaration("null" if ouvert else choice.contract, ouvert=ouvert, bid_value=bid)


def _match_save(active, cards, bid, choice):
    workspace = active.workspace
    slot = workspace.slots[active.selected_position - 1]
    game = slot.observed_game
    if game is None or game.declaration is not None:
        raise DeclarationConflict()
    if choice:
        if not slot.picked_up:
            raise ValueError("Save the pickup first.")
        game = rebuild_match_capture_game_v1(
            workspace,
            game,
            declaration=_declaration(choice, bid),
            declarer_player_id=game.perspective_player_id,
            discarded_cards=choice.discards,
        )
    elif cards:
        if game.original_skat is not None:
            raise DeclarationConflict()
        game = rebuild_match_capture_game_v1(workspace, game, original_skat=cards)
    candidate = MatchWorkspaceSlotV1._from_validated(
        match_position=slot.match_position,
        slot_kind="observed_game",
        observed_game=game,
        passed_deal=None,
        bidding=slot.bidding,
        bidding_hands=slot.bidding_hands,
        picked_up=True,
        pickup_bid=bid,
        before_pickup_hand=(game.perspective_initial_hand if slot.bidding and not slot.picked_up
                            else slot.before_pickup_hand),
    )
    change = _replace_slot(
        workspace,
        operation="set_observed_game",
        expected_revision=workspace.revision,
        match_position=slot.match_position,
        candidate_slot=candidate,
    )
    if change.status == "applied":
        with match_source_coordinator(active.category_root).lock:
            if (
                file_identity(active.path) != active.saved_file_identity
                or active.capture.save_candidate(change.workspace) == "conflict"
            ):
                raise DeclarationConflict()
            active.saved_file_identity = file_identity(active.path)
        active.capture.report_store.clear()
        active.live.invalidate()
        active.recovery.clear()
        active.transfer_notice = None
        active.operation_feedback.begin()


def save_pickup(active, values, *, session, live_page):
    fields = dict(values)
    entry = checked_entry(active, fields, session)
    action = fields.pop("pickup_form")
    if action in ("skat_cards", "discards"):
        if not live_page or action != entry.stage:
            raise DeclarationConflict()
        if fields.pop("pickup_action", None) != "save":
            raise ValueError("Expected an explicit save.")
        draft = read_draft(values["selection"], fields, entry)
        cards = draft.cards
        if not cards:
            raise CardEntryError("empty")
        if action == "skat_cards" and session:
            if len(cards) > 2 - len(entry.skat):
                raise CardEntryError("capacity")
        elif len(cards) != 2:
            raise CardEntryError("pickup_pair")
        choice = PickupChoice(draft.contract, cards) if action == "discards" else None
        raw_bid = draft.bid
    else:
        raw_bid = fields.pop("pickup_bid", "") if entry.bid is None else ""
        cards = tuple(c for c in (fields.pop("card_one", ""), fields.pop("card_two", "")) if c)
        if not set(cards) <= set(get_full_deck()) or len(set(cards)) != len(cards):
            raise ValueError("Invalid pair.")
        choice = PickupChoice(fields.pop("contract", ""), cards) if action == "choice" else None
        if action not in ("choice", "pickup") or fields:
            raise ValueError("Unexpected pickup fields.")
        if choice and entry.stage == "discards" and not set(cards) <= set(entry.candidates):
            raise ValueError("Discards must belong to the known hand.")
    bid = int(raw_bid) if raw_bid else entry.bid
    if bid is not None and bid < 18:
        raise ValueError("Invalid bid.")
    if session:
        _session_save(active, cards, bid, choice)
        return "/sessions/current#session-recording" if choice else "/sessions/current#prepare-game"
    _match_save(active, cards, bid, choice)
    anchor = "match-recording" if choice else "prepare-game"
    return f"/matches/position/{active.selected_position}#{anchor}"
