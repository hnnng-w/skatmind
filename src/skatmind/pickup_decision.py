"""Allowlisted decision-time projection; no plays, opponent hands or scores cross this boundary."""

from .pickup_comparison import PickupChoice, PickupDecision
from .session_transitions import replay_session_state_v1


def _actual(declaration, discarded):
    if not declaration or declaration.hand_game or len(discarded or ()) != 2:
        return None
    contract = "null_ouvert" if declaration.ouvert else declaration.game_type
    return PickupChoice(contract, tuple(discarded))


def session_pickup_decision(document, settings, *, binding=None, recorded=False):
    state = document.state
    facts = replay_session_state_v1(state)
    actor = facts.local_player_id
    if not actor or facts.declarer_player_id != actor:
        return None
    actual = _actual(facts.declaration, facts.discarded_cards)
    if recorded:
        if actual is None:
            return None
    elif not facts.picked_up or facts.declaration is not None:
        return None
    bid = facts.declaration.bid_value if recorded else facts.pickup_bid
    # Old declarer records can prove the original twelve by explicit dealt-card
    # commands. Never infer cards from the later playing history or final score.
    hand = facts.initial_hand_for(actor) or ()
    if bid is None or bid < 18 or len(hand) != 10 or len(facts.known_skat) != 2:
        return None
    return PickupDecision(
        source_id=state.session_id,
        source_revision=state.revision,
        source_fingerprint=document.content_fingerprint,
        game_id=facts.game_id or state.session_id,
        actor=actor,
        seats=facts.player_ids,
        starting_hand=hand,
        skat=facts.known_skat,
        bid=bid,
        settings=settings,
        objective="personal_net" if binding else "signed_settlement",
        actual=actual,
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


def match_pickup_decision(workspace, fingerprint, position, settings, *, recorded=False):
    slot = workspace.slots[position - 1]
    game = slot.observed_game
    if game is None:
        return None
    actual = _actual(game.declaration, game.discarded_cards)
    if recorded:
        if actual is None or game.declarer_player_id != game.perspective_player_id:
            return None
    elif not slot.picked_up or game.declaration is not None:
        return None
    bid = game.declaration.bid_value if recorded else slot.pickup_bid
    if bid is None or bid < 18 or not game.perspective_initial_hand or not game.original_skat:
        return None
    return PickupDecision(
        source_id=game.match_id,
        source_revision=workspace.revision,
        source_fingerprint=fingerprint,
        game_id=game.game_id,
        actor=game.perspective_player_id,
        seats=tuple(p.player_id for p in game.players),
        starting_hand=game.perspective_initial_hand,
        skat=game.original_skat,
        bid=bid,
        settings=settings,
        objective="interim_list_points",
        actual=actual,
    )
