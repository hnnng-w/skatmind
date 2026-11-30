import json
import re
from threading import Event

import pytest
from test_accounting_web import historical_round, start
from test_compact_card_entry_web import create_live
from test_frontend_language_switching import localized_server
from test_match_live_advice import HAND, operation, setup_game
from test_match_recording_recovery_web import follow
from test_session_recorded_review_web import Browser, Forms

from skatmind.app_web.automatic_learning_controller import automatic_controller
from skatmind.app_web.match_live_advice import MATCH_LIVE_ROUTES
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE
from skatmind.app_web.session_live_advice import LIVE_ROUTES
from skatmind.automatic_learning_store import StoreConflictError

__all__ = ["localized_server"]


def pickup_form(page, action):
    return next(f for f in Forms(page).forms if f["values"].get("pickup_form") == action)


def test_match_can_record_observed_pair_without_advice_inputs(localized_server):
    browser = Browser(localized_server)
    page = setup_game(browser, declaration=False, hand=False)
    page = follow(browser, browser.submit(pickup_form(page, "pickup")))
    page = follow(
        browser,
        browser.submit(pickup_form(page, "choice"), contract="null", card_one="SA", card_two="D8"),
    )
    game = localized_server.app_context.managed_stateful.active_match.workspace.slots[
        1
    ].observed_game
    assert game.declaration.game_type == "null" and game.declaration.bid_value is None
    assert set(game.discarded_cards) == {"SA", "D8"} and not game.plays
    assert game.perspective_initial_hand is None and game.original_skat is None
    assert "/matches/compare-pickup" not in browser.page("/matches/review/2")


@pytest.mark.parametrize("kind", ["individual", "cent", "match"])
def test_native_record_compare_reuse_and_original_download(localized_server, kind):
    browser = Browser(localized_server)
    session = kind != "match"
    if session:
        hand = (
            Forms(start(browser)).find("/sessions/cards")
            if kind == "cent"
            else create_live(browser)
        )
        page = follow(browser, browser.submit(hand, cards=HAND))
        family, review, live = "sessions", "/sessions/decisions", LIVE_ROUTES
    else:
        page = setup_game(browser, declaration=False)
        family, review, live = "matches", "/matches/review/2", MATCH_LIVE_ROUTES
    pickup = pickup_form(page, "pickup")
    page = follow(browser, browser.submit(pickup, card_one="DJ", card_two="D8", pickup_bid="18"))
    assert browser.submit(pickup)[0] == 409
    page = follow(browser, browser.submit(Forms(page).find(live[0])))
    assert "common deals" in page and "expected" in page
    assert localized_server.app_context.saved_match_analyses.store is None
    page = follow(browser, browser.submit(Forms(page).find(live[2])))
    choice = pickup_form(page, "choice")
    assert browser.submit(choice, contract="grand", card_one="C9", card_two="C9")[0] == 400
    follow(browser, browser.submit(choice, contract="grand", card_one="C9", card_two="CJ"))
    app = localized_server.app_context
    controller = automatic_controller(app)
    service = controller.service
    assert service.update().status == "prepared"
    old_generation = controller.capture()
    assert old_generation.binding.installed.reference.codec_version < 5
    forms = Forms(browser.page(review))
    select = forms.find(f"/{family}/compare-pickup")
    response = browser.submit(select, analysis_effort="quick")
    page = follow(browser, response)
    assert "Recorded choice" in page
    path = response[1]["location"]
    request = json.loads(browser.request("GET", path + "/request.json")[2])
    assert set(request["actual"]["discards"]) == {"C9", "CJ"}
    assert len(request["starting_hand"]) == 10
    assert request["phase"] == "after_pickup_before_declaration_and_discards"
    assert (
        request["objective"]
        == {
            "individual": "signed_settlement",
            "cent": "personal_net",
            "match": "interim_list_points",
        }[kind]
    )
    assert browser.submit(select, analysis_effort="quick")[1]["location"] == path
    from skatmind.app_web import session_batch_routes, whole_match_routes

    routes = session_batch_routes if session else whole_match_routes
    scope = app.session_batch if session else app.whole_match
    setups = (routes.PAGE,) if session else (routes.PAGE + "/game/2", routes.WHOLE_SETUP)
    for setup in setups:
        start_batch = Forms(browser.page(setup)).find(routes.PAGE + "/start")
        assert browser.submit(start_batch, analysis_effort="quick")[0] == 303
        if worker := scope.worker:
            worker.thread.join(60)
        assert scope.worker is None
        overview = browser.page(routes.OVERVIEW)
        prefix = path + ("/from-game/pickup/" if session else "/from-review/2/pickup/")
        detail = re.search('href="(' + re.escape(prefix) + '[a-f0-9]+)"', overview)[1]
        assert "Recorded choice" in browser.page(detail)
    result = service.update()
    assert result.status == "prepared"
    previous = service.capture_delivery()
    assert previous.installed.reference.codec_version == 5
    assert browser.request("GET", old_generation.base + "/pickup/evidence/0")[0] == 409
    (retained,) = previous.installed.bundle.pickup_evidence
    assert retained.entry.identity in result.generation.recipe.evidence_ids
    assert retained.download("result")[1] == browser.request("GET", path + "/result.json")[2]
    assert retained.entry.situation is None
    assert not previous.installed.bundle.evidence
    view = controller.capture()
    all_results = browser.page(view.base + "/all")
    original = view.base + "/pickup/evidence/0"
    assert original in all_results and "Recorded choice" in browser.page(original)
    source = view.base + ("/session/source/0" if session else "/source/0")
    assert original in browser.page(source)
    assert browser.request("GET", original + "/result.json")[2] == retained.download("result")[1]
    if kind == "individual":
        historical_round(app)
        assert service.inspect().status == "excluded"
    else:
        follow(browser, browser.submit(Forms(browser.page(path)).find(SELECTION_ROUTE)))
        assert service.inspect().status == "excluded"
    with pytest.raises(StoreConflictError):
        service.validate_final_delivery(previous)
    assert browser.request("GET", original + "/result.json")[0] == 409
    assert service.update().generation.recipe.evidence_ids == ()


@pytest.mark.parametrize("session", [True, False])
def test_optional_pickup_then_newly_ready_save_cancel_and_late_completion(
    localized_server, monkeypatch, session
):
    from skatmind.app_web import match_live_advice, session_live_advice

    browser = Browser(localized_server)
    app = localized_server.app_context
    if session:
        page = follow(browser, browser.submit(create_live(browser), cards=HAND))
        active, live, module = app.managed_stateful.active_session, LIVE_ROUTES, session_live_advice
    else:
        page = setup_game(browser, declaration=False)
        active, live, module = (
            app.managed_stateful.active_match,
            MATCH_LIVE_ROUTES,
            match_live_advice,
        )
    entered, release, finished = Event(), Event(), Event()
    attempts = []

    def delayed(decision, *, cancelled):
        attempts.append(decision)
        entered.set()
        try:
            assert release.wait(10)
            assert cancelled()
        finally:
            finished.set()
        return None

    monkeypatch.setattr(module, "compare_pickup", delayed)
    page = follow(
        browser,
        browser.submit(pickup_form(page, "pickup"), card_one="DJ", card_two="D8", pickup_bid=""),
    )
    page = follow(browser, browser.submit(Forms(page).find(live[0])))
    assert not attempts
    try:
        page = follow(
            browser,
            browser.submit(pickup_form(page, "pickup"), pickup_bid="18", pickup_progress="show"),
        )
        assert entered.wait(5) and "data-pickup-working" in page
        original = active.path.read_bytes()
        page = browser.page("/sessions/current" if session else "/matches/position/2")
        assert len(attempts) == 1 and attempts[0].actual is None
        page = follow(browser, browser.submit(Forms(page).find(live[2])))
        assert active.live.attempt is None and active.path.read_bytes() == original
        assert "data-pickup-working" not in page and active.live.outcome is None
    finally:
        release.set()
    assert finished.wait(5) and app.saved_match_analyses.store is None


@pytest.mark.parametrize("session", [True, False])
def test_mixed_pickup_and_play_batch_cancel_resume_and_reuse(
    localized_server, monkeypatch, session
):
    from skatmind.app_web import pickup_review, session_batch, whole_match_job
    from skatmind.app_web.whole_match_web import batch_settings

    browser = Browser(localized_server)
    app = localized_server.app_context
    if session:
        page = follow(browser, browser.submit(create_live(browser), cards=HAND))
        job, owner = session_batch, app.session_batch
        active, position = app.managed_stateful.active_session, 1
    else:
        page = setup_game(browser, declaration=False)
        job, owner = whole_match_job, app.whole_match
        active, position = app.managed_stateful.active_match, 2
    page = follow(browser, browser.submit(pickup_form(page, "pickup"),
                                          card_one="DJ", card_two="D8", pickup_bid="18"))
    page = follow(browser, browser.submit(pickup_form(page, "choice"),
                                          contract="grand", card_one="C9", card_two="CJ"))
    if session:
        browser.command("record_play", card="CA")
    else:
        operation(browser, page, "append_plays", cards="CA")
    settings = batch_settings({"objective": "played_game_goal", "analysis_effort": "quick"})
    progress = job.progress_file(app, active)

    def control(action):
        with owner.lock:
            job.control(app, active, action, job.proof(active, progress.read()),
                        configuration=(settings, {}))
            return owner.worker.thread

    entered, release = Event(), Event()
    compare = pickup_review.compare_pickup

    def interrupted(decision, *, cancelled):
        entered.set()
        assert release.wait(15)
        return compare(decision, cancelled=cancelled)

    with monkeypatch.context() as patch:
        patch.setattr(pickup_review, "compare_pickup", interrupted)
        thread = control("start")
        try:
            assert entered.wait(15)
            control("cancel")
        finally:
            release.set()
            thread.join(60)
    assert progress.read()["phase"] == "paused" and not progress.read()["refs"]
    control("resume").join(60)
    completed = progress.read()
    assert completed["phase"] == "finished"
    assert set(completed["refs"]) == {f"{position}:pickup", f"{position}:1"}
    assert all(status == "computed" for status, _ in completed["refs"].values())
    control("resume").join(60)
    assert progress.read()["refs"] == completed["refs"]
