from dataclasses import replace
from fractions import Fraction

import pytest
from test_pickup_comparison import decision as pickup_fixture

from skatmind.auction_comparison import compare_auction
from skatmind.auction_decision import LIST_POINTS, AuctionDecision
from skatmind.bidding import BID_VALUES, BidAction
from skatmind.live_cent import LiveCentTerms


def original(**changes):
    p = pickup_fixture()
    return replace(
        AuctionDecision(
            source_id=p.source_id,
            source_revision=1,
            source_fingerprint=p.source_fingerprint,
            game_id=p.game_id,
            position=None,
            actor=p.actor,
            seats=p.seats,
            starting_hand=p.starting_hand,
            prefix=(),
            phase="bidding",
            settings=replace(p.settings, requested_worlds=4),
            objective=p.objective,
        ),
        **changes,
    )


def test_common_deals_and_defense_are_reproducible_without_actual_action():
    d = original()
    result = compare_auction(d)
    assert result.status == "complete" and result.common_samples == 4
    assert len(result.rows) == 1 + len(BID_VALUES)
    passed = result.rows[-1]
    assert passed.action == "pass" and passed.defended and passed.expected != 0
    assert result.rows == compare_auction(replace(d, actual="bid:264")).rows
    assert result.transitions < len(result.rows) * 30 * result.common_samples // 2
    assert result.best == tuple(
        r.action for r in result.ranked if r.expected == result.ranked[0].expected
    )


def test_hold_or_pass_on_changed_prefix_and_forehand_unbid():
    d = original(actor="A", prefix=(BidAction("B", "bid", 40),))
    assert d.actions == ("hold:40", "pass")
    assert compare_auction(d).status == "complete"
    d = replace(d, prefix=(BidAction("B", "pass"), BidAction("C", "pass")))
    result = compare_auction(d)
    assert d.actions == ("take", "pass") and result.rows[1].passed_out == 4
    assert result.rows[1].expected == 0


@pytest.mark.parametrize(("bid", "count"), [(18, 23), (36, 22), (60, 21)])
def test_hand_announcements_and_pickup_on_common_outer_deal(bid, count):
    d = original(
        prefix=(BidAction("B", "bid", bid), BidAction("A", "pass"), BidAction("C", "pass")),
        phase="before_pickup",
    )
    result = compare_auction(d)
    assert result.status == "complete" and len(result.rows) == count
    assert [r.action for r in result.rows] == list(d.actions)
    assert len(d.actions) + len(d.unsupported) == 23


def test_missing_money_and_interrupted_work_never_rank():
    from skatmind.app_web.auction_rendering import _live_bid_result
    from skatmind.app_web.stateful_localization import text

    d = original()
    assert not compare_auction(d, cancelled=lambda: True).best
    limited = compare_auction(replace(d, settings=replace(d.settings, max_card_transitions=20)))
    assert limited.status == "transition_budget_exhausted" and not limited.rows
    money = compare_auction(replace(d, position=5, objective="tournament_net"))
    assert money.status == "field_facts_missing" and not money.rows
    assert tuple(r.action for r in money.conditional_rows) == d.actions
    cent = compare_auction(
        replace(
            d,
            cent=LiveCentTerms(("B", "C", "A"), "1", False),
            terms_identity=("round", 2, "c" * 64, 2),
            objective="personal_net",
        )
    )
    assert cent.status == "complete" and cent.money_basis == "gross"
    assert "local_fees_unknown" in cent.net_gaps
    assert tuple(r.action for r in cent.rows) == d.actions
    stopped = compare_auction(replace(cent.decision, settings=replace(
        cent.decision.settings, max_card_transitions=20)))
    assert stopped.status == "transition_budget_exhausted" and not stopped.rows
    assert stopped.money_basis is None and not stopped.net_gaps
    summary, comparison = _live_bid_result("en", stopped)
    assert text("en", "rollout.reason.transition_budget_exhausted") in summary
    assert "0/4 common deals" in summary and "bid-recommendation" not in summary and not comparison
    summary, comparison = _live_bid_result("en", cent)
    assert text("en", "bidding.gross") in summary and text("en", "bidding.gross") in comparison
    assert text("en", "accounting.local_fees_unknown") in summary


def test_cent_gap_on_one_alternative_switches_even_known_net_rows_to_gross(monkeypatch):
    from skatmind import auction_comparison
    from skatmind.app_web.auction_rendering import render_auction
    from skatmind.tournament_money_valuation import ListGame

    d = original(actor="A", prefix=(BidAction("B", "bid", 40),), objective="personal_net",
                 cent=LiveCentTerms(("A", "B", "C"), "1", True),
                 terms_identity=("round", 2, "c" * 64, 2))
    # Holding wins as declarer (a known individual fee); passing wins as defender.
    games = {"hold:40": ListGame("A", 48), "pass": ListGame("B", -96)}
    monkeypatch.setattr(auction_comparison, "_common_deal", lambda *_args: games)
    result = compare_auction(d)
    assert result.common_samples == 4 and result.money_basis == "gross"
    assert result.net_gaps == ("defender_fee_allocation",) and result.best == d.actions
    assert [r.expected for r in result.rows] == [Fraction("0.96")] * 2
    page = render_auction("en", result, "Game")
    assert "Hold 40" in page and "From the ten cards alone" in page
    assert "Provisional game plan" not in page

    unbid = replace(d, prefix=(BidAction("B", "pass"), BidAction("C", "pass")))
    games = {"take": ListGame("A", 48), "pass": ListGame(None, None)}
    result = compare_auction(unbid)
    assert result.money_basis == "gross" and result.net_gaps == ("passed_posting_unknown",)
    assert result.rows[1].passed_out == 4 and result.rows[1].expected == 0


def test_cent_alternatives_use_actual_transfers_when_all_fees_are_established():
    from skatmind.app_web.auction_rendering import _live_bid_result

    d = original(actor="C", starting_hand=("S8", "SK", "C8", "D7", "D9", "DQ", "S9", "CQ",
                                           "S7", "D8"),
                 prefix=(BidAction("B", "bid", 18), BidAction("A", "pass")),
                 objective="personal_net", cent=LiveCentTerms(("C", "A", "B"), "1", True),
                 terms_identity=("round", 2, "c" * 64, 2))
    result = compare_auction(replace(d, settings=replace(d.settings, random_seed=0)))
    assert result.money_basis == "net" and not result.net_gaps
    bid, passed = result.rows[0], result.rows[-1]
    assert result.common_samples == 4 and (bid.action, passed.action) == ("bid:20", "pass")
    assert (bid.expected, passed.expected, passed.defended) == (
        Fraction(-13, 10), Fraction(-73, 200), 4)
    summary, comparison = _live_bid_result("en", result)
    assert "4/4 common deals" in summary and "Personal net (mean EUR)" in comparison
    assert "Before fees" not in comparison and "downside" not in comparison


@pytest.mark.parametrize("seats", [("A", "B", "C"), ("C", "A", "B"), ("B", "C", "A")])
def test_list_points_on_common_deals_order_risk_separately_from_mean(monkeypatch, seats):
    from skatmind import auction_comparison
    from skatmind.app_web.auction_rendering import render_auction
    from skatmind.tournament_money_valuation import ListGame

    left, actor, right = seats
    risky = [ListGame(actor, 132), ListGame(actor, -48)] * 2
    defensive = [ListGame(left, -96), ListGame(right, 60), ListGame(right, -36),
                 ListGame(None, None)]
    d = original(seats=seats, actor=actor, objective=LIST_POINTS, position=35)

    def run(position, score):
        games = iter(zip(risky, defensive, strict=True))

        def deal(_decision, actions, *_args):
            bid, defense = next(games)
            return {a: defense if a in ("bid:18", "pass") else bid for a in actions}

        monkeypatch.setattr(auction_comparison, "_common_deal", deal)
        context = None if score is None else (score, 0, 37 - position)
        return compare_auction(replace(d, position=position, table_score=context))

    low, high = run(35, 784), run(35, 1380)
    for result, score in ((low, 784), (high, 1380)):
        safe, bid, *_, passed = result.rows
        assert passed.defended == 3 and passed.passed_out == 1
        assert passed.expected == safe.preference == 20
        assert passed.expected_downside == 0
        assert bid.expected == 42 and bid.expected_downside == 49
        assert bid.preference == 42 - Fraction(score, 1100 + score) * Fraction(35, 36) * 49
        assert result.status == "complete" and result.common_samples == 4
    assert low.best == d.actions[1:-1] and high.best == ("bid:18", "pass")
    assert run(1, 1380).best == low.best
    assert run(35, -72).rows[1].preference == 42
    for locale, expected in (("en", "expected personal list points"),
                             ("de", "eigene Listenpunkte")):
        page = render_auction(locale, high, "35")
        assert expected in page and "1380" in page and "1100" in page and "EUR" not in page
        assert ": 18." in page and ": 264." not in page
        assert "(42)" in page and "(49 " in page
    unknown = run(35, None)
    assert unknown.decision.downside_weight is None and unknown.rows[1].preference == 42
    assert "this game alone" in render_auction("en", unknown, "35")


def test_match_hand_cutoff_survives_restart_without_backfilling_unknown_bids():
    from test_match_workspace_contracts import _definition, _observed_game, _seat_order, _set_game

    from skatmind.auction_decision import match_auction_decision
    from skatmind.game_declaration import GameDeclaration
    from skatmind.match_bidding import edit_match_bidding
    from skatmind.match_capture_game_updates import rebuild_match_capture_game_v1
    from skatmind.match_workspace_contracts import create_match_workspace_v1
    from skatmind.match_workspace_persistence_codec import (
        build_match_workspace_persistence_document_v1,
        resume_match_workspace_document_v1,
    )

    definition = _definition()
    a, b, c = _seat_order(definition, 1)
    actor = definition.perspective_player_id
    events = {a: (BidAction(b, "pass"), BidAction(c, "pass"), BidAction(a, "take")),
              b: (BidAction(b, "bid", 18), BidAction(a, "pass"), BidAction(c, "pass")),
              c: (BidAction(b, "pass"), BidAction(c, "bid", 18), BidAction(a, "pass"))}[actor]
    game = _observed_game(definition)
    w = _set_game(create_match_workspace_v1(definition), game)
    for i, action in enumerate(events):
        w = edit_match_bidding(w, 1, i, action, expected_revision=w.revision).workspace
    game = rebuild_match_capture_game_v1(w, game, perspective_initial_hand=original().starting_hand)
    w = _set_game(w, game)
    w = _set_game(w, rebuild_match_capture_game_v1(w, game, declarer_player_id=actor,
        declaration=GameDeclaration("grand", hand_game=True, bid_value=18)))
    doc = build_match_workspace_persistence_document_v1(w)
    restored = resume_match_workspace_document_v1(doc.to_dict()).document
    assert restored == doc and w.slots[0].match_workspace_slot_version == 4
    settings = original().settings
    i = next(i for i, action in enumerate(events) if action.player_id == actor)
    bid = match_auction_decision(w, doc.content_fingerprint, 1, settings, index=i)
    assert bid == "missing_hand"
    obs = match_auction_decision(w, doc.content_fingerprint, 1, settings, index=len(events))
    assert obs.actual == "hand:grand:plain" and obs.starting_hand == original().starting_hand
    result = compare_auction(obs)
    assert obs.objective == LIST_POINTS and result.status == "complete" and result.best
    assert tuple(r.action for r in result.rows) == obs.actions and "pickup" in obs.actions
    limited = compare_auction(replace(obs, settings=replace(settings, max_card_transitions=20)))
    assert limited.status == "transition_budget_exhausted" and not limited.ranked
    assert compare_auction(obs, cancelled=lambda: True).status == "cancelled"
