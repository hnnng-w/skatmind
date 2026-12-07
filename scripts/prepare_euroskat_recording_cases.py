"""Prepare six disposable development-source homes for the bounded recording retest."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

from test_direct_live_card_capture_web import hand_opening, submissions  # noqa: E402
from test_euroskat_completion_web import (  # noqa: E402
    HAND,
    cent_winning_prefix,
    defender_game,
    match_exposure_prefix,
    observation,
)
from test_frontend_language_switching import localized_server  # noqa: E402
from test_live_hand_preparation import post  # noqa: E402
from test_match_recording_recovery_web import follow  # noqa: E402
from test_session_recorded_review_web import Browser, record_live_game  # noqa: E402

CASES = (
    "01-individual-unanswered",
    "02-hand-normal-finish",
    "03-cent-already-won",
    "04-match-exposure",
    "05-null-defender-gift",
    "06-null-ouvert-concession",
)


def prepare(directory):
    directory.mkdir()  # Never write into an existing data home.
    for number, name in enumerate(CASES, 1):
        root = directory / name
        root.mkdir()
        fixture = localized_server.__wrapped__(root)
        server = next(fixture)
        try:
            browser = Browser(server)
            if number == 1:
                page = defender_game(browser, "session")
                follow(browser, post(browser, submissions(page)["CA"]))
            elif number == 2:
                record_live_game(browser, play_count=27)
            elif number == 3:
                cent_winning_prefix(browser)
            elif number == 4:
                match_exposure_prefix(browser)
            else:
                page = hand_opening(browser, HAND, "null", ouvert=number == 6)
                if number == 5:
                    follow(browser, post(browser, observation(page, "propose")))
        finally:
            fixture.close()
        print(root / "managed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New, empty destination")
    prepare(parser.parse_args().output)
