import json
import re
from threading import Event

from test_bidding_capture_web import bid_form
from test_compact_card_entry_web import create_live
from test_frontend_language_switching import localized_server
from test_match_recording_recovery_web import follow
from test_session_recorded_review_web import Browser, Forms

from skatmind.app_web import session_live_advice
from skatmind.app_web.automatic_learning_controller import automatic_controller
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE
from skatmind.app_web.session_live_advice import LIVE_ROUTES
from skatmind.session_persistence import load_session_persistence_file_v1

__all__ = ["localized_server"]
HAND = ("CJ", "SJ", "C10", "C9", "CA", "C8", "HQ", "DA", "D7", "SK")


def test_native_bid_during_live_work_and_exact_recorded_original(localized_server, monkeypatch):
    browser = Browser(localized_server)
    page = follow(browser, browser.submit(create_live(browser), cards=HAND))
    page = follow(browser, browser.submit(bid_form(page, 0), choice="40"))
    entered, release, finished = Event(), Event(), Event()
    compare = session_live_advice.compare_auction

    def wait_for_edit(d, *, cancelled):
        entered.set()
        try:
            assert release.wait(5)
            assert cancelled()
            return compare(d, cancelled=cancelled)
        finally:
            finished.set()

    monkeypatch.setattr(session_live_advice, "compare_auction", wait_for_edit)
    try:
        page = follow(browser, browser.submit(Forms(page).find(LIVE_ROUTES[0])))
        assert entered.wait(1) and "data-auction-working" in page
        page = follow(browser, browser.submit(bid_form(page, 1), choice="hold"))
    finally:
        release.set()
    assert finished.wait(2)
    assert "Another player is to act" in page and "data-auction-working" not in page
    app = localized_server.app_context
    active = app.managed_stateful.active_session
    assert load_session_persistence_file_v1(active.path).document == active.document
    assert not active.document.decision_checkpoints
    forms = Forms(browser.page("/sessions/decisions"))
    assert app.saved_match_analyses.store is None
    response = browser.submit(forms.find("/sessions/compare-pickup"), analysis_effort="quick")
    app.pickup_reviews["sessions"].thread.join(10)
    page = follow(browser, response)
    route = re.search(r'href="(/sessions/saved-analyses/[0-9a-f]{64})"', page)[1]
    request = json.loads(browser.request("GET", route + "/request.json")[2])
    assert set(request["starting_hand"]) == set(HAND)
    assert request["actual"] == "hold:40" and [v["value"] for v in request["prefix"]] == [40]
    raw = browser.request("GET", route + "/result.json")[2]
    assert json.loads(raw)["status"] == "complete"
    controller = automatic_controller(app)
    assert controller.service.update().status == "prepared"
    view = controller.capture()
    assert view.binding.installed.reference.codec_version == 6
    learned = view.base + "/auction/evidence/0/result.json"
    assert browser.request("GET", learned)[2] == raw
    follow(browser, browser.submit(Forms(browser.page(route)).find(SELECTION_ROUTE)))
    assert browser.request("GET", learned)[0] == 409
    assert browser.request("GET", route + "/result.json")[2] == raw
