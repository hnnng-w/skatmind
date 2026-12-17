import json
import re
from threading import Event

import pytest
from test_accounting_web import historical_round, start
from test_compact_card_entry_web import create_live
from test_frontend_language_switching import localized_server
from test_language_view_continuity import return_data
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
    if action == "discards":
        from test_match_declaration_drafts import NativePage

        native = NativePage(page)
        button = next(c for c in native.controls if c.get("name") == "pickup_action"
                      and c["value"] == "save")
        route, fields = native.submission_for(button)
        return {"action": route, "values": fields}
    return next(f for f in Forms(page).forms if f["values"].get("pickup_form") == action)


def switch_operation_language(browser, page, path, locale, *, enhanced):
    language = Forms(page).find("/actions/profile/language")
    assert language["values"]["return_to"] == path
    assert "_frontend_language_context" in language["values"]
    view = {"anchor": "top", "offset": 0, "x": 0, "focus": locale}
    fields = {"_frontend_language_values": json.dumps({
        "forms": [], "disclosures": [], "view": view})} if enhanced else {}
    response = browser.submit(language, language=locale, **fields)
    assert response[0] == 303
    location = response[1]["location"]
    if enhanced:
        assert re.fullmatch(re.escape(path) + r"\?_language_return=[0-9a-f]{64}", location)
    else:
        assert location == path
    returned = follow(browser, response)
    assert f'<html lang="{locale}">' in returned and f'data-pickup-operation="{path}"' in returned
    if enhanced:
        assert return_data(returned)["view"] == view
    return returned


@pytest.mark.parametrize("interrupt", ("cancel", "replace", "cent_owner", "match_game", "failed"))
def test_standalone_operation_authorizes_start_stop_and_final_delivery(
    localized_server, monkeypatch, interrupt
):
    from skatmind.app_web import pickup_review
    from skatmind.app_web.saved_match_analyses import archive_store
    from skatmind.app_web.server import SkatMindAppWebRequestHandlerV1 as Handler

    app = localized_server.app_context
    browser = Browser(localized_server)
    match = interrupt == "match_game"
    page = (setup_game(browser, declaration=False) if match else
            follow(browser, browser.submit(create_live(browser), cards=HAND)))
    page = follow(browser, browser.submit(pickup_form(page, "pickup"), pickup_bid="18",
                                          card_one="DJ", card_two="D8"))
    follow(browser, browser.submit(pickup_form(page, "discards"), contract="grand",
                                  cards=["C9", "C7"]))
    review = "/matches/review/2" if match else "/sessions/decisions"
    family = "matches" if match else "sessions"
    route = f"/{family}/compare-pickup"
    start_form = Forms(browser.page(review)).find(route)
    entered, release = Event(), Event()
    calls = []

    def delayed(decision, *, cancelled):
        calls.append(decision)
        entered.set()
        assert release.wait(15)
        if interrupt == "failed":
            raise OSError("Synthetic failure.")
        # Deliberately return late even when the engine saw no stop (file replacement).
        from skatmind.pickup_comparison import PickupComparison
        return PickupComparison(decision, "wall_clock_timeout", 0, (), (), 0)

    monkeypatch.setattr(pickup_review, "compare_pickup", delayed)
    response = browser.submit(start_form, analysis_effort="quick")
    assert response[0] == 303
    path = response[1]["location"]
    op = app.pickup_reviews[family]
    try:
        assert entered.wait(5)
        running = browser.page(path)
        assert 'data-state="running"' in running and "25 common deals" in running
        assert browser.submit(start_form, analysis_effort="quick")[1]["location"] == path
        assert path in browser.page(review)
        if interrupt in ("cancel", "match_game"):
            disk = op.active.path.read_bytes()
            running = switch_operation_language(browser, running, path, "de", enhanced=True)
            running = switch_operation_language(browser, running, path, "en", enhanced=False)
            assert 'data-state="running"' in running and op.active.path.read_bytes() == disk
        stop = Forms(running).find(route)
        assert browser.submit(stop, cancel_pickup="0" * 32)[0] == 409
        if interrupt == "cancel":
            language = Forms(running).find("/actions/profile/language")
            fields = {**language["values"], "language": "de",
                      "_frontend_language_values": '{"forms":[],"disclosures":[]}'}
            token = fields.pop("_frontend_language_context")
            profile = app.frontend_profile
            assert browser.request("POST", language["action"], fields)[0] == 400
            assert browser.request("POST", language["action"], {
                **fields, "_frontend_language_context": "0" * 64})[0] == 409
            assert browser.request("POST", language["action"], {
                **fields, "_frontend_language_context": token, "return_to": review})[0] == 409
            assert app.frontend_profile is profile
            assert 'data-state="stopped"' in follow(browser, browser.submit(stop))
        elif interrupt == "replace":
            # Replace *after* the status document was rendered but before its headers.
            send = Handler._send_bytes

            def replace_at_delivery(handler, status, content, **kwargs):
                if handler.path == path and status == 200:
                    copy = op.active.path.with_suffix(".copy")
                    copy.write_bytes(op.active.path.read_bytes())
                    copy.replace(op.active.path)
                return send(handler, status, content, **kwargs)

            with monkeypatch.context() as patch:
                patch.setattr(Handler, "_send_bytes", replace_at_delivery)
                assert browser.request("GET", path)[0] == 409
        elif interrupt == "cent_owner":
            historical_round(app)
        elif match:
            language = Forms(running).find("/actions/profile/language")
            response = browser.submit(language, language="en",
                                      _frontend_language_values='{"forms":[],"disclosures":[]}')
            assert response[0] == 303
            browser.page("/matches/position/3")
            status, _, raw = browser.request("GET", response[1]["location"])
            assert status == 409 and b"data-pickup-operation" not in raw
    finally:
        release.set()
        op.thread.join(10)
    assert not op.thread.is_alive() and len(calls) == 1
    assert not archive_store(app).snapshot().manifest.evidence
    if interrupt == "failed":
        assert 'data-state="unavailable"' in browser.page(path)
    elif interrupt == "cancel":
        assert 'data-state="stopped"' in browser.page(path)
    else:
        assert browser.request("GET", path)[0] == 409
        profile = app.frontend_profile
        assert browser.submit(Forms(running).find("/actions/profile/language"), language="de",
                              _frontend_language_values='{"forms":[],"disclosures":[]}')[0] == 409
        assert app.frontend_profile is profile


def test_primary_ties_alternatives_coverage_and_actual_are_visible():
    from dataclasses import replace
    from fractions import Fraction

    from test_pickup_comparison import decision

    from skatmind.app_web.pickup_rendering import render_comparison
    from skatmind.pickup_comparison import PickupChoice, PickupComparison, PickupRow

    choices = tuple(PickupChoice(contract, ("SA", "DJ")) for contract in
                    ("clubs", "grand", "hearts", "spades", "diamonds", "null"))
    rows = tuple(PickupRow(choice, 2, Fraction(score)) for choice, score in
                 zip(choices, (90, 90, 30, 20, 10, -10), strict=True))
    result = PickupComparison(decision(actual=choices[0]), "complete", 5, rows, (), 900)
    page = render_comparison("en", result, draft=True)
    visible, others = page.split("<details", 1)
    assert "6 of 462" in visible and "2 choices share" in visible
    assert "40% won · 5 common deals" in visible
    assert "Recorded choice" in visible and visible.count("data-draft-pickup") == 4
    assert "Clubs" in visible and "Grand" in visible and "Hearts" in visible and "Spades" in visible
    assert "Diamonds" in others
    unsupported = replace(result, decision=decision(actual=choices[-1]),
                          rows=rows[:-1], unsupported_contracts=("null",))
    visible = render_comparison("en", unsupported).split("<details", 1)[0]
    assert "Recorded choice" in visible and "Overbid settlement unavailable: Null" in visible
    assert "data-draft-pickup" not in visible
    for status, action in (("wall_clock_timeout", "Try another effort setting"),
                           ("net_unavailable", "Check the saved Cent terms")):
        partial = replace(result, status=status, common_samples=0, rows=())
        page = render_comparison("en", partial)
        assert action in page and "0 completed common deals" in page
        assert "Recorded choice" in page and "pickup-primary" not in page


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


def check_language_on_reused_original(browser, family, start_form, original_path, patch):
    from unittest.mock import Mock

    from skatmind.app_web import pickup_review

    def downloads():
        content = []
        for part in ("/request.json", "/result.json"):
            status, _, raw = browser.request("GET", original_path + part)
            assert status == 200
            content.append(raw)
        return content

    app = browser.server.app_context
    before = app.pickup_reviews[family]
    disk, originals = before.active.path.read_bytes(), downloads()
    run = pickup_review.run_saved_pickup
    release = Event()

    def wait_for_status_page(*args, **kwargs):
        assert release.wait(15)
        return run(*args, **kwargs)

    evaluate = Mock(side_effect=AssertionError("Expected the retained original."))
    patch.setattr(pickup_review, "compare_pickup", evaluate)
    patch.setattr(pickup_review, "run_saved_pickup", wait_for_status_page)
    response = browser.submit(start_form, analysis_effort="quick")
    operation = app.pickup_reviews[family]
    try:
        page = follow(browser, response)
        assert 'data-state="running"' in page
    finally:
        release.set()
        operation.thread.join(15)
    # A running page may be submitted just after its own original becomes ready.
    for locale, enhanced in (("en", True), ("de", False), ("en", True)):
        page = switch_operation_language(browser, page, operation.path, locale, enhanced=enhanced)
        assert f'href="{original_path}"' in page and 'data-state="ready"' in page
        assert operation is app.pickup_reviews[family] and operation.entry == before.entry
        assert operation.active.path.read_bytes() == disk and downloads() == originals
    evaluate.assert_not_called()
    return response


@pytest.mark.parametrize("kind", ["individual", "cent", "match"])
def test_native_record_compare_reuse_and_original_download(localized_server, kind, monkeypatch):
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
    choice = pickup_form(page, "discards")
    assert browser.submit(choice, contract="grand", cards=["C9", "C9"])[0] == 400
    follow(browser, browser.submit(choice, contract="grand", cards=["C9", "CJ"]))
    app = localized_server.app_context
    controller = automatic_controller(app)
    service = controller.service
    assert service.update().status == "prepared"
    old_generation = controller.capture()
    assert old_generation.binding.installed.reference.codec_version < 5
    forms = Forms(browser.page(review))
    select = forms.find(f"/{family}/compare-pickup")
    response = browser.submit(select, analysis_effort="quick")
    app.pickup_reviews[family].thread.join(15)
    page = follow(browser, response)
    assert "Recorded choice" in page
    path = re.search(r'href="([^"]+/saved-analyses/[0-9a-f]+)"', page)[1]
    completed_stop = {"cancel_pickup": response[1]["location"].rsplit("/", 1)[1]}
    assert f'href="{path}"' in follow(browser, browser.request(
        "POST", f"/{family}/compare-pickup", completed_stop))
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
    with monkeypatch.context() as patch:
        second = check_language_on_reused_original(browser, family, select, path, patch)
    assert browser.request("GET", response[1]["location"])[0] == 409
    assert browser.request("POST", f"/{family}/compare-pickup", completed_stop)[0] == 409
    if kind == "cent":
        from skatmind.app_web import pickup_review
        from skatmind.app_web.saved_match_analyses import SavedMatchAnalyses

        final = pickup_review.validate_saved_delivery
        checked = []
        with monkeypatch.context() as patch:
            def lose_owner_at_headers(*args, **kwargs):
                checked.append(True)
                patch.setattr(app, "saved_match_analyses", SavedMatchAnalyses())
                final(*args, **kwargs)

            patch.setattr(pickup_review, "validate_saved_delivery", lose_owner_at_headers)
            status, _, raw = browser.request("GET", second[1]["location"])
            assert checked and status == 409 and b"data-pickup-operation" not in raw
        language = Forms(browser.page(second[1]["location"])).find("/actions/profile/language")
        profile = app.frontend_profile
        with monkeypatch.context() as patch:
            patch.setattr(app.saved_match_analyses, "store", None)
            assert browser.submit(language, language="de")[0] == 409
            assert app.frontend_profile is profile and app.saved_match_analyses.store is None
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
        if session:
            from learning_archive_fixture_helpers import measure_work

            with monkeypatch.context() as patch:
                work = measure_work(patch, app.saved_match_analyses.store)
                assert detail in browser.page(detail + "/overview")
                assert work["admissions"] == 2 and not work["manifest_publications"]
            wrong = detail.replace("/pickup/", "/auction1/")
            assert browser.request("GET", wrong + "/overview")[0] == 409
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
    page = follow(browser, browser.submit(pickup_form(page, "discards"),
                                          contract="grand", cards=["C9", "CJ"]))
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
