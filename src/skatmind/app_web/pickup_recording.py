"""Save the actual pickup or the joint choice in one guarded recording replacement."""

from hmac import compare_digest

from skatmind.bidding import replay_bidding
from skatmind.deck import get_full_deck
from skatmind.game_declaration import GameDeclaration
from skatmind.match_capture_game_updates import rebuild_match_capture_game_v1
from skatmind.match_source_coordination import match_source_coordinator
from skatmind.match_workspace_contracts import MatchWorkspaceSlotV1
from skatmind.match_workspace_operations import _replace_slot
from skatmind.pickup_comparison import PickupChoice
from skatmind.session_commands import (
    RecordSessionDealtCardCommandV1,
    RecordSessionDiscardCommandV1,
    RecordSessionPickupCommandV3,
    SetSessionDeclarationCommandV1,
)
from skatmind.session_transitions import apply_session_command_v1, replay_session_state_v1

from .card_entry_http import _fresh
from .compact_declaration_http import DeclarationConflict, declaration_binding
from .session_frontend import (
    _collect_current_checkpoint,
    _persist_session_mutation,
    default_session_position_export_options_v1,
)
from .whole_match_progress import file_identity


def pickup_binding(active, session):
    marker = "session-pickup" if session else "match-pickup"
    return declaration_binding(active, marker, active.saved_file_identity)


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


def save_pickup(active, values, *, session):
    active.require_attached()
    fields = dict(values)
    binding = fields.pop("selection", "")
    if (
        any(type(v) is not str for v in values.values())
        or fields.pop("managed_handle", None) != active.handle
        or not binding.isascii()
        or not compare_digest(binding, pickup_binding(active, session))
        or active.saved_file_identity != file_identity(active.path)
    ):
        raise DeclarationConflict()
    _fresh(active, session=session)
    action = fields.pop("pickup_form")
    if session:
        facts = replay_session_state_v1(active.state)
        if facts.declaration is not None:
            raise DeclarationConflict()
        bid = facts.bidding_turn.effective_value if facts.bidding else facts.pickup_bid
    else:
        slot = active.workspace.slots[active.selected_position - 1]
        game = slot.observed_game
        if game is None:
            raise DeclarationConflict()
        bid = (
            replay_bidding(tuple(p.player_id for p in game.players), slot.bidding).effective_value
            if slot.bidding
            else slot.pickup_bid
        )
    if "pickup_bid" in fields and bid is None:
        raw = fields.pop("pickup_bid")
        bid = int(raw) if raw else None
        if bid is not None and bid < 18:
            raise ValueError("Invalid bid.")
    cards = tuple(c for c in (fields.pop("card_one", ""), fields.pop("card_two", "")) if c)
    if not set(cards) <= set(get_full_deck()) or len(set(cards)) != len(cards):
        raise ValueError("Invalid pair.")
    choice = None
    if action == "choice":
        choice = PickupChoice(fields.pop("contract"), cards)
    elif action != "pickup":
        raise ValueError("Invalid pickup action.")
    if fields:
        raise ValueError("Unexpected pickup fields.")
    if session:
        _session_save(active, cards, bid, choice)
        return "/sessions/current#session-recording" if choice else "/sessions/current#prepare-game"
    _match_save(active, cards, bid, choice)
    anchor = "match-recording" if choice else "prepare-game"
    return f"/matches/position/{active.selected_position}#{anchor}"
