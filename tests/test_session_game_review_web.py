import json
import re
from urllib.parse import urlsplit

import pytest
from learning_archive_fixture_helpers import measure_work
from test_frontend_language_switching import localized_server as _localized_server
from test_match_recording_recovery_web import follow
from test_recorded_review_navigation import chooser_form, home_chooser
from test_session_recorded_review_web import Browser, Forms, record_live_game

from skatmind.app_web import session_batch_routes as routes
from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE, archive_store
from skatmind.app_web.session_batch import progress_file
from skatmind.automatic_learning_store import StoreConflictError


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def test_native_scope_progress_original_selection_language_and_foreign_return(
        localized_server, monkeypatch):
    import skatmind.app_web.execution as executor

    calls = []
    real = executor.execute
    def counted(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)
    monkeypatch.setattr(executor, "execute", counted)
    app = localized_server.app_context
    browser = Browser(localized_server)
    assert 'href="/sessions"' in browser.page("/live-play")
    record_live_game(browser, play_count=6)
    active = app.managed_stateful.active_session
    original = active.path.read_bytes()
    mode = active.state.capture_mode
    browser.page("/record-after")
    recording = browser.page()
    assert 'action="/sessions/live-start"' not in recording
    assert 'action="/sessions/review-whole-game"' not in recording
    assert 'href="/sessions/decisions"' in recording
    page = follow(browser, browser.submit(chooser_form(home_chooser(browser), "sessions")))
    assert mode == active.state.capture_mode == "live"
    assert 'href="/review/recorded" aria-current="page"' in page
    assert 'action="/sessions/review-whole-game"' not in page
    page = browser.page(re.search(r'href="(/sessions/game-review)"', page)[1])
    start = Forms(page).find(routes.PAGE + "/start")
    assert not calls
    status, _, rejected = browser.submit(start, random_seed="invalid", analysis_effort="quick")
    assert status == 400
    retry = Forms(rejected.decode()).find(routes.PAGE + "/start")
    assert retry["values"]["analysis_effort"] == "quick" and "retry_generation" in retry["values"]
    assert browser.submit(start)[0] == 409 and not calls
    start = retry
    assert browser.submit(start, random_seed="0", objective="played_game_goal")[0] == 303
    if worker := app.session_batch.worker:
        worker.thread.join(120)
    page = browser.page(routes.PAGE)
    watch = re.search(r'data-batch-watch="([^"]+)"', page)[1]
    assert len(calls) == 2
    store = archive_store(app)
    with monkeypatch.context() as patch:
        def forbidden(*args, **kwargs):
            pytest.fail("Status polled the evidence archive.")
        patch.setattr(store, "snapshot", forbidden)
        status, _, raw = browser.request("GET", watch + "/status")
        assert status == 200
        assert json.loads(raw)["processed"] == 2 and json.loads(raw)["phase"] == "finished"
    for page in (browser.page(watch + "/results"), browser.page(routes.OVERVIEW)):
        detail = re.search(r'href="(/sessions/saved-analyses/[^"]+/from-game/[^"]+)"', page)[1]
    other = re.search(r'href="(/sessions/saved-analyses/[^"]+/from-game/5/[^"]+)"', page)[1]
    wrong_token = other.partition("/from-game/")[0] + "/from-game/" + detail.split("/from-game/")[1]
    assert browser.request("GET", wrong_token + "/overview")[0] == 409
    assert "origin" not in Forms(browser.page(wrong_token)).find(SELECTION_ROUTE)["values"]

    def passive(path):
        with monkeypatch.context() as patch:
            work = measure_work(patch, store)
            html = browser.page(path)
            if path == detail:
                # The saved original rereads every byte at delivery and pins the report/source.
                assert work["admissions"] == 1 and work["retained_results_loaded"] == 2
                assert work["object_reads"] == 2 * work["indexed_objects_admitted"] + 2
            else:
                assert work["admissions"] == 2 and work["retained_results_loaded"] == 4
            assert not work["manifest_publications"] and not work["object_publications"]
            return html

    page = passive(detail)
    downloads = {r: browser.request("GET", r)[2] for r in re.findall(
        r'href="([^"]+/(?:request|result).json)"', page)}
    assert len(downloads) == 2
    progress = progress_file(app, active)
    checkpoint = progress.path.read_bytes()
    assert progress.read()["settings"]["requested_worlds"] == 25
    follow(browser, browser.submit(Forms(browser.page("/settings")).find(
        "/actions/profile/preferences"), analysis_effort="more_time"))
    fresh = Forms(browser.page(routes.PAGE)).find(routes.PAGE + "/start")
    assert fresh["values"]["analysis_effort"] == "more_time"
    assert progress.path.read_bytes() == checkpoint and len(calls) == 2
    service = AutomaticMatchLearningServiceV1.open(app)
    previous = service.update().generation
    former_delivery = service.capture_delivery()
    assert len(previous.recipe.evidence_ids) == 2
    stale = Forms(page).find(SELECTION_ROUTE)
    assert browser.submit(stale)[0] == 409
    page = follow(browser, browser.submit(Forms(browser.page(detail)).find(SELECTION_ROUTE)))
    assert Forms(page).find(SELECTION_ROUTE)["values"]["choice"] == "include"
    assert service.inspect().status == "excluded"
    with pytest.raises(StoreConflictError):
        service.validate_final_delivery(former_delivery)
    assert len(service.update().generation.recipe.evidence_ids) == 1
    overview = re.search(r'href="([^"]+/overview)"', page)[1]
    returned = passive(overview)
    returned = follow(browser, browser.submit(Forms(returned).find("/actions/profile/language"),
                                              language="de"))
    recording_return = urlsplit(re.search(r'href="([^"]+/recording#[^"]+)"', returned)[1]).path
    review_return = re.search(r'href="([^"]+/review)"', returned)[1]
    assert 'id="recorded-decisions"' in passive(review_return)
    assert 'id="session-recording"' in passive(recording_return)
    page = follow(browser, browser.submit(Forms(browser.page(detail)).find(SELECTION_ROUTE)))
    assert Forms(page).find(SELECTION_ROUTE)["values"]["choice"] == "exclude"
    assert service.update().generation.recipe.evidence_ids == previous.recipe.evidence_ids
    assert active.path.read_bytes() == original and len(calls) == 2
    copy = active.path.with_suffix(".copy")
    copy.write_bytes(original)
    copy.replace(active.path)
    for path in (overview, recording_return, review_return, watch + "/status"):
        assert browser.request("GET", path)[0] == 409
    for route, expected in downloads.items():
        status, _, raw = browser.request("GET", route)
        assert status == 200 and raw == expected


def test_signed_return_requires_the_rendered_row_and_current_authority(
        localized_server, monkeypatch):
    from test_automatic_learning_delivery_receipt import rewrite_same_metadata
    from test_automatic_match_learning_evidence import forbid_execution

    from skatmind.app_web.session_batch_web import original
    from skatmind.automatic_learning_io import object_path

    app = localized_server.app_context
    browser = Browser(localized_server)
    record_live_game(browser, play_count=1)
    active = app.managed_stateful.active_session
    start = Forms(browser.page(routes.PAGE)).find(routes.PAGE + "/start")
    assert browser.submit(start, analysis_effort="quick", objective="played_game_goal")[0] == 303
    if worker := app.session_batch.worker:
        worker.thread.join(120)
    assert app.session_batch.worker is None
    progress = progress_file(app, active)
    state = progress.read()
    store = archive_store(app)
    entry, = store.snapshot().manifest.evidence
    forbid_execution(monkeypatch)
    detail = re.search(r'href="([^"]+/from-game/1/[^"]+)"', browser.page(routes.OVERVIEW))[1]
    saved = detail.split("/from-game/")[0]
    back = detail + "/overview"
    notice = active.evidence_notice
    for bad in (detail.replace("/from-game/1/", "/from-game/5/"),
                detail[:-1] + ("0" if detail[-1] != "0" else "1")):
        page = browser.page(bad)
        assert 'id="saved-analysis"' in page and bad + "/overview" not in page
        assert "origin" not in Forms(page).find(SELECTION_ROUTE)["values"]
        status, _, raw = browser.request("GET", bad + "/overview")
        assert status == 409 and saved.encode() in raw

    # Keep the run, token and evidence reference, but make the frozen request
    # incompatible with the row. A signature is not a substitute for projection.
    progress.write(dict(state, settings={**state["settings"], "random_seed": 1}))
    assert browser.request("GET", back)[0] == 409
    assert "origin" not in Forms(browser.page(detail)).find(SELECTION_ROUTE)["values"]
    token = routes.ORIGIN.fullmatch(detail)["token"]
    mismatched = original(active, progress.read(), entry, "1", token)
    assert browser.request("GET", mismatched + "/overview")[0] == 409
    progress.write(state)
    assert detail in browser.page(back)

    handler = localized_server.RequestHandlerClass
    send = handler._send_bytes
    def reject_at_delivery(path, change):
        reached = []
        def intervene(self, status, content, **kwargs):
            if self.path == path and status == 200:
                reached.append(True)
                change()
            return send(self, status, content, **kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(handler, "_send_bytes", intervene)
            status, _, raw = browser.request("GET", path)
        assert reached == [True] and status == 409
        # The common language form may retain the failed path as its return_to.
        assert not re.search(rb'href="[^"]*/from-game/', raw)
        assert b'id="saved-analysis"' not in raw and b"<tbody>" not in raw
        assert SELECTION_ROUTE.encode() not in raw
        assert active.evidence_notice is notice

    # The same reference set must still belong to this precise result revision.
    reject_at_delivery(back, lambda: progress.write(dict(
        state, refs={"1:1": ["reused", entry.identity]})))
    progress.write(state)
    def advance_epoch():
        coordinator = notice[0].coordinator
        with coordinator.lock:
            coordinator.owner.accepted_write(active.path.name)
    reject_at_delivery(detail, advance_epoch)
    assert 'id="saved-analysis"' in browser.page(saved)
    reject_at_delivery(detail, lambda: progress.write(dict(state, run="e" * 64)))
    assert browser.request("GET", back)[0] == 409
    assert "origin" not in Forms(browser.page(detail)).find(SELECTION_ROUTE)["values"]
    progress.write(state)
    dependency = object_path(store.root, store.snapshot().manifest.sources[0].object_ref)
    reject_at_delivery(back, lambda: rewrite_same_metadata(dependency))
    for path in (back, detail + "/recording", detail + "/review", detail, saved + "/result.json"):
        assert browser.request("GET", path)[0] == 409
