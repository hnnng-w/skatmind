import pytest

from skatmind.euroskat_observation import GIFT_ENDINGS
from skatmind.game_declaration import GameDeclaration
from skatmind.recorded_completion import RecordingBoundary


@pytest.mark.parametrize(
    ("hand", "ouvert", "bid"),
    (
        (False, False, 24),
        (True, False, 36),
        (False, True, 48),
        (True, True, 60),
    ),
)
def test_observed_null_win_survives_unknown_overbid_replacement(hand, ouvert, bid):
    decl = GameDeclaration("null", hand_game=hand, ouvert=ouvert, bid_value=bid)
    boundary = RecordingBoundary(
        decl, "a", (("a", "C7"),), (), (), (), (), GIFT_ENDINGS["accept"], None
    )
    result = boundary.result()
    assert result.winner == "declarer" and result.overbid
    assert result.score is None and result.missing == ("null_overbid",)
    assert result.awarded_cards == 0 and result.declarer_points is None


@pytest.mark.parametrize(
    ("action", "points", "score"),
    (
        ("accept", 120, 80),
        ("give", 21, -140),
    ),
)
def test_announced_hand_uses_actual_allocations_and_independent_pair(action, points, score):
    decl = GameDeclaration(
        "hearts",
        matadors=1,
        hand_game=True,
        bid_value=18,
        schneider_announced=True,
        schwarz_announced=True,
        ouvert=True,
    )
    boundary = RecordingBoundary(
        decl, "a", (("a", "H7"), ("b", "H8")), (), ("CA", "C10"), (), (), GIFT_ENDINGS[action], None
    )
    result = boundary.result()
    assert result.declarer_points == points and result.awarded_cards == 30
    assert result.score == score and not result.missing
