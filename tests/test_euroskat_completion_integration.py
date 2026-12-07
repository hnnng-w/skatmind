"""Observed boundaries at the recording, analysis, and event-accounting interfaces."""

import random
from dataclasses import replace

import pytest
from event_context_fixtures import synthetic_context
from test_match_workspace_contracts import _definition, _observed_game, _seat_order, _set_game
from test_session_position_export import _options
from test_session_transitions import _apply, _deal_card, _players

import skatmind.simulation as simulation
from skatmind.api.v1.schema_validation import validate_input_document
from skatmind.compatible_search_world import build_compatible_search_world_space
from skatmind.euroskat_observation import EuroSkatObservation
from skatmind.event_context_contracts import CheckpointV1
from skatmind.event_context_projection import bind_recording_facts, prepare_event_context_v1
from skatmind.event_context_sources import (
    build_event_binding_v1,
    build_recording_facts_v1,
    validate_session_match_seats_v1,
)
from skatmind.game_declaration import GameDeclaration
from skatmind.hidden_card_inference import iter_compatible_hidden_worlds
from skatmind.input_loader import build_position_from_document
from skatmind.live_whole_game import live_rollout_view
from skatmind.match_analysis_contracts import MatchDecisionAnalysisOptionsV1
from skatmind.match_decision_analysis import execute_match_decision_analysis_v1
from skatmind.match_live_position import current_match_position
from skatmind.match_workspace_contracts import create_match_workspace_v1
from skatmind.match_workspace_persistence_codec import build_match_workspace_persistence_document_v1
from skatmind.observed_game_trace import ObservedPlayV1
from skatmind.session_checkpoint_review import export_session_checkpoint_review_request_v1
from skatmind.session_commands import (
    RecordSessionObservationCommandV4,
    RecordSessionPlayCommandV1,
    SetSessionDeclarationCommandV1,
    SetSessionDeclarerCommandV1,
)
from skatmind.session_decision_checkpoint import build_session_decision_checkpoint_v1
from skatmind.session_decision_observation import observe_session_decision_checkpoint_v1
from skatmind.session_persistence_codec import (
    build_session_persistence_document_v1,
    resume_session_document_v1,
)
from skatmind.session_position_export import export_session_position_analysis_request_v1
from skatmind.session_recorded_coverage import project_saved_session_coverage
from skatmind.session_transitions import create_session_state_v1

HAND = tuple("CA C10 CK CQ CJ C9 C8 C7 SJ S10".split())
EXPOSED = tuple("SA SK SQ S9 S8 S7 HA H10 HK HQ".split())
NULL = GameDeclaration("null", hand_game=True, bid_value=18)


def event(action, player, count=0, **extra):
    return EuroSkatObservation(action=action, player_id=player, play_count=count, **extra)


def observe(state, *events):
    for item in events:
        state = _apply(
            state,
            RecordSessionObservationCommandV4(expected_revision=state.revision, observation=item),
        )
    return state


def session(*, local="player-a", declarer="player-c", declaration=NULL, name="session-example"):
    state = create_session_state_v1(
        session_id=name, capture_mode="live", players=_players(), local_player_id=local
    )
    for card in HAND:
        state = _deal_card(state, destination="player_hand", card=card, player_id=local)
    state = _apply(
        state,
        SetSessionDeclarerCommandV1(expected_revision=state.revision, declarer_player_id=declarer),
    )
    return _apply(
        state,
        SetSessionDeclarationCommandV1(expected_revision=state.revision, declaration=declaration),
    )


def match(position, events, *, plays=(), declarer="player-c"):
    definition = _definition()
    game = _observed_game(
        definition,
        match_position=position,
        perspective_initial_hand=HAND,
        declaration=NULL,
        declarer_player_id=declarer,
        observations=events,
        plays=tuple(
            ObservedPlayV1(decision_index=i, player_id=p, card=c, decision_timecode=None)
            for i, (p, c) in enumerate(plays, 1)
        ),
    )
    return _set_game(create_match_workspace_v1(definition), game)


def assert_worlds(root, expected):
    validate_input_document(root)
    view = live_rollout_view(root)
    assert not view.declaration.ouvert and "game_continuation" not in root and not root["skat"]
    if expected is None:
        assert view.public_hand_constraints == ()
        return
    (constraint,) = view.public_hand_constraints
    assert constraint.player == view.declarer_player == "right"
    assert constraint.source == "observed_declarer_exposure"
    assert set(constraint.cards) == set(expected)
    space = build_compatible_search_world_space(view)
    draws = list(iter_compatible_hidden_worlds(space._assignment_problem, 12, random.Random(0)))
    assert len(draws) == 12
    assert all(set(world.right_hand) == set(expected) for world in draws)
    assert len({world.hypothetical_skat for world in draws}) > 1


def test_session_grand_exposure_constrains_current_worlds_without_rewriting_checkpoint():
    state = session(declaration=GameDeclaration("grand", hand_game=True, bid_value=24))
    state = observe(state, event("propose", "player-a"))
    before = export_session_position_analysis_request_v1(state, _options())
    checkpoint = build_session_decision_checkpoint_v1(state=state, position_export=before)
    assert_worlds(checkpoint.request.to_dict()["document"], None)
    state = observe(state, event("expose", "player-c", cards=EXPOSED))
    after = export_session_position_analysis_request_v1(state, _options())
    assert_worlds(after.request.to_dict()["document"], EXPOSED)
    after_checkpoint = build_session_decision_checkpoint_v1(state=state, position_export=after)
    for player, card in zip(("player-a", "player-b", "player-c"), ("CA", "DA", "SA"), strict=True):
        state = _apply(
            state,
            RecordSessionPlayCommandV1(
                expected_revision=state.revision, player_id=player, card=card
            ),
        )
    current = export_session_position_analysis_request_v1(state, _options())
    assert_worlds(current.request.to_dict()["document"], set(EXPOSED) - {"SA"})
    saved = build_session_persistence_document_v1(
        state, decision_checkpoints=[checkpoint, after_checkpoint]
    )
    resumed = resume_session_document_v1(saved)
    assert all(item.relationship == "ancestor" for item in resumed.checkpoint_lineage)
    assert_worlds(checkpoint.request.to_dict()["document"], None)


@pytest.mark.parametrize(
    "change", ["wrong_size", "duplicate", "other_owner", "type", "unknown", "ouvert"]
)
def test_observed_exposure_rejects_misbound_or_incomplete_knowledge(change):
    state = observe(
        session(declaration=GameDeclaration("grand", hand_game=True, bid_value=24)),
        event("expose", "player-c", cards=EXPOSED),
    )
    root = export_session_position_analysis_request_v1(state, _options()).request.to_dict()[
        "document"
    ]
    if change == "unknown":
        root["declarer_player"] = "unknown"
    elif change == "ouvert":
        root["game_declaration"]["ouvert"] = True
        root["public_declarer_cards"] = list(EXPOSED)
    else:
        substitute = {"wrong_size": (), "duplicate": ("SA",), "other_owner": ("CA",), "type": ({},)}
        root["exposed_declarer_cards"] = list((*EXPOSED[:-1], *substitute[change]))
    with pytest.raises(ValueError):
        build_position_from_document(root)


def test_match_null_current_and_review_use_exact_prefix_exposure(monkeypatch):
    plays = (("player-a", "CA"), ("player-b", "DA"), ("player-c", "SA"))
    proposal = event("propose", "player-b")
    expose = event("expose", "player-c", cards=EXPOSED)

    def current(events, plays=()):
        request, _legal = current_match_position(match(3, events, plays=plays), 3, samples=4)
        return request.to_dict()["document"]

    assert_worlds(current((proposal,)), None)
    assert_worlds(current((proposal, expose)), EXPOSED)
    remaining = set(EXPOSED) - {"SA"}
    assert_worlds(current((proposal, expose), plays), remaining)
    # Exposure only after trick one: do not backdate it into the first Decision.
    workspace = match(
        3,
        (proposal, event("expose", "player-c", count=3, cards=tuple(remaining))),
        plays=(*plays, ("player-a", "CK")),
    )
    sampled = []
    generate = simulation.generate_sampled_hidden_state

    def retain_sample(*args, **kwargs):
        world = generate(*args, **kwargs)
        sampled.append(set(world.right_hand))
        return world

    monkeypatch.setattr(simulation, "generate_sampled_hidden_state", retain_sample)
    for index, expected in ((1, None), (4, remaining)):
        sampled.clear()
        executed = execute_match_decision_analysis_v1(
            workspace,
            match_position=3,
            decision_index=index,
            options=MatchDecisionAnalysisOptionsV1(immediate_sample_count=4),
        )
        assert executed.status == "executed"
        result = executed.result.to_dict()["document"]
        constraints = result["information_policy_summary"].get("public_hand_constraints", [])
        if expected is None:
            assert constraints == []
        else:
            (constraint,) = constraints
            assert constraint["player"] == "right" and set(constraint["cards"]) == expected
            assert sampled and all(hand == expected for hand in sampled)


@pytest.mark.parametrize("difference", [None, "exposed_card", "actor", "response_history", "pair"])
def test_bound_match_two_and_session_one_compare_semantic_gift_evidence(difference):
    seats = _seat_order(_definition(), 2)
    mapping = dict(zip(("player-a", "player-b", "player-c"), seats, strict=True))
    local = next(p for p, mapped in mapping.items() if mapped == "player-a")
    declarer = local if difference is None else next(p for p in mapping if p != local)
    defenders = tuple(p for p in mapping if p != declarer)
    exposed = HAND if declarer == local else EXPOSED

    def history(actors, cards=exposed):
        giver, first, second = actors
        return (
            event("expose", giver, cards=cards),
            event("propose", first),
            event("accept", second, proposal=2),
        )

    actors = (declarer, *defenders)
    events = history(tuple(mapping[p] for p in actors))
    workspace = match(2, events, declarer=mapping[declarer])
    match_doc = build_match_workspace_persistence_document_v1(workspace)
    state = session(local=local, declarer=declarer)
    cards = (*EXPOSED[:-1], "H9") if difference == "exposed_card" else reversed(exposed)
    own = history(
        (declarer, *reversed(defenders)) if difference == "actor" else actors, tuple(cards)
    )
    if difference == "response_history":
        own = (
            event("propose", defenders[0]),
            event("decline", defenders[1], proposal=1),
            *own[:2],
            replace(own[2], proposal=4),
        )
    state = observe(state, *own)
    if difference == "pair":
        state = observe(state, event("original_skat", None, cards=("D7", "D8")))
    session_doc = build_session_persistence_document_v1(state)
    context = synthetic_context(match_doc, checkpoint=False)
    binding = build_event_binding_v1(session_doc, game_position=2, player_map=mapping)
    validate_session_match_seats_v1(context, session_doc, binding, match_doc)
    context = replace(context, bindings=(*context.bindings, binding))
    facts = tuple(
        build_recording_facts_v1(doc, through_position=2) for doc in (match_doc, session_doc)
    )
    assert facts[0].outcomes[1].settlement_score == facts[1].outcomes[0].settlement_score == 35
    row = bind_recording_facts(context, facts, through_position=2)[1]
    assert len(row.sources) == 2
    if difference:
        assert row.fact.status == "source_conflict"
    else:
        assert row.fact.status == "settled" and row.fact.settlement_score == 35
        checkpoint = CheckpointV1(
            through_position=1, personal_points=12, own_losses=0, provenance="Confirmed game one"
        )
        context = replace(context, checkpoints=(checkpoint,))
        target = dict(target=facts[0].source.source, game_position=3)
        combined = prepare_event_context_v1(context, facts, **target)
        alone = prepare_event_context_v1(
            replace(context, bindings=context.bindings[:1]), facts[:1], **target
        )
        assert combined.status == alone.status == "ready"
        assert combined.personal_points == alone.personal_points == 12 + 35 + 50
        assert combined.own_losses == alone.own_losses == 0
    equivalent = session(local=local, declarer=declarer, name="second-recording")
    second_doc = build_session_persistence_document_v1(observe(equivalent, *history(actors)))
    second_binding = build_event_binding_v1(second_doc, game_position=2, player_map=mapping)
    validate_session_match_seats_v1(context, second_doc, second_binding, match_doc)
    sessions = replace(context, bindings=(binding, second_binding))
    compared = bind_recording_facts(
        sessions, (facts[1], build_recording_facts_v1(second_doc)), through_position=2
    )[1]
    assert compared.fact.status == ("source_conflict" if difference else "settled")


def test_same_exposure_and_gift_at_different_play_boundaries_conflict():
    documents = []
    for boundary in (0, 1):
        state = session(name=f"recording-{boundary}")
        exposure = event("expose", "player-c", boundary, cards=EXPOSED)
        if boundary == 0:
            state = observe(state, exposure)
        state = _apply(
            state,
            RecordSessionPlayCommandV1(
                expected_revision=state.revision, player_id="player-a", card="CA"
            ),
        )
        if boundary == 1:
            state = observe(state, exposure)
        documents.append(
            build_session_persistence_document_v1(observe(state, event("give", "player-c", 1)))
        )
    bindings = tuple(build_event_binding_v1(document, game_position=2) for document in documents)
    template = synthetic_context(
        build_match_workspace_persistence_document_v1(create_match_workspace_v1(_definition())),
        checkpoint=False,
    )
    context = replace(template, bindings=bindings)
    facts = tuple(build_recording_facts_v1(document) for document in documents)
    assert all(fact.outcomes[0].settlement_score == -70 for fact in facts)
    assert (
        bind_recording_facts(context, facts, through_position=2)[1].fact.status == "source_conflict"
    )


@pytest.mark.parametrize("ending", ["accept", "give"])
@pytest.mark.parametrize("played", [False, True])
def test_checkpoint_gift_order_reaches_review_and_saved_coverage(ending, played):
    state = session()
    checkpoint = build_session_decision_checkpoint_v1(
        state=state, position_export=export_session_position_analysis_request_v1(state, _options())
    )
    for item in (
        event("expose", "player-c", cards=EXPOSED),
        event("propose", "player-a"),
        event("decline", "player-b", proposal=2),
    ):
        state = observe(state, item)
        assert (
            observe_session_decision_checkpoint_v1(state=state, checkpoint=checkpoint).status
            == "pending"
        )
    if played:
        state = _apply(
            state,
            RecordSessionPlayCommandV1(
                expected_revision=state.revision, player_id="player-a", card="CA"
            ),
        )
    play_revision = state.revision
    if ending == "accept":
        state = observe(
            state,
            event("propose", "player-a", int(played)),
            event("accept", "player-b", int(played), proposal=4),
        )
    else:
        state = observe(state, event("give", "player-c", int(played)))
    review = export_session_checkpoint_review_request_v1(state=state, checkpoint=checkpoint)
    observed = review.observation
    coverage = project_saved_session_coverage(
        build_session_persistence_document_v1(state, decision_checkpoints=[checkpoint])
    )
    if played:
        assert (observed.status, observed.actual_card, observed.observed_play_revision) == (
            "observed",
            "CA",
            play_revision,
        )
        assert review.status == "available" and len(coverage.decisions) == 1
    else:
        assert observed.status == "ended_without_play" and observed.actual_card is None
        assert observed.reason_codes == ("game_ended_before_local_play",)
        assert review.status == "unavailable" and review.request is None
        assert dict(coverage.unavailable)["ended_without_play"] == 1
        assert dict(coverage.unavailable)["pending"] == 0
