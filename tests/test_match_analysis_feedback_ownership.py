"""Interleave real loopback requests at Match admission, rejection and delivery."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_frontend_language_switching import localized_server as _localized_server
from test_match_decision_selection_web import ROUTE as SELECT
from test_match_decision_selection_web import choose, controls
from test_match_recording_recovery_web import operation_form
from test_match_rollout_web import ROUTE as ROLLOUT
from test_match_rollout_web import form, open_alex
from test_recorded_review_navigation import external_pass

import skatmind.app_web.match_decision_selection as selection
import skatmind.app_web.server as server
import skatmind.capture_web.analysis as legacy
from skatmind.app_web.language_context import capture_language_source_v1
from skatmind.app_web.saved_match_analyses import archive_store

ANALYSIS = "/matches/api/v1/analysis"
INVALID = {"settings_mode": "custom", "requested_worlds": "1", "analysis_matadors": "0"}


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def feedback(app, active):
    with app.lock:
        return app.form_feedback.current("matches", active_identity=active)


def check_invalid(state):
    assert state.form_key == "match.review_whole_game" and state.status == "invalid"
    issue, = state.validation_issues
    assert issue.field_key == "analysis_matadors"
    assert issue.message_key.startswith("validation.rollout.invalid_matadors")
    assert {key: state.safe_visible_values.singular(key) for key in INVALID} == INVALID


def check_controls(page):
    assert "hidden" not in controls(page)["attrs"]
    for submitted in (form(page), operation_form(page, "analyze_decision")):
        values = submitted["values"]
        assert values["decision_index"] == values["visible_decision_index"] == "3"


@pytest.mark.parametrize("schedule", ("A-render", "B-selected", "C-invalid", "D-same", "E-game"))
def test_obsolete_legacy_rejection(localized_server, monkeypatch, record_property, schedule):
    browser, path, page = open_alex(localized_server, count=30)
    app = localized_server.app_context
    active = app.managed_stateful.active_match
    before = path.read_bytes()
    if schedule == "D-same":
        page = choose(browser, page, 3, enhanced=True)[2].decode()
        check_controls(page)
    initial = active.last_result
    generations = active.position_generation, active.review_decision_generation
    executing, applied, resume = Event(), Event(), Event()
    rejecting, release, observed, invalid = Event(), Event(), Event(), Event()
    handler = localized_server.RequestHandlerClass
    execute = legacy.execute_match_decision_analysis_v1
    apply = selection.apply_match_decision_selection
    reject = handler._reject_match_result
    retain, send = handler._retain_form_feedback, handler._send_text
    calls, writes, changed = [], [], []

    def paused(*args, **kwargs):
        calls.append(kwargs["decision_index"])
        executing.set()
        assert resume.wait(60)
        return execute(*args, **kwargs)

    def selected(*args):
        result = apply(*args)
        applied.set()
        return result

    def delayed(self, owner, position, result):
        assert owner is active and position == 2 and result.status == "revision_conflict"
        # Execution has released the lifecycle lock. Selection can now render.
        rejecting.set()
        assert release.wait(60)
        return reject(self, owner, position, result)

    def retained(self, *args, **kwargs):
        result = retain(self, *args, **kwargs)
        if self.path == ANALYSIS:
            writes.append(feedback(app, active).form_key)
            observed.set()
        elif self.path == ROLLOUT:
            invalid.set()
        return result

    def sending(self, status, *args, **kwargs):
        if self.path == SELECT and schedule == "A-render" and status == 200:
            source = self._rendered_language_source
            assert source.route == "/matches/review/2"
            release.set()
            # The broken path writes before waiting for this page's lifecycle
            # lock. A request-local conflict can send without that lock.
            assert observed.wait(60)
            current = capture_language_source_v1(app, source.route)
            assert current.values == source.values
            changed.extend(type(new).__name__ for old, new in zip(
                source.references, current.references, strict=True) if old is not new)
        elif self.path == ANALYSIS and status == 409:
            observed.set()
        return send(self, status, *args, **kwargs)

    monkeypatch.setattr(legacy, "execute_match_decision_analysis_v1", paused)
    monkeypatch.setattr(selection, "apply_match_decision_selection", selected)
    monkeypatch.setattr(handler, "_reject_match_result", delayed)
    monkeypatch.setattr(handler, "_retain_form_feedback", retained)
    monkeypatch.setattr(handler, "_send_text", sending)
    with ThreadPoolExecutor(2) as pool:
        older = pool.submit(browser.submit, operation_form(page, "analyze_decision"),
                            settings_mode="custom", immediate_sample_count="1")
        try:
            assert executing.wait(60)
            attempt = active.rollout_attempt
            assert attempt is not None
            if schedule == "D-same":
                newer = pool.submit(browser.submit, form(page), **INVALID)
                assert invalid.wait(60)
                check_invalid(feedback(app, active))
                assert active.rollout_attempt is not None and active.rollout_attempt is not attempt
                assert active.selected_review_decision == 3
                assert generations == (active.position_generation,
                                       active.review_decision_generation)
            else:
                newer = pool.submit(choose, browser, page, 3, enhanced=True)
                assert applied.wait(60)
            # Do not wait for either page while execution holds the lifecycle lock.
            resume.set()
            assert rejecting.wait(60)
            response = newer.result(timeout=60)
            statuses = [response[0]]
            if schedule == "C-invalid":
                response = browser.submit(form(response[2].decode()), **INVALID)
                statuses.append(response[0])
            if schedule == "E-game":
                statuses.append(browser.request("GET", "/matches/review/1")[0])
                assert active.selected_position == 1
            current = None
            if schedule in ("C-invalid", "D-same"):
                current = feedback(app, active)
                check_invalid(current)
            owner = active.rollout_attempt
            receipt = active.operation_feedback.attempt
        finally:
            resume.set()
            release.set()
        conflict = older.result(timeout=60)

    # Inspect the active Game before any recovery GET could select it again.
    final = feedback(app, active)
    record_property("outcome", str(dict(older=conflict[0], newer=statuses, writes=writes,
        changed_references=changed, game=active.selected_position,
        decision=active.selected_review_decision, result_preserved=active.last_result is initial,
        feedback=None if final is None else final.form_key)))
    assert calls == [3] and path.read_bytes() == before
    assert not active.capture.report_store.list() and archive_store(app) is None
    assert active.pending_evidence is None and active.evidence_notice is None
    assert conflict[0] == 409 and observed.is_set()
    assert statuses == {"C-invalid": [200, 400], "D-same": [400], "E-game": [200, 200]}.get(
        schedule, [200])
    assert active.selected_position == (1 if schedule == "E-game" else 2)
    assert active.selected_review_decision == (None if schedule == "E-game" else 3)
    assert final is current and active.rollout_attempt is owner
    assert active.last_result is initial and active.operation_feedback.attempt is receipt
    assert not writes and not changed and b"data-match-analysis-controls" not in conflict[2]
    if schedule in ("C-invalid", "D-same"):
        check_invalid(final)
        assert form(response[2].decode())["values"]["analysis_matadors"] == "0"
    elif schedule != "E-game":
        check_controls(response[2].decode())
        subsequent = browser.page("/matches/review/2")
        check_controls(subsequent)
        assert 'class="error-summary"' not in subsequent


def test_current_analysis_conflict_keeps_feedback_and_values(localized_server, monkeypatch):
    browser, path, page = open_alex(localized_server, count=30)
    app = localized_server.app_context
    active = app.managed_stateful.active_match
    execute = legacy.execute_match_decision_analysis_v1
    before = path.read_bytes()

    def invalidate_reports(*args, **kwargs):
        result = execute(*args, **kwargs)
        # The publication generation expires without another interaction.
        with active.capture.lock:
            active.capture.report_store.clear()
        return result

    monkeypatch.setattr(legacy, "execute_match_decision_analysis_v1", invalidate_reports)
    status, _, body = browser.submit(operation_form(page, "analyze_decision"),
        settings_mode="custom", immediate_sample_count="1", immediate_random_seed="123")
    assert status == 409
    state = feedback(app, active)
    assert state.form_key == "match.analysis.analyze_decision" and state.status == "conflict"
    assert state.safe_visible_values.singular("immediate_random_seed") == "123"
    values = operation_form(body.decode(), "analyze_decision")["values"]
    assert values["immediate_random_seed"] == "123"
    assert path.read_bytes() == before and not active.capture.report_store.list()


def test_recording_conflict_still_renders_the_recording(localized_server):
    browser, path, _ = open_alex(localized_server, count=30)
    app = localized_server.app_context
    active = app.managed_stateful.active_match
    before = path.read_bytes()
    start = operation_form(browser.page("/matches/position/3"), "start_game")
    status, _, body = browser.submit(start, expected_revision="0")
    assert status == 409 and active.last_result.status == "revision_conflict"
    state = feedback(app, active)
    assert state.form_key == "match.operation.start_game" and state.status == "conflict"
    assert operation_form(body.decode(), "start_game")["values"]["match_position"] == "3"
    assert path.read_bytes() == before


@pytest.mark.parametrize("boundary", ("_reject_registered_form", "_match_page", "published"))
def test_ownership_can_change_after_execution(localized_server, monkeypatch, boundary):
    browser, path, page = open_alex(localized_server, count=30)
    page = choose(browser, page, 3, enhanced=True)[2].decode()
    before = path.read_bytes()
    app = localized_server.app_context
    active = app.managed_stateful.active_match
    handler = localized_server.RequestHandlerClass
    entered, release = Event(), Event()

    def pause():
        entered.set()
        assert release.wait(60)

    published = boundary == "published"
    submitted = operation_form(page, "analyze_decision")
    if published:
        # Exercise the other admission path, without the optional review binding.
        submitted["values"].pop("review_binding")
        execute = server.execute_unified_match_analysis_v1

        def after_publication(*args, **kwargs):
            result = execute(*args, **kwargs)
            pause()
            return result

        monkeypatch.setattr(server, "execute_unified_match_analysis_v1", after_publication)
    else:
        original = getattr(handler, boundary)

        def paused(self, *args, **kwargs):
            if self.path == ANALYSIS:
                pause()
            return original(self, *args, **kwargs)

        monkeypatch.setattr(handler, boundary, paused)

    with ThreadPoolExecutor(2) as pool:
        older = pool.submit(browser.submit, submitted, settings_mode="custom",
                            immediate_sample_count="1" if published else "-1")
        try:
            assert entered.wait(60)
            attempt = active.rollout_attempt
            assert attempt is not None
            if boundary == "_match_page":
                # Feedback was current when retained, then navigation cleared it.
                assert feedback(app, active).form_key == "match.analysis.analyze_decision"
                browser.page("/matches/review/1")
                current = None
            else:
                assert browser.submit(form(page), **INVALID)[0] == 400
                assert active.rollout_attempt is not attempt
                current = feedback(app, active)
                check_invalid(current)
        finally:
            release.set()
        status, _, body = older.result(timeout=60)
    assert status == 409 and b"data-match-analysis-controls" not in body
    assert feedback(app, active) is current and path.read_bytes() == before
    assert active.selected_position == (1 if boundary == "_match_page" else 2)
    if published:
        # This Report was legitimately published before the second admission.
        report, = active.capture.report_store.list()
        store = archive_store(app)
        evidence, = store.snapshot().manifest.evidence
        assert store.read_evidence(evidence.identity).report == report
        assert browser.request("GET", f"/matches/api/v1/reports/{report.report_id}.json")[0] == 200
    else:
        assert not active.capture.report_store.list() and archive_store(app) is None


def test_current_owner_sees_external_replacement_during_analysis(localized_server, monkeypatch):
    browser, path, page = open_alex(localized_server, count=30)
    app = localized_server.app_context
    active = app.managed_stateful.active_match
    execute = legacy.execute_match_decision_analysis_v1
    replacements = []

    def replace_recording(*args, **kwargs):
        result = execute(*args, **kwargs)
        external_pass(path, active.workspace)
        replacements.append(path.read_bytes())
        return result

    monkeypatch.setattr(legacy, "execute_match_decision_analysis_v1", replace_recording)
    status, _, body = browser.submit(operation_form(page, "analyze_decision"),
                                    settings_mode="custom", immediate_sample_count="1")
    assert status == 409 and b'id="match-review"' in body
    issue, = feedback(app, active).validation_issues
    assert issue.message_key == "validation.recordings.match_file"
    assert replacements == [path.read_bytes()]
    assert not active.capture.report_store.list() and archive_store(app) is None


def test_supersession_before_language_page_retention(localized_server, monkeypatch):
    browser, path, page = open_alex(localized_server, count=30)
    page = choose(browser, page, 3, enhanced=True)[2].decode()
    before = path.read_bytes()
    app = localized_server.app_context
    active = app.managed_stateful.active_match
    serial = app.language_context.serial
    delivery = server.deliver_operation_feedback
    handler = localized_server.RequestHandlerClass
    retain = handler._retain_form_feedback
    validated, superseded = Event(), Event()

    def after_validation(request, *args, **kwargs):
        if request.path == ANALYSIS:
            validated.set()
            assert superseded.wait(60)
        return delivery(request, *args, **kwargs)

    def retained(self, *args, **kwargs):
        result = retain(self, *args, **kwargs)
        if self.path == ROLLOUT:
            superseded.set()
        return result

    monkeypatch.setattr(server, "deliver_operation_feedback", after_validation)
    monkeypatch.setattr(handler, "_retain_form_feedback", retained)
    with ThreadPoolExecutor(2) as pool:
        older = pool.submit(browser.submit, operation_form(page, "analyze_decision"),
                            settings_mode="custom", immediate_sample_count="-1")
        assert validated.wait(60)
        newer = pool.submit(browser.submit, form(page), **INVALID)
        status, _, body = older.result(timeout=60)
        assert newer.result(timeout=60)[0] == 400
    assert status == 409 and b"data-match-analysis-controls" not in body
    assert app.language_context.serial == serial + 1
    check_invalid(feedback(app, active))
    assert path.read_bytes() == before and not active.capture.report_store.list()
