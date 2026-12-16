"""Live artifacts must still belong to the addressed execution when headers commit."""

import re
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import pytest
from test_analysis_download_details import assert_delivery, session_downloads
from test_batch_selection_publication import foreign
from test_frontend_language_switching import localized_server as _localized_server
from test_historical_game import build_historical_input
from test_learning_direct_entry_web import saved_bytes
from test_match_historical_analysis import _strict_workspace
from test_match_recording_recovery_web import follow, operation_form
from test_match_rollout_web import form, open_alex
from test_recorded_decision_context_web import record_context_match
from test_session_recorded_review_web import Browser, Forms, record_live_game, review_first
from test_session_transitions import _complete_retrospective_session
from test_unified_local_app_web import _assert_bound_get_routes
from whole_game_review_fixtures import activate_saved_opening

import skatmind.api.v1.session as session_api
from skatmind.app_web import execution
from skatmind.app_web.session_frontend import import_guided_session_v1
from skatmind.app_web.translation_catalog import translate_frontend_message_v1 as text
from skatmind.match_analysis_exports import build_match_report_result_export_v1
from skatmind.match_analysis_report_source_export import (
    build_match_analysis_report_source_export_v1,
    serialize_match_analysis_report_source_export_v1,
)
from skatmind.match_workspace_persistence import save_match_workspace_file_v1
from skatmind.match_workspace_persistence_codec import build_match_workspace_persistence_document_v1


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def rejected(browser, path, status=409):
    code, headers, body = browser.request("GET", path)
    assert code == status and "content-disposition" not in headers
    assert headers["content-type"].startswith("text/html") and b"</html>" in body


def exact(browser, downloads):
    for path, raw in downloads.items():
        name = path.rsplit("/", 1)[1]
        for route in (path, "/sessions/downloads/" + name):
            assert_delivery(browser, route, raw, "skatmind-session-" + name)


def rollout(browser):
    return follow(browser, browser.submit(Forms(browser.page()).find("/sessions/review-whole-game"),
        objective="played_game_goal", settings_mode="custom", requested_worlds="1"))


@pytest.mark.parametrize("change", ["switch", "replace", "unverifiable"])
def test_recording_download_retains_recorded_delivery_guard(localized_server, change):
    client = Browser(localized_server)
    app = localized_server.app_context
    active, _ = activate_saved_opening(localized_server)
    route = "/sessions/downloads/session.json"
    original = active.path.read_bytes()
    filename = "skatmind-managed-session.json"
    with patch.object(execution, "execute", wraps=execution.execute) as calls:
        assert_delivery(client, route, original, filename)
        assert not calls.called
        follow(client, client.submit(Forms(client.page()).find("/sessions/review-decision")))
        assert active.recorded_review_source is not None and calls.call_count == 1
        assert_delivery(client, route, original, filename)
        assert client.request("GET", route, headers={"Cookie": ""})[0] == 403
        other = foreign(active, "sessions")
        form = next(f for f in Forms(client.page("/sessions")).forms
                    if f["action"] == "/sessions/open" and f["values"]["handle"] != active.handle)
        before = saved_bytes(app.managed_home.root)
        handler = localized_server.RequestHandlerClass
        send = handler._send_bytes
        captured = []

        def invalidate(self, status, content, **kwargs):
            if self.path == route and status == 200:
                captured.append(content)
                if change == "switch":
                    assert client.submit(form)[0] == 303
                else:
                    replacement = other.read_bytes() if change == "replace" else b"{}\n"
                    active.path.write_bytes(replacement)
                    before[active.path.relative_to(app.managed_home.root)] = replacement
            return send(self, status, content, **kwargs)

        with patch.object(handler, "_send_bytes", invalidate):
            rejected(client, route)
        assert captured == [original] and calls.call_count == 1
        assert saved_bytes(app.managed_home.root) == before
        if change == "switch":
            assert app.managed_stateful.active_session.path == other


@pytest.mark.parametrize("whole", [False, True])
@pytest.mark.parametrize("signed,kind,locale", [
    (False, "request", "en"), (False, "result", "de"),
    (True, "request", "de"), (True, "result", "en"),
])
def test_changed_recorded_download_offers_session_reload(
    localized_server, whole, signed, kind, locale,
):
    client = Browser(localized_server)
    active, _ = activate_saved_opening(localized_server)
    if whole:
        page = rollout(client)
        links = session_downloads(page, active.rollout_execution, rollout=True)
    else:
        page = follow(client, client.submit(Forms(client.page()).find("/sessions/review-decision")))
        links = session_downloads(page, active.execution)
    link, = [route for route in links if route.endswith(kind + ".json")]
    route = link if signed else "/sessions/downloads/" + link.rsplit("/", 1)[1]
    document = active.document
    foreign(active, "sessions").replace(active.path)
    root = localized_server.app_context.managed_home.root
    before = saved_bytes(root)
    with patch.object(execution, "execute", wraps=execution.execute) as calls:
        status, headers, raw = client.request("GET", route, headers={"Accept-Language": locale})
        assert not calls.called
    assert status == 409 and "content-disposition" not in headers
    body = raw.decode()
    assert text(locale, "validation.recorded_review.source_changed") in body
    assert text(locale, "common.action.reload") in body
    assert Forms(body).find("/sessions/reload")["values"]["managed_handle"] == active.handle
    assert active.execution is active.rollout_execution is None
    assert active.recorded_review_source is active.rollout_review_source is None
    assert active.document is document and saved_bytes(root) == before


def test_current_position_shares_recording_freshness_with_retained_rollout(localized_server):
    client = Browser(localized_server)
    record_live_game(client, play_count=4)
    active = localized_server.app_context.managed_stateful.active_session
    page = follow(client, client.submit(Forms(client.page()).find("/sessions/analyze")))
    position = session_downloads(page, active.execution)
    page = rollout(client)
    assert active.recorded_review_source is None and active.rollout_review_source is not None
    assert session_downloads(page, active.execution) == position
    exact(client, position)
    active.path.write_bytes(b"{}\n")
    status, headers, body = client.request("GET", "/sessions/downloads/result.json")
    assert status == 409 and "content-disposition" not in headers
    assert text("en", "validation.recorded_review.source_changed") in body.decode()
    assert active.execution is active.rollout_execution is None
    assert active.path.read_bytes() == b"{}\n"


def test_invalid_identity_cannot_trigger_recovery_for_changed_current_session(localized_server):
    client = Browser(localized_server)
    app = localized_server.app_context
    record_live_game(client, play_count=4)
    page, _ = review_first(client)
    foreign_links = session_downloads(page, app.managed_stateful.active_session.execution)
    active, _ = activate_saved_opening(localized_server)
    page = follow(client, client.submit(Forms(client.page()).find("/sessions/review-decision")))
    old = session_downloads(page, active.execution)
    page = follow(client, client.submit(Forms(page).find("/sessions/review-decision")))
    current, source = active.execution, active.recorded_review_source
    request, _ = session_downloads(page, current)
    assert client.submit(Forms(page).find("/sessions/review-decision"), hand="invalid")[0] == 400
    feedback = app.form_feedback.current("sessions", active_identity=active)
    assert feedback is not None
    active.path.write_bytes(b"{}\n")
    before = saved_bytes(app.managed_home.root)
    for link in (*foreign_links, *old, request.replace("request", "result"),
                 re.sub("[a-f0-9]{64}", "0" * 64, request)):
        status, headers, raw = client.request("GET", link)
        assert status == 409 and "content-disposition" not in headers
        assert 'action="/sessions/reload"' not in raw.decode()
        assert active.execution is current and active.recorded_review_source is source
        assert app.form_feedback.current("sessions", active_identity=active) is feedback
    assert saved_bytes(app.managed_home.root) == before


def test_generated_links_are_slot_and_kind_specific(localized_server):
    server = localized_server
    active, _ = activate_saved_opening(server)
    client = Browser(server)
    page = follow(client, client.submit(Forms(client.page()).find("/sessions/review-decision")))
    ordinary = session_downloads(page, active.execution)
    page = rollout(client)
    other = session_downloads(page, active.rollout_execution, rollout=True)
    assert session_downloads(page, active.execution) == ordinary
    root = server.app_context.managed_home.root
    before = saved_bytes(root)
    for locale in ("en", "de"):
        status, _, raw = client.request("GET", "/sessions/current",
                                        headers={"Accept-Language": locale})
        assert status == 200 and f'lang="{locale}"' in raw.decode()
        assert session_downloads(raw.decode(), active.execution) == ordinary
        assert session_downloads(raw.decode(), active.rollout_execution, rollout=True) == other
        exact(client, ordinary | other)
    request, result = ordinary
    malformed = re.sub("[a-f0-9]{64}", "x", request)
    _assert_bound_get_routes(client, [*ordinary, *other], malformed)
    for invalid in (request.replace("request", "result"),
                    result.replace("result", "rollout-result"),
                    re.sub("[a-f0-9]{64}", "0" * 64, request)):
        rejected(client, invalid)
    rejected(client, request + "/extra", 404)
    assert client.request("GET", request + "?extra=1")[0] == 403
    assert client.request("GET", request, headers={"Cookie": ""})[0] == 403
    assert saved_bytes(root) == before
    page = follow(client, client.submit(Forms(page).find("/sessions/review-decision")))
    current = session_downloads(page, active.execution)
    assert list(current.values()) == list(ordinary.values())
    for old in ordinary:
        rejected(client, old)
    exact(client, current | other)
    page = rollout(client)
    for old in other:
        rejected(client, old)
    before = saved_bytes(root)
    copy = active.path.with_suffix(".copy")
    copy.write_bytes(active.path.read_bytes())
    copy.replace(active.path)
    exact(client, current | session_downloads(page, active.rollout_execution, rollout=True))
    assert saved_bytes(root) == before


def test_current_position_edit_and_another_recording(localized_server):
    app = localized_server.app_context
    client = Browser(localized_server)
    _, plays = record_live_game(client, play_count=4)
    first = app.managed_stateful.active_session
    page, _ = review_first(client)
    old = session_downloads(page, first.execution)
    page = follow(client, client.submit(Forms(page).find("/sessions/analyze")))
    current = session_downloads(page, first.execution)
    for link in old:
        rejected(client, link)
    exact(client, current)
    page = follow(client, client.submit(Forms(page).find("/sessions/analyze")))
    repeated = session_downloads(page, first.execution)
    assert list(current.values())[0] == first.execution.request_json_bytes
    for link in current:
        rejected(client, link)
    client.command("record_play", card=plays[4]["card"])
    for link in repeated:
        rejected(client, link)
    page, _ = review_first(client)
    old = session_downloads(page, first.execution)
    second, _ = activate_saved_opening(localized_server)
    page = follow(client, client.submit(Forms(client.page()).find("/sessions/review-decision")))
    latest = session_downloads(page, second.execution)
    assert all(a != b for a, b in zip(old.values(), latest.values(), strict=True))
    for link in old:
        rejected(client, link)
    exact(client, latest)


def historical(server, client, family):
    managed = server.app_context.managed_stateful
    if family == "sessions":
        state = _complete_retrospective_session(build_historical_input())
        active = import_guided_session_v1(managed.root(family), handle="a" * 64,
            document=session_api.build_session_persistence_document(state).value.to_dict())
        managed.activate_session(active)
        def execute():
            page = follow(client, client.submit(Forms(client.page()).find("/sessions/review"),
                settings_mode="custom", search_review="true", sample_count="1"))
            return session_downloads(page, active.execution)
        old = execute()
        routes = execute()
        for link in old:
            rejected(client, link)
        exact(client, routes)
        return active, routes
    path = managed.root(family) / "complete.json"
    save_match_workspace_file_v1(path, build_match_workspace_persistence_document_v1(
        _strict_workspace()), expected_content_fingerprint=None)
    follow(client, client.submit(Forms(client.page("/matches")).find("/matches/open")))
    page = follow(client, client.submit(operation_form(client.page("/matches/review/3"),
                                                        "analyze_historical_game")))
    active = managed.active_match
    report, = active.capture.report_store.list()
    artifact = build_match_report_result_export_v1(report)
    route, = re.findall(r'href="(/matches/api/v1/reports/[^"]+)"', page)
    assert_delivery(client, route, artifact.to_bytes(), artifact.filename)
    return active, {route: artifact.to_bytes()}


@pytest.mark.parametrize("family", ["matches", "sessions"])
def test_historical_canonical_source_at_commit(localized_server, family):
    client = Browser(localized_server)
    active, routes = historical(localized_server, client, family)
    copy = active.path.with_suffix(".copy")
    copy.write_bytes(active.path.read_bytes())
    copy.replace(active.path)
    for link, raw in routes.items():
        assert client.request("GET", link)[2] == raw
    replacement = foreign(active, family)
    handler = localized_server.RequestHandlerClass
    send = handler._send_bytes

    def change(self, status, *args, **kwargs):
        if status == 200 and self.path in routes:
            replacement.replace(active.path)
        return send(self, status, *args, **kwargs)

    with patch.object(handler, "_send_bytes", change):
        rejected(client, next(iter(routes)))
    assert not replacement.exists()


def test_direct_strategy_source_cannot_outlive_report_store(localized_server):
    client = Browser(localized_server)
    record_context_match(client)
    page = follow(client, client.submit(operation_form(client.page("/matches/review/1"),
                                                       "analyze_decision")))
    active = localized_server.app_context.managed_stateful.active_match
    report, = active.capture.report_store.list()
    result, source = re.findall(r'href="(/matches/api/v1/reports/[^"]+)"', page)
    expected = serialize_match_analysis_report_source_export_v1(
        build_match_analysis_report_source_export_v1(report))
    assert client.request("GET", source)[2] == expected
    artifact = build_match_report_result_export_v1(report)
    assert client.request("GET", result)[2] == artifact.to_bytes()
    handler = localized_server.RequestHandlerClass
    send = handler._send_bytes

    def clear(self, status, *args, **kwargs):
        if self.path == source and status == 200:
            with active.capture.lock:
                # Even reinstating the very same object does not restore a cleared lifetime.
                active.capture.report_store.clear()
                active.capture.report_store.add(report)
        return send(self, status, *args, **kwargs)

    with patch.object(handler, "_send_bytes", clear):
        rejected(client, source)


def live(server, family):
    if family == "sessions":
        active, _ = activate_saved_opening(server)
        client = Browser(server)
        page = rollout(client)
        links = session_downloads(page, active.rollout_execution, rollout=True)
        return client, active.lock, Forms(page).find("/sessions/reload"), links
    client, _, page = open_alex(server)
    page = follow(client, client.submit(form(page), settings_mode="custom",
                                        requested_worlds="1", objective="played_game_goal"))
    links = {route: client.request("GET", route)[2] for route in
             re.findall(r'href="(/matches/api/v1/reports/[^"]+)"', page)}
    assert len(links) == 2
    active = server.app_context.managed_stateful.active_match
    return client, active.capture.lock, Forms(page).find("/matches/api/v1/reload"), links


@pytest.mark.parametrize("family,latest", [("matches", False), ("sessions", False),
                                            ("sessions", True)])
def test_reload_before_header_commit(localized_server, family, latest):
    client, _, reload, links = live(localized_server, family)
    route = "/sessions/downloads/rollout-request.json" if latest else next(iter(links))
    handler = localized_server.RequestHandlerClass
    send = handler._send_bytes
    observed = []

    def invalidate(self, status, *args, **kwargs):
        if self.path == route and status == 200:
            observed.append(client.submit(reload)[0])
        return send(self, status, *args, **kwargs)

    with patch.object(handler, "_send_bytes", invalidate):
        rejected(client, route)
    assert observed == [303]


@pytest.mark.parametrize("family", ["sessions", "matches"])
def test_reload_serializes_at_headers_but_not_body(localized_server, family):
    client, lock, reload, links = live(localized_server, family)
    route, expected = list(links.items())[-1]
    handler = localized_server.RequestHandlerClass
    end = handler.end_headers
    headers, proceed, body, release = (Event() for _ in range(4))

    def commit(self):
        if self.path != route:
            return end(self)
        headers.set()
        assert proceed.wait(30)
        end(self)
        write = self.wfile.write

        def delayed(raw):
            body.set()
            assert release.wait(30)
            return write(raw)
        self.wfile.write = delayed

    with patch.object(handler, "end_headers", commit), ThreadPoolExecutor(2) as pool:
        download = pool.submit(client.request, "GET", route)
        try:
            assert headers.wait(30)
            assert not lock.acquire(blocking=False)
            mutation = pool.submit(client.submit, reload)
            proceed.set()
            assert body.wait(30)
            assert mutation.result(timeout=25)[0] == 303
        finally:
            proceed.set()
            release.set()
        status, response, raw = download.result(timeout=30)
        assert status == 200 and "content-disposition" in response and raw == expected
