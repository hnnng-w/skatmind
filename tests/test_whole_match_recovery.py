"""Publication, acknowledgement and comparison delivery have distinct boundaries."""

import json
import re
from threading import Event

import pytest
from test_frontend_language_switching import localized_server as _localized_server
from test_language_view_continuity import return_data
from test_match_recording_recovery_web import follow
from test_match_rollout_web import open_alex
from test_session_recorded_review_web import Forms
from test_task_first_language_preservation import enhanced_switch, envelope
from test_whole_match_job import finish, restart, submit

import skatmind.application.execution as executor
import skatmind.recommendation_workflow as workflow
from skatmind.app_web.saved_match_analyses import archive_store
from skatmind.app_web.stateful_localization import text
from skatmind.app_web.whole_match_job import progress_file
from skatmind.app_web.whole_match_routes import OVERVIEW, PAGE


@pytest.fixture
def server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


@pytest.fixture
def work(monkeypatch):
    calls, evaluations = [], []
    execute = executor.execute_application_invocation
    evaluate = workflow.evaluate_whole_game_rollout_v1

    def application(invocation, **kwargs):
        calls.append(re.search(r":position:(\d+):decision:(\d+)$",
                               invocation.input_reference).groups())
        return execute(invocation, **kwargs)

    def rollout(*args, **kwargs):
        evaluations.append(calls[-1])
        return evaluate(*args, **kwargs)

    monkeypatch.setattr(executor, "execute_application_invocation", application)
    monkeypatch.setattr(workflow, "evaluate_whole_game_rollout_v1", rollout)

    def check(*decisions):
        assert calls == evaluations == [("2", str(d)) for d in decisions]
        calls.clear()
        evaluations.clear()

    yield check
    check()


def timeout_once(patch):
    evaluate = workflow.evaluate_whole_game_rollout_v1
    ticks = iter(range(0, 1000000, 100))

    def timed(*args, **kwargs):
        patch.setattr(workflow, "evaluate_whole_game_rollout_v1", evaluate)
        return evaluate(*args, clock=lambda: next(ticks), **kwargs)

    patch.setattr(workflow, "evaluate_whole_game_rollout_v1", timed)


@pytest.mark.parametrize("outcome", ("timeout", "complete", "acknowledged", "pending"))
def test_saving_projection_and_explicit_recovery(server, monkeypatch, work, outcome):
    mixed = outcome == "pending"
    client, path, _ = open_alex(server, count=6 if mixed else 3)
    recording = path.read_bytes()
    app = server.app_context
    active = app.managed_stateful.active_match
    progress = progress_file(app, active)
    store = archive_store(app, initialize=True)
    commit = store.update_manifest
    ready, release = Event(), Event()

    def publish(*args, **kwargs):
        if not ready.is_set():
            ready.set()
            assert release.wait(90)
            if mixed:
                raise OSError("Unpublished, still pending")
            result = commit(*args, **kwargs)
            assert result.status == "saved"
            if outcome != "acknowledged":
                raise OSError("Interrupted before acknowledgement")
            return result
        return commit(*args, **kwargs)

    with monkeypatch.context() as patch:
        if outcome != "complete":
            timeout_once(patch)
        patch.setattr(store, "update_manifest", publish)
        thread = submit(app, active)
        try:
            assert ready.wait(90)
            intent = progress.read()
            tag, identity = intent["refs"]["2:3"]
            assert tag == "saving" and not store.snapshot().manifest.evidence
            page = client.page(OVERVIEW)
            assert text("en", "whole_review.match_absent") in page
            initial = re.search(r'data-revision="([^"]+)"', page)[1]
            watch = re.search(r'data-batch-watch="([^"]+)"', page)[1]
            code, headers, body = client.request("GET", watch + "/results")
            assert code == 200 and headers["x-result-revision"] == initial
            assert b"/from-review/" not in body
            with monkeypatch.context() as cheap:
                cheap.setattr(store, "snapshot", lambda **kw: pytest.fail("Archive poll"))
                for _ in range(2):
                    status = json.loads(client.page(watch + "/status"))
                    assert (status["phase"], status["revision"]) == ("working", initial)
        finally:
            release.set()
            state = finish(app, active, thread)
    work(3)
    acknowledged = outcome == "acknowledged"
    assert state["phase"] == ("finished" if acknowledged else "unsaved")
    if not acknowledged:
        assert state["refs"] == intent["refs"]
    status = json.loads(client.page(watch + "/status"))
    assert status["processed"] == int(acknowledged)
    assert status["revision"] != initial
    assert status["counts"] == text("en", "whole_review.match_progress",
                                     total=2 if mixed else 1, computed=int(acknowledged), reused=0)
    code, headers, body = client.request("GET", watch + "/results")
    assert code == 200 and headers["x-result-revision"] == status["revision"]
    overview = client.page(OVERVIEW)
    assert f'data-revision="{status["revision"]}"' in overview
    assert text("en", "whole_review.match_resume") in overview
    if not acknowledged:
        assert text("en", "whole_review.match_unsaved") in status["label"]
    if mixed:
        assert b"/from-review/" not in body and not store.snapshot().manifest.evidence
        assert app.whole_match.pending
    else:
        assert b"/from-review/2/3/" in body
        if outcome == "complete":
            assert b"84%" in body and b"88%" in body
        else:
            assert b"(0/25)" in body and b"%" not in body
            assert text("en", "whole_review.match_retry") in overview
        original = store.read_evidence(identity).downloads
        app, active = restart(app, active)
        store = archive_store(app)
        assert progress_file(app, active).read() == state
        assert store.read_evidence(identity).downloads == original
    work()

    def resume():
        result = finish(app, active, submit(app, active, "resume"))
        assert result["phase"] == "finished"
        return result["refs"]

    if not acknowledged:
        recovered = resume()
        work(*((5,) if mixed else ()))
        assert recovered["2:3"] == ["computed", identity]
        if mixed:
            original = store.read_evidence(identity).downloads
            assert store.read_evidence(recovered["2:5"][1]).comparison is not None
    if outcome != "complete":
        assert store.read_evidence(identity).comparison is None
        current = resume()
        work(3)
        assert current["2:3"][1] != identity
    else:
        current = recovered
    assert store.read_evidence(current["2:3"][1]).comparison is not None
    assert resume() == current
    work()
    assert store.read_evidence(identity).downloads == original
    assert path.read_bytes() == recording


def test_workerless_saving_at_final_delivery_and_language_return(server, monkeypatch, work):
    client, path, _ = open_alex(server)
    recording = path.read_bytes()
    app = server.app_context
    active = app.managed_stateful.active_match
    progress = progress_file(app, active)
    store = archive_store(app, initialize=True)
    commit, write = store.update_manifest, type(progress).write
    committed, release = Event(), Event()

    def interrupt(*args, **kwargs):
        assert commit(*args, **kwargs).status == "saved"
        committed.set()
        assert release.wait(90)
        raise OSError("Lost acknowledgement")

    def refuse_final(self, state):
        if committed.is_set():
            raise OSError("Lost terminal checkpoint")
        return write(self, state)

    handler = server.RequestHandlerClass
    send = handler._send_bytes

    def settle(self, status, content, **kwargs):
        if self.path.endswith("/results") and status == 200:
            release.set()
            finish(app, active, thread)
        return send(self, status, content, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(store, "update_manifest", interrupt)
        patch.setattr(type(progress), "write", refuse_final)
        thread = submit(app, active)
        try:
            assert committed.wait(90)
            running = client.page(PAGE)
            assert '<div data-batch-results></div>' in running
            watch = re.search(r'data-batch-watch="([^"]+)"', running)[1]
            initial = json.loads(client.page(watch + "/status"))
            saved = progress.path.read_bytes()
            patch.setattr(handler, "_send_bytes", settle)
            code, _, raw = client.request("GET", watch + "/results")
        finally:
            release.set()
            finish(app, active, thread)
    work(3)
    assert progress.path.read_bytes() == saved and progress.read()["phase"] == "working"
    assert code == 409 and b"/from-review/" not in raw
    latest = json.loads(client.page(watch + "/status"))
    assert latest["phase"] == "paused" and latest["revision"] != initial["revision"]
    assert "84%" in client.page(watch + "/results")
    # The enhanced Start redirect had no new-settings form while the worker was active.
    raw = json.dumps({"forms": [], "disclosures": [True]})
    returned = follow(client, enhanced_switch(client, running, raw))
    assert '<html lang="de"' in returned and watch in returned
    assert re.search(r"<details\b[^>]* open", returned)
    assert path.read_bytes() == recording


@pytest.mark.parametrize("locale", ("de", "en"))
def test_registered_game_anchor_and_progress_disclosure_contract(server, work, locale):
    client, path, _ = open_alex(server)
    recording = path.read_bytes()
    app = server.app_context
    active = app.managed_stateful.active_match
    finish(app, active, submit(app, active))
    work(3)
    language = "/actions/profile/language"
    if locale == "en":
        follow(client, client.submit(Forms(client.page(PAGE)).find(language), language="de"))
    page = client.page(PAGE)
    values = {"random_seed": ["19"], "matadors_2": ["3"], "analysis_effort": ["quick"]}
    states = [True, True, False, True]
    data = json.loads(envelope(page, PAGE + "/start", values, disclosures=states))
    game = {"anchor": "id:game-2", "offset": -25, "x": 0, "focus": locale}
    for bad in (dict(data, disclosures=states + [False]), dict(data, view=game)):
        assert enhanced_switch(client, page, json.dumps(bad), locale)[0] == 400
    data["view"] = dict(game, anchor="top", offset=0)
    restored = follow(client, enhanced_switch(client, page, json.dumps(data), locale))
    assert return_data(restored)["view"] == data["view"]
    assert Forms(restored).find(language)["values"]["return_to"] == PAGE
    assert [bool(re.search(r"\sopen\b", tag)) for tag in
            re.findall(r"<details\b[^>]*>", restored)] == states
    controls = Forms(restored).find(PAGE + "/start")["values"]
    assert all(controls[name] == value[0] for name, value in values.items())
    assert text(locale, "whole_review.match_resume") in restored
    assert text(locale, "whole_review.match_progress", total=1, computed=1, reused=0) in restored
    assert text(locale, "whole_review.match_finished") in restored
    other = "en" if locale == "de" else "de"
    view = dict(game, focus=other)
    raw = json.dumps({"forms": [], "disclosures": [False, True], "view": view})
    overview = client.page(OVERVIEW)
    assert text(locale, "whole_review.match_retry") not in overview
    returned = follow(client, enhanced_switch(client, overview, raw, other))
    assert return_data(returned)["view"] == view and f'<html lang="{other}"' in returned
    assert 'id="game-2"' in returned and "/from-review/2/3/" in returned
    assert path.read_bytes() == recording
    stale = client.page(OVERVIEW)
    finish(app, active, submit(app, active, "resume"))
    assert enhanced_switch(client, stale, raw, other)[0] == 409
