import json
import re
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path
from threading import Event

import pytest
from test_bidding_capture_web import bid_form
from test_compact_card_entry_web import create_live
from test_frontend_language_switching import localized_server
from test_match_recording_recovery_web import follow
from test_session_direct_card_start_web import create
from test_session_recorded_review_web import Browser, Forms
from test_task_first_language_preservation import envelope

from skatmind.app_web import session_live_advice
from skatmind.app_web.automatic_learning_controller import automatic_controller
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE
from skatmind.app_web.session_live_advice import LIVE_ROUTES
from skatmind.session_persistence import load_session_persistence_file_v1

__all__ = ["localized_server"]
HAND = ("CJ", "SJ", "C10", "C9", "CA", "C8", "HQ", "DA", "D7", "SK")


def auction_page(page):
    output = re.search(r'data-auction-output="([^"]*)" aria-live="polite">'
                       r'(.*?)</div><div data-auction-controls>', page, re.S)
    return {"attempt": output[1], "html": output[2],
            "source": re.search(r'id="auction-help"[^>]+data-source="([^"]+)"', page)[1],
            "fields": Forms(page).find("/actions/profile/language")["values"]}


@pytest.mark.skipif(
    not shutil.which("node"), reason="Optional Node JS lifecycle runner unavailable")
def test_passive_auction_delivery_then_enhanced_language_post(localized_server, monkeypatch):
    browser = Browser(localized_server)
    page = create(browser, seat="middlehand")
    page = follow(browser, browser.submit(Forms(page).find("/sessions/cards"), cards=HAND))
    active = localized_server.app_context.managed_stateful.active_session
    original = active.path.read_bytes()
    entered, release, finished = Event(), Event(), Event()
    calls = []
    compare = session_live_advice.compare_auction
    run = session_live_advice.run_live_attempt

    def held(decision, *, cancelled):
        calls.append(decision)
        entered.set()
        assert release.wait(10)
        return compare(decision, cancelled=cancelled)

    def run_to_delivery(*args):
        try:
            return run(*args)
        finally:
            finished.set()

    monkeypatch.setattr(session_live_advice, "compare_auction", held)
    monkeypatch.setattr("skatmind.app_web.server.run_live_attempt", run_to_delivery)
    try:
        running = follow(browser, browser.submit(Forms(page).find(LIVE_ROUTES[0])))
        assert entered.wait(2)
        repeat = auction_page(browser.page())
    finally:
        release.set()
    assert finished.wait(10)
    completed = auction_page(browser.page())
    initial = auction_page(running)
    assert "data-auction-working" in initial["html"] and "<details" in completed["html"]
    source = files("skatmind.app_web").joinpath("assets/workflow.js").read_text("utf-8")
    watcher = source[source.index("const auctionHelp ="):source.index("const preparation =")]
    data = {"watcher": watcher, "running": initial, "repeat": repeat, "finished": completed}
    driver = Path(__file__).with_name("auction_polling.cjs")
    result = subprocess.run([shutil.which("node"), driver], input=json.dumps(data),
                            encoding="utf-8", capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    delivered = json.loads(result.stdout)
    assert delivered["html"] == completed["html"]
    visible = running.replace(initial["html"], delivered["html"], 1)
    view = {"anchor": "id:auction-help", "offset": 0, "x": 0, "focus": "de"}
    draft = json.loads(envelope(visible, LIVE_ROUTES[1], {"analysis_effort": ["more_time"]}))
    raw = json.dumps({**draft, "view": view})
    language = Forms(running).find("/actions/profile/language")
    switch = {"language": "de", "_frontend_language_values": raw}
    assert browser.submit(language, **switch)[0] == 400  # Old binding versus new disclosures.
    language["values"] = delivered["fields"]
    assert browser.submit(language, **switch, _frontend_language_context="0" * 64)[0] == 409
    response = browser.submit(language, **switch)
    assert response[0] == 303 and "?_language_return=" in response[1]["location"]
    returned = follow(browser, response)
    assert '<html lang="de">' in returned
    assert Forms(returned).find(LIVE_ROUTES[1])["values"]["analysis_effort"] == "more_time"
    assert active.path.read_bytes() == original and len(calls) == 1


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
