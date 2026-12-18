"""A direct result owns its recording return independently of any batch checkpoint."""

import re
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest
from test_frontend_language_switching import localized_server as _localized_server
from test_language_switch_context import switch
from test_match_recording_recovery_web import follow
from test_match_rollout_web import form, open_alex
from test_session_recorded_review_web import Browser, Forms, record_live_game

import skatmind.recommendation_workflow as workflow
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE, archive_store


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def recording_links(html):
    return re.findall(r'href="([^"]+#match-(?:recording|play-\d+))"', html)


def test_foreign_direct_links(localized_server):
    from test_match_recording_recovery_web import entry_action
    from test_match_review_players import (
        build_match_workspace_persistence_document_v1,
        participant_recording,
        save_match_workspace_file_v1,
    )

    managed = localized_server.app_context.managed_stateful
    with direct_result(localized_server, "matches") as (browser, route, _, _, path):
        links = recording_links(browser.page(route))
        assert len(links) == 4
        copy = path.with_name("same-title.json")
        title = managed.active_match.workspace.match_definition.title
        workspace = participant_recording(title=title)
        save_match_workspace_file_v1(copy, build_match_workspace_persistence_document_v1(workspace),
                                     expected_content_fingerprint=None)
        before = copy.read_bytes()
        old = managed.active_match
        forms = Forms(browser.page("/matches")).forms
        follow(browser, browser.submit(next(f for f in forms if f["action"] == "/matches/open"
                                            and f["values"]["handle"] != old.handle)))
        other = managed.active_match
        assert other is not old and other.path == copy
        page = browser.page("/matches/position/1")
        follow(browser, browser.submit(entry_action(page, 3, rewind=True)))
        preview = other.recovery.preview
        assert preview is not None
        other.live.configure("quick")
        generation = other.position_generation
        feedback = other.operation_feedback.attempt
        review = (other.selected_review_decision, other.review_decision_generation,
                  other.review_selection_native_ready, other.review_selection_pending)
        for link in links:
            assert browser.request("GET", urlsplit(link).path)[0] == 409
            assert managed.active_match is other and other.position_generation == generation
            assert other.selected_position == 1 and other.live.effort == "quick"
            assert other.recovery.preview is preview
            assert other.operation_feedback.attempt is feedback
            assert (other.selected_review_decision, other.review_decision_generation,
                    other.review_selection_native_ready, other.review_selection_pending) == review
        assert copy.read_bytes() == before


@pytest.mark.parametrize("change", ("replace", "clear", "delivery"))
def test_direct_target_and_lifetime(localized_server, change):
    with direct_result(localized_server, "matches") as (browser, route, _, _, path):
        active = localized_server.app_context.managed_stateful.active_match
        links = recording_links(browser.page(route))
        assert len(links) == 4
        correction = urlsplit(links[-1]).path
        assert "/play-3/" in correction
        browser.page("/matches/position/1")
        for forged in (correction.replace("/play-3/", "/play-2/"),
                       correction.replace("/return/2/", "/return/1/"),
                       correction.replace(route, "/matches/reports/" + "a" * 64)):
            assert browser.request("GET", forged)[0] == 409
            assert active.selected_position == 1
        for link in links:
            target = urlsplit(link)
            assert f'id="{target.fragment}"' in browser.page(target.path)
            assert active.selected_position == 2
        copy = path.with_suffix(".copy")
        copy.write_bytes(path.read_bytes())
        if change == "delivery":
            handler = localized_server.RequestHandlerClass
            send = handler._send_bytes

            def replace_before_commit(self, status, content, **kwargs):
                if status == 200:
                    copy.replace(path)
                return send(self, status, content, **kwargs)

            with patch.object(handler, "_send_bytes", replace_before_commit):
                assert browser.request("GET", correction)[0] == 409
            assert not copy.exists()
        elif change == "clear":
            active.capture.report_store.clear()
        else:
            copy.replace(path)
        for link in links:
            assert browser.request("GET", urlsplit(link).path)[0] == 409


@contextmanager
def direct_result(server, family):
    app = server.app_context
    if family == "sessions":
        browser = Browser(server)
        record_live_game(browser, play_count=6)
        path = app.managed_stateful.active_session.path
        selections = re.findall(r'href="(/sessions/decisions/[0-9a-f]{64})"',
                                browser.page("/sessions/decisions"))
        first, fifth = selections
        selected = browser.page(fifth)
        native = Forms(selected).find("/sessions/review-whole-game")
    else:
        browser, path, selected = open_alex(server)
        first = fifth = None
        native = form(selected)
    before = path.read_bytes()
    with patch.object(workflow, "evaluate_whole_game_rollout_v1",
                      wraps=workflow.evaluate_whole_game_rollout_v1) as evaluate:
        status, headers, _ = browser.submit(native, objective="played_game_goal",
                                            analysis_effort="quick")
        assert status == 303 and evaluate.call_count == 1
        route = headers["location"]
        if fifth:
            assert route == fifth + "#session-rollout-result"
        page = browser.page(urlsplit(route).path)
        selection = Forms(page).find(SELECTION_ROUTE)
        token = selection["values"]["analysis"]
        assert selection["values"]["origin"].startswith("direct:")
        original = f"/{family}/saved-analyses/{token}"
        def downloads():
            result = []
            for kind in ("request", "result"):
                status, _, raw = browser.request("GET", f"{original}/{kind}.json")
                assert status == 200
                result.append(raw)
            return result
        saved = downloads()
        yield browser, route, first, fifth, path
        assert saved == downloads() and path.read_bytes() == before and evaluate.call_count == 1


@pytest.mark.parametrize("family", ("sessions", "matches"))
def test_direct_learning_choice_round_trip_replaced_file_and_exact_return(
        localized_server, family, monkeypatch):
    from learning_archive_fixture_helpers import measure_work

    app = localized_server.app_context
    with direct_result(localized_server, family) as (browser, route, first, fifth, path):
        store = archive_store(app)
        entry, = store.snapshot().manifest.evidence
        page = browser.page(urlsplit(route).path)
        for language, membership in (("de", (entry.identity,)), ("en", ())):
            page = switch(browser, page, language)
            with monkeypatch.context() as observe:
                work = measure_work(observe, store)
                response = browser.submit(Forms(page).find(SELECTION_ROUTE))
                assert response[1].get("location") == route
                assert work["admissions"] == work["retained_results_loaded"] == 1
                assert work["manifest_publications"] == 1
                work.clear()
                page = follow(browser, response)
                assert not work["manifest_publications"] and not work["object_publications"]
                if fifth:
                    assert work["admissions"] == work["retained_results_loaded"] == 1
                    assert work["object_reads"] == 4
            assert f'lang="{language}"' in page
            assert store.snapshot().manifest.excluded_analysis_ids == membership
            if fifth:
                assert f'href="{fifth}#recorded-decision-5"' in page
                label = re.search(r'<p id="recorded-decision-5"[^>]*>(.*?)</p>', page)[1]
                with monkeypatch.context() as observe:
                    work = measure_work(observe, store)
                    selected = browser.page(first)
                    assert work["admissions"] == work["retained_results_loaded"] == 1
                    assert work["object_reads"] == 4
                    assert not work["manifest_publications"] and not work["object_publications"]
                assert 'id="recorded-decision-1"' in selected
                assert 'id="recorded-decision-5"' not in selected
                assert '</strong><br>' + label + '</p>' in selected
                target = re.search(r'class="recorded-review-source".*?href="([^"]+)"',
                                   selected, re.S)[1]
                assert target == fifth + "#recorded-decision-5"
                page = browser.page(urlsplit(target).path)
                assert 'id="recorded-decision-5"' in page
            else:
                back = recording_links(page)[0]
                assert back.startswith(route + "/return/2/recording/")
                assert 'id="match-recording"' in browser.page(urlsplit(back).path)
                page = browser.page(route)
        stale = Forms(page).find(SELECTION_ROUTE)
        before = store.snapshot().manifest
        for invalid in ("direct:" + "0" * 64, "/matches/review/1"):
            assert browser.submit(stale, origin=invalid)[0] == 409
        copy = path.with_suffix(".copy")
        copy.write_bytes(path.read_bytes())
        validate = store._validate_update
        def replace_after_validation(*args):
            admitted = validate(*args)
            copy.replace(path)
            return admitted
        with patch.object(store, "_validate_update", replace_after_validation):
            assert browser.submit(stale)[0] == 409
        assert not copy.exists()
        assert store.snapshot().manifest == before
        if first:
            from test_unified_local_app_managed_items import _save_session
            _save_session(path.with_name("foreign.json"), session_id="other-session")
            previous = app.managed_stateful.active_session
        else:
            from test_unified_local_app_managed_items import _save_match
            previous = app.managed_stateful.active_match
            _save_match(path.with_name("foreign.json"))
        forms = Forms(browser.page("/" + family)).forms
        follow(browser, browser.submit(next(f for f in forms if f["action"] == f"/{family}/open"
                                            and f["values"]["handle"] != previous.handle)))
        assert browser.submit(stale)[0] == 409 and store.snapshot().manifest == before


def test_decision_delivery_cannot_discard_newer_execution_or_notice(localized_server, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from skatmind.app_web import session_batch_web

    app = localized_server.app_context
    browser = Browser(localized_server)
    record_live_game(browser)
    active = app.managed_stateful.active_session
    first, fifth = re.findall(r'href="(/sessions/decisions/[0-9a-f]{64})"',
                              browser.page("/sessions/decisions"))
    review = "/sessions/review-decision"
    assert browser.submit(Forms(browser.page(first)).find(review))[0] == 303
    next_form = Forms(browser.page(fifth)).find(review)
    validate = session_batch_web.validate_saved_delivery
    reached, release = Event(), Event()
    def pause(*args, **kwargs):
        validate(*args, **kwargs)
        reached.set()
        assert release.wait(60)
    monkeypatch.setattr(session_batch_web, "validate_saved_delivery", pause)
    with ThreadPoolExecutor(1) as pool:
        stale = pool.submit(browser.request, "GET", first)
        try:
            assert reached.wait(60)
            assert browser.submit(next_form)[0] == 303
            current, notice = active.execution, active.evidence_notice
            assert notice[1] == "saved" and notice[0].decision.checkpoint.decision_index == 5
        finally:
            release.set()
        status, _, raw = stale.result(timeout=60)
    assert status == 409 and b"/learning/analysis-selection" not in raw
    assert active.execution is current and active.evidence_notice is notice
    selection = Forms(browser.page(fifth)).find(SELECTION_ROUTE)
    assert selection["values"]["origin"].startswith("direct:")
    path = "/sessions/saved-analyses/" + selection["values"]["analysis"] + "/result.json"
    assert browser.request("GET", path)[2] == current.result_json_bytes
