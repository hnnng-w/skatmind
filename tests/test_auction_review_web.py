import json
import re
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path
from threading import Event

import pytest
from test_bidding_capture_web import bid_form, direct_choices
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
                       r'(.*?)</div><div id="bidding"', page, re.S)
    comparison = re.search(r'data-auction-comparison="([^"]*)">'
                            r'(.*?)</div></section>', page, re.S)
    return {"attempt": output[1], "html": output[2],
            "comparison": comparison[2], "comparisonAttempt": comparison[1],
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
    assert "data-auction-working" in initial["html"] and "<details" in completed["comparison"]
    source = files("skatmind.app_web").joinpath("assets/workflow.js").read_text("utf-8")
    watcher = source[source.index("const auctionHelp ="):source.index("const preparation =")]
    data = {"watcher": watcher, "running": initial, "repeat": repeat, "finished": completed}
    driver = Path(__file__).with_name("auction_polling.cjs")
    result = subprocess.run([shutil.which("node"), driver], input=json.dumps(data),
                            encoding="utf-8", capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr
    delivered = json.loads(result.stdout)
    assert delivered["html"] == completed["html"]
    assert delivered["comparison"] == completed["comparison"]
    visible = running.replace(initial["html"], delivered["html"], 1)
    marker = f'data-auction-comparison="{initial["attempt"]}">'
    visible = visible.replace(marker, marker + delivered["comparison"])
    view = {"anchor": "id:auction-help", "offset": 0, "x": 0, "focus": "de"}
    draft = json.loads(envelope(visible, LIVE_ROUTES[1], {"analysis_effort": ["more_time"]}))
    numeric = re.search(r'<form [^>]*data-language-form="([^"]+)"[^>]*>'
                        r'(?:(?!</form>).)*?data-bid-commit', visible, re.S)
    draft["forms"].append({"form": numeric[1], "values": {"choice": ["264"]}})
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
    assert ">264 reizen</button>" in returned
    assert bid_form(returned, 0)["values"]["choice"] == "264"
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
        page = follow(browser, browser.submit(direct_choices(page)["hold"]))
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
    from learning_archive_fixture_helpers import measure_work

    from skatmind.app_web import session_batch_routes as routes

    start = Forms(browser.page(routes.PAGE)).find(routes.PAGE + "/start")
    assert browser.submit(start, analysis_effort="quick")[0] == 303
    if worker := app.session_batch.worker:
        worker.thread.join(60)
    assert app.session_batch.worker is None
    detail = re.search(r'href="(' + route + r'/from-game/auction\d+/[0-9a-f]+)"',
                       browser.page(routes.OVERVIEW))[1]
    with monkeypatch.context() as patch:
        work = measure_work(patch, app.saved_match_analyses.store)
        assert detail + "/overview" in browser.page(detail)
        assert work["admissions"] == 1
        assert work["object_reads"] == 2 * work["indexed_objects_admitted"] + 2
        assert not work["manifest_publications"] and not work["object_publications"]
        work.clear()
        assert detail in browser.page(detail + "/overview")
        assert work["admissions"] == 2 and not work["manifest_publications"]
    wrong = re.sub(r"/auction\d+/", "/pickup/", detail)
    assert browser.request("GET", wrong + "/overview")[0] == 409
    assert browser.request("GET", route + "/result.json")[2] == raw
    controller = automatic_controller(app)
    assert controller.service.update().status == "prepared"
    view = controller.capture()
    assert view.binding.installed.reference.codec_version == 6
    learned = view.base + "/auction/evidence/0/result.json"
    assert browser.request("GET", learned)[2] == raw
    follow(browser, browser.submit(Forms(browser.page(route)).find(SELECTION_ROUTE)))
    assert browser.request("GET", learned)[0] == 409
    assert browser.request("GET", route + "/result.json")[2] == raw


def test_old_conditional_and_new_points_originals_reopen_and_select_independently(
        localized_server, monkeypatch):
    from dataclasses import replace
    from hashlib import sha256

    from archive_comparison_fixture import original_comparisons
    from test_automatic_match_evidence import commit_candidate
    from test_match_workspace_contracts import _definition, _observed_game, _set_game
    from test_whole_match_job import config, finish, restart, submit

    from skatmind.app_web import pickup_review, whole_match_job
    from skatmind.app_web.analysis_controls import pickup_settings
    from skatmind.app_web.match_frontend import import_unified_match_v1
    from skatmind.app_web.saved_match_analyses import archive_store
    from skatmind.automatic_historical_preparation import AUCTION_ADAPTERS, POINTS_ADAPTERS
    from skatmind.automatic_learning_codec import canonical_json, decode_json
    from skatmind.automatic_match_preparation import UnsupportedGeneration
    from skatmind.automatic_mixed_preparation import admit_generation
    from skatmind.bidding import BidAction
    from skatmind.match_bidding import edit_match_bidding
    from skatmind.match_workspace_contracts import create_match_workspace_v1
    from skatmind.match_workspace_persistence_codec import (
        build_match_workspace_persistence_document_v1,
    )

    app = localized_server.app_context
    definition = _definition()
    w = _set_game(create_match_workspace_v1(definition), _observed_game(
        definition, match_position=2, perspective_initial_hand=HAND))
    w = edit_match_bidding(w, 2, 0, BidAction(definition.perspective_player_id, "pass"),
                           expected_revision=w.revision).workspace
    document = build_match_workspace_persistence_document_v1(w)
    active = import_unified_match_v1(app.managed_stateful.root("matches"), handle="a" * 64,
                                     document=document.to_dict())
    app.managed_stateful.activate_match(active)
    d, _, _ = pickup_review.review_input(app, active, pickup_settings("quick"), session=False,
                                         position=2, index=0)
    frozen, = original_comparisons(conditional=True)
    store = archive_store(app, initialize=True)
    assert commit_candidate(store, frozen).status == "saved"
    old = frozen.evidence
    # Frozen on c2975e9, before the points objective existed.
    assert old.identity == "45cb75dd80bc8b464b7f20dbcd6be2fad06910417467a688b60f364fd24f27bc"
    legacy = store.read_evidence(old.identity)
    assert legacy.comparison.decision == replace(d, objective="tournament_net")
    assert [sha256(legacy.download(k)[1]).hexdigest() for k in ("request", "result")] == [
        "100d4f1a00f0f34ce2d5454c3bbb9c5a66412214310844c8286429ba5242d168",
        "32ac8445a19e50656c135977feaf345848e33662c5caf6abe72dabfd8b329e80"]
    controller = automatic_controller(app)
    previous = controller.service.update().generation.recipe
    assert previous.evidence_ids == (old.identity,)
    assert previous.adapter_versions == AUCTION_ADAPTERS
    browser = Browser(localized_server)
    old_route = "/matches/saved-analyses/" + app.saved_match_analyses.token(
        store.snapshot().manifest.space_id, old)
    follow(browser, browser.submit(Forms(browser.page(old_route)).find(SELECTION_ROUTE)))

    page = browser.page("/matches/review/2")
    response = browser.submit(Forms(page).find("/matches/compare-pickup"), analysis_effort="quick")
    app.pickup_reviews["matches"].thread.join(10)
    page = follow(browser, response)
    route = re.search(r'href="(/matches/saved-analyses/[0-9a-f]{64})"', page)[1]
    original = store.read_evidence(app.pickup_reviews["matches"].entry.identity)
    new = original.entry
    assert new.envelope.codec_version == 5 and new.semantic_fingerprint != old.semantic_fingerprint
    assert "this game alone" in page and "expected personal list points" in browser.page(route)
    assert original.comparison.best and original.comparison.status == "complete"
    assert store.snapshot().manifest.current_generation.codec_version == 6
    assert store.snapshot().manifest.excluded_analysis_ids == (old.identity,)
    generation = controller.service.update().generation
    assert generation.recipe.evidence_ids == (new.identity,)
    assert generation.recipe.adapter_versions == POINTS_ADAPTERS
    manifest = store.snapshot().manifest
    old_descriptor = store.read_object(manifest.previous_generation)
    assert admit_generation(old_descriptor, manifest).recipe == previous
    descriptor = store.read_object(manifest.current_generation)
    mixed = decode_json(descriptor.payload)
    mixed["recipe"]["adapter_versions"] = [v.to_dict() for v in AUCTION_ADAPTERS]
    with pytest.raises(UnsupportedGeneration, match="recipe"):
        admit_generation(replace(descriptor, payload=canonical_json(mixed)), manifest)
    learned = controller.capture().base + "/auction/evidence/0/"
    for kind in ("request", "result"):
        raw = original.download(kind)[1]
        assert browser.request("GET", route + f"/{kind}.json")[2] == raw
        assert browser.request("GET", learned + kind + ".json")[2] == raw
        assert browser.request("GET", old_route + f"/{kind}.json")[2] == legacy.download(kind)[1]

    app, active = restart(app, active)
    monkeypatch.setattr(pickup_review, "compare_auction", lambda *a, **k: pytest.fail("rerun"))
    assert automatic_controller(app).service.update().generation == generation
    with app.whole_match.lock:
        whole_match_job.control(app, active, "start", whole_match_job.proof(
            active, None, requested_game=2), game=2, configuration=config(active))
        thread = app.whole_match.worker.thread
    assert finish(app, active, thread)["refs"]["2:auction0"] == ["reused", new.identity]
    series = finish(app, active, submit(app, active))
    assert series["refs"]["2:auction0"] == ["reused", new.identity]
    reopened = archive_store(app).read_evidence(old.identity)
    assert reopened.download("result") == legacy.download("result")
