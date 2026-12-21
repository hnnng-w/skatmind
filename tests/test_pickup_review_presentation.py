"""Passive presentation of a synthetic retained comparison and a missing card-play result."""

import json
import re
from fractions import Fraction

import pytest
from test_accounting_web import native_submit, open_form, result, start
from test_automatic_match_evidence import commit_candidate
from test_compact_card_entry_web import create_live
from test_frontend_language_switching import localized_server
from test_match_live_advice import HAND, operation, setup_game
from test_match_recording_recovery_web import follow
from test_pickup_review_web import pickup_form
from test_session_recorded_review_web import Browser, Forms

from skatmind.app_web import pickup_review, session_batch, whole_match_job
from skatmind.app_web.analysis_controls import pickup_settings
from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.cent_sources import retained_member_label
from skatmind.app_web.session_batch_routes import OVERVIEW as SESSION_OVERVIEW
from skatmind.app_web.session_live_cent import capture_cent_authority
from skatmind.app_web.stateful_localization import text
from skatmind.app_web.whole_match_routes import OVERVIEW, WHOLE_SETUP
from skatmind.automatic_match_evidence import build_managed_match_source
from skatmind.automatic_pickup_evidence import build_pickup_candidate
from skatmind.automatic_session_evidence import build_managed_session_source
from skatmind.pickup_comparison import PickupComparison, PickupRow, pickup_shortlist

__all__ = ["localized_server"]


@pytest.fixture(autouse=True)
def forbid_execution(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Presentation must not evaluate decisions or prepare Learning")
    monkeypatch.setattr(pickup_review, "compare_pickup", forbidden)
    monkeypatch.setattr(pickup_review, "compare_auction", forbidden)
    monkeypatch.setattr("skatmind.app_web.execution.execute", forbidden)
    monkeypatch.setattr(AutomaticMatchLearningServiceV1, "update", forbidden)


def retain_comparison(app, decision, source):
    shortlist, unsupported = pickup_shortlist(decision)
    choices = [choice for pairs, _, _ in shortlist for choice in pairs]
    rows = tuple(PickupRow(choice, 15, Fraction(500 - i)) for i, choice in enumerate(choices))
    comparison = PickupComparison(decision, "complete", 25, rows, unsupported, len(rows) * 25 * 30)
    obj, record, _ = source
    candidate = build_pickup_candidate(obj, record, comparison)
    store = pickup_review.archive_store(app, initialize=True)
    assert commit_candidate(store, candidate).status == "saved"
    return candidate.evidence


def prepared_match(browser, app):
    page = setup_game(browser, declaration=False)
    page = follow(browser, browser.submit(pickup_form(page, "pickup"), card_one="DJ",
                                          card_two="D8", pickup_bid="18"))
    page = follow(browser, browser.submit(pickup_form(page, "discards"), contract="grand",
                                          cards=["C9", "CJ"]))
    operation(browser, page, "append_plays", cards="CA")
    active = app.managed_stateful.active_match
    settings = pickup_settings("quick")
    decision, document, _ = pickup_review.review_input(app, active, settings,
                                                       session=False, position=2)
    evidence = retain_comparison(app, decision, build_managed_match_source(document))
    progress = whole_match_job.progress_file(app, active)
    progress.root.mkdir(exist_ok=True)
    state = progress.initial(document.content_fingerprint, active.saved_file_identity, "b" * 64,
                             settings, {}, game=2)
    state.update(phase="finished", refs={"2:pickup": ["reused", evidence.identity],
                                         "2:1": ["computed", "f" * 64]})
    progress.write(state)
    return decision, evidence


@pytest.mark.parametrize("locale", ("de", "en"))
def test_finished_mixed_review_distinguishes_receipts_from_results(localized_server, locale):
    app = localized_server.app_context
    browser = Browser(localized_server)
    decision, _ = prepared_match(browser, app)
    page = follow(browser, browser.submit(Forms(browser.page(OVERVIEW)).find(
        "/actions/profile/language"), language=locale))
    assert text(locale, "batch.selected_game", number=2) in page
    assert text(locale, "batch.series") in browser.page(WHOLE_SETUP)
    watch = re.search(r'data-batch-watch="([^"]+)"', page)[1]
    status = json.loads(browser.request("GET", watch + "/status")[2])
    assert status["phase"] == "finished" and status["processed"] == 2
    # The pickup was recorded without an auction. Its original-ten comparison is a
    # distinct recorded decision with a gap, never an additional computation or receipt.
    assert status["counts"] == text(locale, "whole_review.match_progress", total=3, computed=1,
                                    reused=1)
    assert status["counts"] in page and status["label"] in page
    details = re.search(r'<details[^>]*><summary>' + text(locale, "batch.calculation")
                        + r'</summary>(.*?)</details>', page, re.S)
    assert text(locale, "batch.budget", seed=0, seconds=5) in details[1]
    fragment = browser.page(watch + "/results")
    gap = text(locale, "auction.review_gap", number=1)
    assert gap in page and gap in fragment
    for key, count in (("available", 1), ("forced", 0), ("gaps", 2), ("incomplete", 0)):
        metric = f'<dt>{text(locale, "batch." + key)}</dt><dd>{count}</dd>'
        assert metric in page and metric in fragment
    path = re.search(r'href="([^"]+/from-review/2/pickup/[^"]+)"', fragment)[1]
    browser.page("/matches/position/1")
    original = browser.page(path.split("/from-review/")[0])
    player = next(p.player_label for p in app.managed_stateful.active_match.workspace
                  .match_definition.participants if p.player_id == decision.actor)
    assert text(locale, "accounting.game_number", number=2) + " · " + player in original
    visible = original.split('class="pickup panel"', 1)[1].split("<details", 1)[0]
    assert text(locale, "pickup.compare") in visible and "462" in visible
    assert text(locale, "pickup.success", percent="60", count=25) in visible
    assert text(locale, "pickup.interim_list_points", value="20") in visible


@pytest.mark.parametrize("hand_game", (False, True), ids=("pickup", "hand"))
def test_session_short_entry_counts_actual_decision_without_auction(localized_server, hand_game):
    app = localized_server.app_context
    browser = Browser(localized_server)
    page = follow(browser, browser.submit(create_live(browser), cards=HAND))
    settings = pickup_settings("quick")
    active = app.managed_stateful.active_session
    refs = {}
    if hand_game:
        browser.command("set_declarer")
        browser.command("set_declaration", game_type="grand", hand_game="true", bid_value="18")
    else:
        page = follow(browser, browser.submit(pickup_form(page, "pickup"), card_one="DJ",
                                              card_two="D8", pickup_bid="18"))
        follow(browser, browser.submit(pickup_form(page, "discards"), contract="grand",
                                       cards=["C9", "CJ"]))
        decision, document, _ = pickup_review.review_input(app, active, settings,
                                                           session=True, position=None)
        evidence = retain_comparison(app, decision, build_managed_session_source(document))
        refs["1:pickup"] = ["reused", evidence.identity]
    original = active.path.read_bytes()
    assert all(r.command.kind != "record_bid" for r in active.state.command_log)
    kind = "set_declaration" if hand_game else "record_pickup"
    observation, = (r.revision for r in active.state.command_log if r.command.kind == kind)
    progress = session_batch.progress_file(app, active)
    progress.root.mkdir(exist_ok=True)
    state = progress.initial(active.document.content_fingerprint, active.saved_file_identity,
                             "b" * 64, settings, {}, game=1)
    progress.write(dict(state, phase="finished", refs=refs))
    receipt = progress.path.read_bytes()
    page = browser.page(SESSION_OVERVIEW)
    watch = re.search(r'data-batch-watch="([^"]+)"', page)[1]
    status = json.loads(browser.request("GET", watch + "/status")[2])
    total = 1 + len(refs)
    assert status["counts"] == text("en", "whole_review.progress", total=total,
                                     computed=0, reused=len(refs))
    assert status["counts"] in page and status["processed"] == len(refs)
    gap = text("en", "auction.review_gap", number=observation)
    for overview in (page, browser.page(watch + "/results")):
        assert text("en", "whole_review.coverage", total=total) in overview and gap in overview
        assert f'<dt>{text("en", "batch.gaps")}</dt><dd>1</dd>' in overview
        assert f'<dt>{text("en", "batch.available")}</dt><dd>{len(refs)}</dd>' in overview
        assert "/from-game/auction" not in overview
    assert gap in browser.page("/sessions/decisions")
    assert active.path.read_bytes() == original and progress.path.read_bytes() == receipt


def test_cent_caption_follows_retained_binding_after_opening_another_game(localized_server):
    app = localized_server.app_context
    browser = Browser(localized_server)
    page = result(browser, start(browser, forehand_name="Alex"), 1)
    follow(browser, native_submit(browser, open_form(page, 2)))
    doc = app.managed_stateful.active_session.document
    active = app.managed_stateful.active_session
    progress = session_batch.progress_file(app, active)
    progress.root.mkdir(exist_ok=True)
    state = progress.initial(doc.content_fingerprint, active.saved_file_identity, "b" * 64,
                             pickup_settings("quick"), {}, game=1)
    progress.write(dict(state, phase="finished"))
    binding = capture_cent_authority(app.managed_home.root, doc).binding
    identity = (binding.round_id, binding.round_revision,
                binding.context_fingerprint, binding.position)
    for locale in ("en", "de"):
        page = follow(browser, browser.submit(Forms(browser.page("/sessions/decisions")).find(
            "/actions/profile/language"), language=locale))
        caption = text(locale, "cent.member", title=text(locale, "cent.title", session=1, number=1),
                       number=2)
        assert caption + " · Alex" in page
        batch = browser.page("/sessions/game-review")
        assert caption + " · Alex" in batch
        watch = re.search(r'data-batch-watch="([^"]+)"', batch)[1]
        status = json.loads(browser.request("GET", watch + "/status")[2])
        assert status["counts"] in batch and status["label"] in batch and status["processed"] == 0
    start(browser, forehand_name="Other")
    assert retained_member_label(app.managed_home.root, doc, identity, "en") == (
        "Cent-Skat session 1 · Round 1 · Game 2 of 3")
