"""Recording facts, native Cent reconciliation and chronological Match inputs."""

from contextlib import contextmanager
from dataclasses import replace
from fractions import Fraction

import pytest
from event_context_fixtures import synthetic_context, synthetic_match
from test_accounting_web import game_form, open_form, start
from test_accounting_web import result as confirm_result
from test_auction_comparison import original
from test_automatic_match_learning_evidence import forbid_execution
from test_compact_declaration_web import declaration_form
from test_euroskat_completion_integration import event, observe
from test_event_context_web import native_submit
from test_frontend_language_switching import localized_server
from test_match_completion_navigation_web import open_workspace
from test_match_recording_recovery_web import follow
from test_match_result_only import enter
from test_match_workspace_contracts import _definition, _observed_game, _seat_order, _set_game
from test_null_recording_end import HAND, PLAYS, session_prefix
from test_session_recorded_review_web import Browser, Forms
from test_session_transitions import _apply, _deal_card, _players

import skatmind.simulation as simulation
from skatmind.accounting_state import ConfirmedGameV1
from skatmind.accounting_store import ACCOUNTING_FILENAME, append_accounting, load_accounting
from skatmind.api.v1 import session as api
from skatmind.app_web.session_frontend import rewind_guided_session_v1
from skatmind.auction_comparison import compare_auction
from skatmind.auction_decision import match_auction_decision
from skatmind.auction_money import recorded_table_score
from skatmind.automatic_auction_evidence import build_auction_candidate, decode_auction
from skatmind.automatic_learning_codec import canonical_json, decode_json
from skatmind.automatic_match_evidence import build_managed_match_source, decode_match_source
from skatmind.bidding import BidAction
from skatmind.event_context_contracts import CheckpointV1
from skatmind.event_context_projection import (
    OutcomeFactV1,
    bind_recording_facts,
    prepare_event_context_v1,
)
from skatmind.event_context_sources import build_event_binding_v1, build_recording_facts_v1
from skatmind.game_declaration import GameDeclaration
from skatmind.match_analysis_contracts import MatchDecisionAnalysisOptionsV1
from skatmind.match_bidding import edit_match_bidding
from skatmind.match_capture_game_updates import rebuild_match_capture_game_v1
from skatmind.match_decision_analysis import execute_match_decision_analysis_v1
from skatmind.match_decision_review_preparation import build_match_decision_review_preparation_v1
from skatmind.match_workspace_contracts import create_match_workspace_v1
from skatmind.match_workspace_persistence_codec import build_match_workspace_persistence_document_v1
from skatmind.observed_game_trace import ObservedPlayV1
from skatmind.recorded_completion import RecordingBoundary
from skatmind.session_commands import (
    RecordSessionPlayCommandV1,
    SetSessionDeclarationCommandV1,
    SetSessionDeclarerCommandV1,
)
from skatmind.session_persistence_codec import build_session_persistence_document_v1
from skatmind.session_transitions import create_session_state_v1

__all__ = ["localized_server"]


def cent_prefix(browser, bid="18"):
    page = start(browser, cent_tariff="1", forehand_name="Bea", middlehand_name="Chris",
                 rearhand_name="Alex", perspective_seat="rearhand")
    follow(browser, browser.submit(Forms(page).find("/sessions/cards"), cards=HAND))
    state = browser.server.app_context.managed_stateful.active_session.state
    chris = next(p.player_id for p in state.players if p.player_label == "Chris")
    browser.command("set_declarer", player_id=chris)
    browser.command("set_declaration", game_type="null", bid_value=bid, hand_game="false")
    for _, card in PLAYS[:8]:
        browser.command("record_play", card=card)
    return browser.page()


def first_game(*, grand=True, matadors=2, selected=None, **options):
    a, b, c = ("player-a", "player-b", "player-c")
    actor = b if grand else c
    definition = _definition(perspective_player_id=selected or actor)
    if grand:
        cards = ((b, "CJ"), (c, "SJ"))
        declaration = GameDeclaration("grand", bid_value=18, matadors=matadors)
        observations = (event("propose", c, 2), event("accept", a, 2, proposal=1))
    else:
        players = dict(alex=a, bea=b, chris=c)
        cards = tuple((players[p], card) for p, card in PLAYS)
        declaration = GameDeclaration("null", bid_value=18)
        observations = ()
    game = _observed_game(
        definition, declarer_player_id=actor, declaration=declaration,
        observations=observations, plays=tuple(
            ObservedPlayV1(decision_index=i, player_id=p, card=card, decision_timecode=None)
            for i, (p, card) in enumerate(cards, 1)
        ), **options,
    )
    return _set_game(create_match_workspace_v1(definition), game)


def first_fact(workspace):
    document = build_match_workspace_persistence_document_v1(workspace)
    return build_recording_facts_v1(document, through_position=1).outcomes[0]


def next_bid(workspace):
    definition = workspace.match_definition
    actor = definition.perspective_player_id
    fore, middle, rear = _seat_order(definition, 2)
    actions = {
        fore: (BidAction(middle, "bid", 18), BidAction(fore, "pass")),
        middle: (BidAction(middle, "pass"),),
        rear: (BidAction(middle, "pass"), BidAction(rear, "pass")),
    }[actor]
    workspace = _set_game(workspace, _observed_game(
        definition, match_position=2, perspective_initial_hand=original().starting_hand))
    for i, action in enumerate(actions):
        workspace = edit_match_bidding(
            workspace, 2, i, action, expected_revision=workspace.revision).workspace
    doc = build_match_workspace_persistence_document_v1(workspace)
    decision = match_auction_decision(
        workspace, doc.content_fingerprint, 2, original().settings, index=len(actions) - 1)
    assert decision.actual == "pass"
    return doc, decision


def test_cent_loss_rejects_win_without_writes(localized_server):
    browser = Browser(localized_server)
    app = localized_server.app_context
    page = cent_prefix(browser)
    previous = game_form(page, 1)
    browser.command("record_play", card="HK")
    page = browser.page()
    assert "<strong>-46</strong>" in page
    journal = app.managed_home.root / ACCOUNTING_FILENAME
    recording = app.managed_stateful.active_session.path
    before = journal.read_bytes(), recording.read_bytes()
    assert native_submit(browser, previous, game_status="won", game_value="23")[0] == 409
    current = next(f for f in Forms(page).forms if f["action"] == "/sessions/accounting/open")
    previous["values"]["accounting_selection"] = current["values"]["accounting_selection"]
    for status, value in (("won", "23"), ("passed", ""), ("lost", "46")):
        assert native_submit(browser, previous, game_status=status, game_value=value)[0] == 400
    assert (journal.read_bytes(), recording.read_bytes()) == before
    active = app.managed_stateful.active_session
    assert rewind_guided_session_v1(active, target_revision=active.state.revision - 1
                                   ).status == "applied"
    assert game_form(browser.page(), 1)
    browser.command("record_play", card="HK")
    follow(browser, native_submit(browser, open_form(browser.page(), 2)))
    row, = load_accounting(app.managed_home.root).round_heads
    status, transfers, origin = row.game(1)
    assert (status, origin) == ("settled", "derived")
    assert [r.gross.value for r in transfers] == [Fraction(n, 100) for n in (46, -92, 46)]
    assert transfers[1].fee.value == 0 and not row.confirmations


def test_previously_confirmed_win_reconciles_after_recording_and_restart(tmp_path, monkeypatch):
    server = contextmanager(localized_server.__wrapped__)
    with server(tmp_path) as first:
        browser = Browser(first)
        form = game_form(cent_prefix(browser), 1)
        follow(browser, native_submit(browser, form, game_status="won", game_value="23"))
        browser.command("record_play", card="HK")
        path = first.app_context.managed_stateful.active_session.path
        root = first.app_context.managed_home.root
        original_bytes, journal = path.read_bytes(), load_accounting(root)
        assert journal.round_heads[0].confirmations[0].settlement == 23
    with server(tmp_path) as second:
        calls = forbid_execution(monkeypatch)
        browser = Browser(second)
        page = follow(browser, browser.submit(Forms(browser.page("/cent")).find("/cent/resume")))
        assert "Conflicting outcomes" in page and load_accounting(root) == journal
        form = game_form(page, 1)
        assert browser.submit(form)[0] == 400
        assert load_accounting(root) == journal
        page = follow(browser, native_submit(browser, form, game_status="derived"))
        assert open_form(page, 2)
        updated = load_accounting(root)
        assert updated.rounds[:-1] == journal.rounds
        assert updated.round_heads[0].recording_fact(1).settlement_score == -46
        assert browser.submit(form)[0] == 409
        assert path.read_bytes() == original_bytes and calls == []


def test_finished_round_requires_current_reconciliation_before_next(localized_server):
    browser = Browser(localized_server)
    home = localized_server.app_context.managed_home.root
    lifecycle = "/sessions/accounting/lifecycle"
    continuation = "/sessions/accounting/next"

    def durable():
        return {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}

    # Finish with an incomplete trace, then record the decisive ninth card.
    # Like an old finished journal, the saved head still has won +23.
    page = follow(browser, native_submit(browser, game_form(cent_prefix(browser), 1),
                                        game_status="won", game_value="23"))
    for number in (2, 3):
        page = follow(browser, native_submit(browser, open_form(page, number)))
        page = confirm_result(browser, page, number)
    page = follow(browser, native_submit(browser, Forms(page).find(lifecycle)))
    assert Forms(page).find(continuation)
    follow(browser, browser.submit(Forms(browser.page("/cent")).find("/cent/resume")))
    stale = Forms(browser.page()).find(continuation)
    browser.command("record_play", card="HK")
    history = load_accounting(home).rounds
    assert history[-1].status == "finished" and history[-1].confirmations[0].settlement == 23
    saved = durable()
    page = browser.page()
    assert "Conflicting outcomes" in page
    reopen = Forms(page).find(lifecycle)
    fields = {k: reopen["values"][k] for k in ("managed_handle", "accounting_selection")}
    assert browser.submit(stale)[0] == 409 and durable() == saved
    assert browser.request("POST", continuation, fields)[0] == 400
    assert continuation not in page and durable() == saved

    page = follow(browser, native_submit(browser, reopen))
    page = follow(browser, native_submit(browser, game_form(page, 1), game_status="derived"))
    page = follow(browser, native_submit(browser, Forms(page).find(lifecycle)))
    current = Forms(page).find(continuation)
    follow(browser, native_submit(browser, current))
    journal = load_accounting(home)
    assert journal.rounds[:len(history)] == history
    parent, child = journal.round_heads
    assert parent.status == "finished" and parent.recording_fact(1).settlement_score == -46
    assert parent.confirmations == history[-1].confirmations[1:]
    assert child.previous_round_id == parent.identity
    saved = durable()
    assert browser.submit(current)[0] == 409 and durable() == saved


@pytest.mark.parametrize("bid", ["", "24"])
def test_unpriced_loss_can_only_be_priced_as_a_loss_and_survives_restart(tmp_path, bid):
    server = contextmanager(localized_server.__wrapped__)
    with server(tmp_path) as first:
        browser = Browser(first)
        cent_prefix(browser, bid)
        browser.command("record_play", card="HK")
        form = game_form(browser.page(), 1)
        assert form["values"]["game_status"] == "lost"
        home = first.app_context.managed_home.root
        path = first.app_context.managed_stateful.active_session.path
        before = (home / ACCOUNTING_FILENAME).read_bytes(), path.read_bytes()
        for values in (dict(game_status="won"), dict(game_status="passed"),
                       dict(game_status="lost", declarer="1")):
            assert browser.submit(form, game_value="23", **values)[0] == 400
        assert ((home / ACCOUNTING_FILENAME).read_bytes(), path.read_bytes()) == before
        follow(browser, native_submit(browser, form, game_status="lost", game_value="29"))
    with server(tmp_path) as second:
        browser = Browser(second)
        page = follow(browser, browser.submit(Forms(browser.page("/cent")).find("/cent/resume")))
        assert open_form(page, 2)
        row, = load_accounting(home).round_heads
        fact = row.recording_fact(1)
        assert fact.outcome == "declarer_loss" and fact.settlement_score is None
        assert row.game(1)[1][1].gross.value == Fraction(-116, 100)
        assert path.read_bytes() == before[1]
        with pytest.raises(ValueError):
            OutcomeFactV1.from_dict({**fact.to_dict(), "version": 1})
        with pytest.raises(ValueError):
            OutcomeFactV1.from_dict({**fact.to_dict(), "outcome": "declarer_win"})
        for player, amount in ((fact.declarer_id, 23), (row.context.participant_ids[0], -46)):
            wrong = ConfirmedGameV1(position=1, status="settled", declarer_id=player,
                                    settlement=amount, provenance="Earlier result")
            assert replace(row, confirmations=(wrong,)).game(1)[0] == "source_conflict"
            with pytest.raises(ValueError, match="contradicts recording"):
                append_accounting(load_accounting(home), replace(row, confirmations=(wrong,)))
        # A declaration conflict, unlike an unpriced loss, admits no manual amount.
        conflict = first_fact(first_game())
        blocked = replace(row, recordings=(replace(row.recordings[0], outcomes=(conflict,)),))
        assert blocked.game(1) == ("source_conflict", None, "conflict")
        with pytest.raises(ValueError, match="contradicts recording"):
            append_accounting(load_accounting(home), replace(blocked, confirmations=(
                replace(row.confirmations[0], settlement=-46),)))


@pytest.mark.parametrize("count, score", [(2, None), (1, 96), (None, 96)])
def test_gift_settlement_and_prior_score(count, score):
    workspace = first_game(matadors=count)
    fact = first_fact(workspace)
    assert fact.settlement_score == score
    assert fact.status == ("source_conflict" if score is None else "settled")
    assert recorded_table_score(workspace, 2) == (None if score is None else (146, 0, 35))
    assert next_bid(workspace)[1].table_score == (None if score is None else (146, 0, 35))


@pytest.mark.parametrize("selected, expected", [
    ("player-c", (-96, 1, 35)), ("player-a", (40, 0, 35)), ("player-b", (40, 0, 35)),
])
def test_next_bid_includes_rule_ended_null_once(selected, expected):
    workspace = first_game(grand=False, selected=selected)
    assert next_bid(workspace)[1].table_score == expected
    assert first_fact(workspace).settlement_score == -46


def amend(workspace, **changes):
    game = rebuild_match_capture_game_v1(workspace, workspace.slots[0].observed_game, **changes)
    return _set_game(workspace, game)


def capacity_gift():
    hand = "CJ CA C10 CK CQ C9 C8 C7 SA S10".split()
    workspace = first_game(matadors=4, perspective_initial_hand=hand)
    first, second = workspace.slots[0].observed_game.plays
    return amend(workspace, plays=(first, replace(second, card="D7")))


def test_gift_needs_room_for_the_remaining_jacks(localized_server):
    workspace = capacity_gift()
    _, page = open_workspace(localized_server, workspace)
    active = localized_server.app_context.managed_stateful.active_match
    game = active.workspace.slots[0].observed_game
    assert game == workspace.slots[0].observed_game
    assert [p.card for p in game.plays] == ["CJ", "D7"]
    assert game.gift_ending and game.declaration.matadors == 4
    outcome = RecordingBoundary.match(game, None).result()
    assert outcome.winner == "declarer"
    assert outcome.score is None and first_fact(workspace).status == "source_conflict"
    assert recorded_table_score(workspace, 2) is None
    assert next_bid(workspace)[1].table_score is None
    assert "Matadors conflict" in page and "<strong>+168</strong>" not in page
    assert declaration_form(page, "match-declaration")["values"]["matadors"] == "4"
    for count, score in ((1, 96), (2, 120), (3, 144), (None, None)):
        candidate = amend(workspace, declaration=replace(game.declaration, matadors=count))
        fact = first_fact(candidate)
        assert fact.status == ("unsettled" if count is None else "settled")
        assert fact.settlement_score == score


@pytest.mark.parametrize("kind", ["grand", "clubs"])
@pytest.mark.parametrize("without", [False, True])
def test_matador_run_fits_only_if_its_side_has_capacity(kind, without):
    game = capacity_gift().slots[0].observed_game
    # CJ is already counted. Three further jacks must fit on the same side.
    cards = tuple("CJ SA S10 SK SQ S9 S8 S7 HA H10".split())
    other = (("player-a", tuple("HK HQ H9 H8 H7 DA D10 DK".split())),) if without else ()
    owner = "player-c" if without else "player-b"
    decl = GameDeclaration(kind, matadors=4, bid_value=18)
    boundary = replace(RecordingBoundary.match(game, None), declaration=decl, plays=(),
                       initial_hands=((owner, cards), *other))
    assert boundary.matador_conflict
    fits = replace(boundary, initial_hands=((owner, cards[:-1]), *other))
    assert not fits.matador_conflict
    # Even a shorter run needs the first opposite trump on the other side.
    side = "player-b" if without else "player-c"
    opposing = ((side, (*cards[1:], "HK")),)
    if not without:
        opposing += (("player-a", tuple("HQ H9 H8 H7 DA D10 DK DQ D9 D8".split())),)
    stop = replace(boundary, declaration=replace(decl, matadors=1),
                   initial_hands=((owner, ("CJ",)), *opposing),
                   skat=("HQ", "H9") if without else ())
    assert stop.matador_conflict


@pytest.mark.parametrize("bid", [None, 24])
def test_unpriced_loss_blocks_contradictory_mapped_result(bid):
    decl = GameDeclaration("null", bid_value=bid)
    match = amend(first_game(grand=False, selected="player-a"), declaration=decl)
    fact = first_fact(match)
    assert fact.status == "unsettled" and fact.outcome == "declarer_loss"
    assert next_bid(match)[1].table_score is None
    state = session_prefix(9)
    record = next(r for r in state.command_log if r.command.kind == "set_declaration")
    corrected = api.correct_session_command(state, api.SessionCommandCorrectionV1(
        expected_revision=state.revision, target_revision=record.revision,
        replacement_command=replace(record.command, declaration=decl))).value
    assert corrected.status == "applied" and len(corrected.replayed_suffix_records) == 9
    session = build_session_persistence_document_v1(corrected.state)
    binding = build_event_binding_v1(session, game_position=1, player_map={
        "bea": "player-b", "chris": "player-c", "alex": "player-a"})
    unpriced = build_recording_facts_v1(session)
    for result, amount in (("won", 23), ("lost", -46)):
        reported = enter(create_match_workspace_v1(match.match_definition),
                         1, "player-c", result, amount).workspace
        other = build_match_workspace_persistence_document_v1(reported)
        context = synthetic_context(other, checkpoint=False)
        context = replace(context, bindings=(*context.bindings, binding))
        source = build_recording_facts_v1(other)
        row, = bind_recording_facts(context, (source, unpriced), through_position=1)
        assert row.fact.status == ("source_conflict" if result == "won" else "settled")


def test_proven_conflict_survives_binding_and_covering_checkpoint():
    doc = build_match_workspace_persistence_document_v1(first_game(selected="player-a"))
    context = synthetic_context(doc, checkpoint=False)
    facts = build_recording_facts_v1(doc)
    checkpoint = CheckpointV1(through_position=1, personal_points=170, own_losses=0,
                              provenance="Earlier manual total")
    prepared = prepare_event_context_v1(replace(context, checkpoints=(checkpoint,)), (facts,),
                                       target=facts.source.source, game_position=2)
    assert prepared.status == "conflict" and prepared.basis[0].contribution(context) is None
    assert prepare_event_context_v1(context, (facts,), target=facts.source.source,
                                    game_position=1).status == "ready"
    # Even a price from a second source with compatible signatures cannot repair
    # a contradicted declaration. Use a distinct explicitly mapped Session.
    a, b, c = ("player-a", "player-b", "player-c")
    state = create_session_state_v1(session_id="other", capture_mode="live",
                                    players=_players(), local_player_id=c)
    for card in "SA CA C10 CK CQ C9 C8 C7 DA D10".split():
        state = _deal_card(state, destination="player_hand", card=card, player_id=c)
    state = _apply(state, SetSessionDeclarerCommandV1(
        expected_revision=state.revision, declarer_player_id=a))
    state = _apply(state, SetSessionDeclarationCommandV1(
        expected_revision=state.revision, declaration=GameDeclaration("grand", bid_value=18)))
    for actor, card in ((a, "CJ"), (b, "SJ")):
        state = _apply(state, RecordSessionPlayCommandV1(
            expected_revision=state.revision, player_id=actor, card=card))
    state = observe(state, event("propose", b, 2), event("accept", c, 2, proposal=1))
    session = build_session_persistence_document_v1(state)
    binding = build_event_binding_v1(session, game_position=1, player_map={
        a: b, b: c, c: a})
    context = replace(context, bindings=(*context.bindings, binding))
    offered = build_recording_facts_v1(session)
    assert offered.outcomes[0].settlement_score == 96
    for order in ((facts, offered), (offered, facts)):
        row, = bind_recording_facts(context, order, through_position=1)
        assert row.fact.status == "source_conflict"


def test_gift_correction_is_explicit_stale_safe_and_preserves_play(localized_server):
    browser, page = open_workspace(localized_server, first_game())
    active = localized_server.app_context.managed_stateful.active_match
    previous = active.workspace.slots[0].observed_game
    assert "Matadors conflict" in page and "<strong>+120</strong>" not in page
    form = declaration_form(page, "match-declaration")
    assert form["values"]["matadors"] == "2"
    page = follow(browser, browser.submit(form, matadors="1"))
    saved = active.path.read_bytes()
    assert "<strong>+96</strong>" in page and "Matadors conflict" not in page
    assert browser.submit(form, matadors="2")[0] == 409
    assert active.path.read_bytes() == saved
    actual = active.workspace.slots[0].observed_game
    assert actual.plays == previous.plays and actual.observations == previous.observations
    assert next_bid(active.workspace)[1].table_score == (146, 0, 35)


@pytest.mark.parametrize("kind", ["grand", "clubs"])
@pytest.mark.parametrize("without", [False, True])
def test_later_proof_uses_actors_not_winner(kind, without):
    game = first_game().slots[0].observed_game
    original_cards = ("SJ", "CJ") if without else ("CJ", "SJ")
    boundary = replace(RecordingBoundary.match(game, None),
        declaration=GameDeclaration(kind, bid_value=18, matadors=2),
        plays=tuple(zip(("player-b", "player-c"), original_cards, strict=True)))
    assert boundary.matador_conflict and boundary.result().score is None
    assert boundary.result().winner == "declarer" and boundary.declaration.matadors == 2
    unknown = replace(boundary, plays=boundary.plays[1:])
    assert not unknown.matador_conflict and unknown.result().score is not None
    for evidence in (dict(skat=(original_cards[0], "D7")),
                     dict(discards=(original_cards[0], "D7")),
                     dict(known_remaining=(original_cards[0],)),
                     dict(initial_hands=(("player-b", (original_cards[0],)),))):
        proven = replace(unknown, **evidence)
        assert proven.matador_conflict and proven.result().score is None


def test_complete_trace_conflict_is_not_an_unpriced_confirmation():
    workspace = synthetic_match(settled_position=1).workspace
    decl = workspace.slots[0].observed_game.declaration
    wrong = amend(workspace, declaration=replace(decl, matadors=2))
    assert first_fact(workspace).status == "settled"
    assert first_fact(wrong).status == "source_conflict"
    assert recorded_table_score(wrong, 2) is None


@pytest.mark.parametrize("kind", ["grand", "clubs"])
def test_known_top_pair_rules_out_one_without_proving_the_exact_count(kind):
    workspace = first_game()
    game = workspace.slots[0].observed_game
    workspace = amend(workspace, declaration=GameDeclaration(kind, matadors=1, bid_value=18),
                      plays=(game.plays[0], replace(game.plays[1], card="DJ")),
                      original_skat=("SJ", "D8"))
    assert first_fact(workspace).status == "source_conflict"
    # HJ is unknown. Either two or three fits; a blank cannot be filled.
    for count, status in ((None, "unsettled"), (2, "settled"), (3, "settled")):
        decl = GameDeclaration(kind, matadors=count, bid_value=18)
        candidate = amend(workspace, declaration=decl)
        assert first_fact(candidate).status == status


def test_suit_complete_ownership_proves_the_first_missing_trump_only_at_twelve():
    cards = "CJ SJ HJ DJ CA C10 CK CQ C9 C8".split()
    game = first_game().slots[0].observed_game
    boundary = replace(RecordingBoundary.match(game, None), plays=(),
        initial_hands=(("player-b", tuple(cards)),),
        declaration=GameDeclaration("clubs", matadors=11, bid_value=18))
    assert not boundary.matador_conflict
    proven = replace(boundary, skat=("D7", "D8"))
    assert proven.matador_conflict and proven.result().score is None
    correct = replace(proven, declaration=replace(proven.declaration, matadors=10))
    inferred = replace(proven, declaration=replace(proven.declaration, matadors=None))
    assert correct.result().score == inferred.result().score == 156


@pytest.mark.parametrize("name", ["original_skat", "final_discards", "expose"])
def test_late_ownership_changes_only_completion(name, monkeypatch):
    workspace = first_game(selected="player-c")
    game = workspace.slots[0].observed_game
    plays = (replace(game.plays[0], card="H7"), game.plays[1])
    workspace = amend(workspace, plays=plays,
                      perspective_initial_hand="SJ SA S10 SK SQ S9 S8 S7 DA D10".split())
    assert first_fact(workspace).settlement_score == 120
    before = build_match_decision_review_preparation_v1(workspace, match_position=1)
    assert before.snapshots
    if name == "expose":
        expose = event(name, "player-b", 2, cards=tuple("CJ CA C10 CK CQ C9 C8 C7 DK".split()))
        events = (expose, game.observations[0], replace(game.observations[1], proposal=2))
        after = amend(workspace, observations=events)
    else:
        cards = ("CJ", "D7")
        key = "discarded_cards" if name == "final_discards" else name
        events = (*game.observations, event(name, None, 2, cards=cards))
        after = amend(workspace, observations=events, **{key: cards})
    assert first_fact(after).status == "source_conflict"
    assert build_match_decision_review_preparation_v1(after, match_position=1) == before

    draws = []
    generate = simulation.generate_sampled_hidden_state

    def sample(*args, **kwargs):
        state = generate(*args, **kwargs)
        draws.append(state)
        return state

    def execute(source):
        draws.clear()
        analysis = execute_match_decision_analysis_v1(
            source, match_position=1, decision_index=2,
            options=MatchDecisionAnalysisOptionsV1(immediate_sample_count=4))
        assert analysis.status == "executed" and draws
        result = analysis.result.to_dict()
        assert result["document"].pop("input_file") == (
            f"match:match-160:workspace:{source.revision}:position:1:decision:2")
        return analysis.request.to_dict(), result, tuple(draws)

    monkeypatch.setattr(simulation, "generate_sampled_hidden_state", sample)
    assert execute(after) == execute(workspace)


@pytest.mark.parametrize("case, old_score, old_versions", [
    ("membership", (170, 0, 35), (2,)), ("null", None, (2,)), ("capacity", (218, 0, 35), (2, 3)),
])
def test_archived_auction_reconstructs_only_its_exact_old_score(case, old_score, old_versions):
    workspace = capacity_gift() if case == "capacity" else first_game(grand=case != "null")
    doc, decision = next_bid(workspace)
    obj, record, _ = build_managed_match_source(doc)
    source = decode_match_source(obj, record)
    for score in (old_score, decision.table_score):
        comparison = compare_auction(replace(decision, table_score=score))
        candidate = build_auction_candidate(obj, record, comparison)
        current = candidate.objects[-1]
        assert current.codec_version == 5
        data = decode_json(current.payload)
        legacy = canonical_json({k: data[k] for k in ("request", "result")})
        for codec in (2, 3, 4):
            envelope = replace(current, codec_version=codec, payload=legacy)
            entry = replace(candidate.evidence, envelope=envelope.reference)
            if (codec in old_versions) == (score == old_score):
                assert decode_auction(envelope, entry, source).comparison == comparison
            else:
                with pytest.raises(ValueError, match="archived request"):
                    decode_auction(envelope, entry, source)
