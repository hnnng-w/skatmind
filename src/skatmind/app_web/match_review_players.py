"""Participant labels for recorded Match review, including games without a trace."""

from skatmind.match_workspace_rotation import build_match_workspace_seat_assignment_v1

from .completion_rendering import table_names
from .recorded_trick_progress import RecordedPlayer
from .stateful_localization import text


def review_player_labels(locale, definition, game):
    assignment = build_match_workspace_seat_assignment_v1(definition, game or 1)
    seats = {getattr(assignment, seat + "_player_id"): seat
             for seat in ("forehand", "middlehand", "rearhand")}
    players = tuple(RecordedPlayer(p.player_id, p.player_label, seats[p.player_id], index)
                    for index, p in enumerate(definition.participants, 1))
    return table_names(locale, players, seat_context=(
        text(locale, "accounting.game_number", number=1) if game is None else None))
