from dataclasses import replace
from fractions import Fraction

import pytest

from skatmind.live_cent import LiveCentTerms
from skatmind.pickup_comparison import (
    PickupChoice,
    PickupDecision,
    _plans,
    _value,
    compare_pickup,
)
from skatmind.whole_game_rollout import _Work
from skatmind.whole_game_rollout_contracts import WholeGameRolloutSettingsV1


def decision(**changes):
    return replace(
        PickupDecision(
            source_id="source",
            source_revision=12,
            source_fingerprint="1" * 64,
            game_id="game",
            actor="B",
            seats=("A", "B", "C"),
            starting_hand=tuple("CQ C9 SK H10 HQ HJ H7 DA D9 D8".split()),
            skat=("SA", "DJ"),
            bid=18,
            objective="signed_settlement",
            settings=WholeGameRolloutSettingsV1(
                objective="complete_settlement", requested_worlds=5, random_seed=0
            ),
        ),
        **changes,
    )


@pytest.mark.parametrize(("actor", "leader"), [("A", "me"), ("B", "right"), ("C", "left")])
def test_forehand_and_public_hand_at_hypothetical_root(actor, leader):
    d = decision(actor=actor)
    plans, unsupported = _plans(d, _Work(d.settings, lambda: 0, None))
    assert not unsupported and len(plans) == 14
    for choice, (view, settlement) in plans.items():
        assert view.next_player == leader
        assert view.declaration.matadors is None
        assert len(view.local_remaining_hand) == 10
        assert set(view.local_remaining_hand) == set(d.cards) - set(choice.discards)
        assert set(view.known_skat_cards) == set(choice.discards)
        assert bool(view.public_hand_constraints) == (choice.contract == "null_ouvert")
        assert (settlement.matadors is None) == (view.game_type == "null")


def test_common_deals_score_objectives_and_actual_outside_shortlist():
    actual = PickupChoice("grand", ("HJ", "DJ"))
    d = decision(actual=actual)
    result = compare_pickup(d)
    assert result.status == "complete" and result.common_samples == 5
    assert result.legal_count == 462 and len(result.rows) == 15
    assert result.transitions == 15 * 5 * 30
    assert actual in [row.choice for row in result.rows]
    assert result.ranked[0].total_value == max(r.total_value for r in result.rows)
    assert _value(decision(objective="interim_list_points"), -24) == -74
    cent = LiveCentTerms(("A", "B", "C"), "1", True)
    assert (
        _value(decision(objective="personal_net", cent=cent), 24)
        == (cent.personal_transfer("me", 24)[1])
    )


def test_no_unfinished_world_or_unsupported_null_ranking():
    d = decision(bid=48, actual=PickupChoice("null_ouvert", ("SA", "DJ")))
    result = compare_pickup(d)
    assert result.unsupported_contracts == ("null", "null_ouvert")
    assert result.decision.actual == d.actual
    stopped = compare_pickup(replace(d, settings=replace(d.settings, max_card_transitions=42)))
    assert stopped.ranked == () and stopped.common_samples == 0
    assert all(r.total_value == Fraction() for r in stopped.rows)
    assert compare_pickup(d, cancelled=lambda: True).status == "cancelled"


def test_unknown_personal_net_never_substitutes_gross():
    d = decision(objective="personal_net", cent=LiveCentTerms(("B", "C", "A"), "1", False))
    result = compare_pickup(d)
    assert result.status == "net_unavailable" and not result.ranked
    assert not result.common_samples


def test_expected_value_ranks_a_rare_large_win_ahead_of_a_frequent_small_win(monkeypatch):
    import skatmind.pickup_comparison as engine

    d = decision()
    attempts = {}

    def play(view, settlement, draw, work):
        key = (settlement.game_type, view.known_skat_cards)
        attempts[key] = attempts.get(key, 0) + 1
        if settlement.game_type == "grand":
            return 120 if attempts[key] == 1 else -9
        return 9

    monkeypatch.setattr(engine, "_play", play)
    result = compare_pickup(d)
    assert result.ranked[0].choice.contract == "grand"
    assert result.ranked[0].successes == 1 and result.ranked[-1].successes == 5
