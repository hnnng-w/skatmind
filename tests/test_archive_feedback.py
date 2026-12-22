"""Recording-specific compatibility on a fully authorized runtime."""

import json
import re
from contextlib import nullcontext
from dataclasses import replace
from functools import partial

import pytest
from archive_comparison_fixture import original_comparisons
from test_archive_compatibility import A, B, files, support_second_writer
from test_archive_publication import execute, opened, recording
from test_auction_review_web import HAND, bid_form, create_live, direct_choices
from test_automatic_historical_evidence import genuine_historical
from test_automatic_historical_learning import retain_fixture
from test_automatic_match_learning import save
from test_frontend_language_switching import localized_server
from test_match_decision_analysis import _complete_workspace
from test_match_evidence_retention import execute as immediate
from test_match_recording_recovery_web import follow
from test_session_recorded_review_web import Browser, Forms

from skatmind import automatic_learning_compatibility as policy
from skatmind import automatic_learning_io as io
from skatmind import recommendation_workflow
from skatmind.app_web import (
    pickup_review,
    session_batch,
    session_batch_routes,
    whole_match_job,
    whole_match_routes,
)
from skatmind.app_web.historical_learning_rendering import manual_receipt
from skatmind.app_web.historical_review_retention import capture_attempt, retain_manual_review
from skatmind.app_web.match_frontend import execute_unified_match_analysis_v1
from skatmind.app_web.saved_match_analyses import archive_store, live_retention_delivery
from skatmind.app_web.session_learning_rendering import session_receipt
from skatmind.app_web.stateful_localization import text
from skatmind.automatic_match_evidence import build_managed_match_source
from skatmind.automatic_session_evidence import build_managed_session_source

__all__ = ["genuine_historical", "localized_server"]
SETTINGS = dict(objective="played_game_goal", analysis_effort="quick", random_seed="0")


def readable(patch):
    patch.setitem(policy.READERS, B, policy.READERS[A].copy())
    patch.setattr(policy, "DEPENDENCIES", policy.DEPENDENCIES | {(B, B)})
    assert policy.require_writer() == A and (B, A) not in policy.DEPENDENCIES


def archive_other_version(app, active, family, monkeypatch):
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        execute(app, active, family)
        assert active.evidence_notice[1] == "saved"
    assert policy.require_writer() == A and B not in policy.READERS
    return archive_store(app)


def finish(browser, owner, form, **fields):
    assert browser.submit(form, **fields)[0] == 303
    if worker := owner.worker:
        worker.thread.join(120)
        assert not worker.thread.is_alive()


@pytest.mark.parametrize("family", ["sessions", "matches"])
@pytest.mark.parametrize("reason", ["unsupported_source", "unsupported_combination"])
def test_authorized_batch_keeps_receipt_until_compatible(
        localized_server, monkeypatch, family, reason):
    app = localized_server.app_context
    store = archive_other_version(app, recording(app, family), family, monkeypatch)
    if reason == "unsupported_combination":
        readable(monkeypatch)
        entry, = store.snapshot().manifest.evidence
        downloads = store.read_evidence(entry.identity).downloads
    original = files(store)
    browser = Browser(localized_server)
    if family == "sessions":
        job, routes, owner = session_batch, session_batch_routes, app.session_batch
        setup = routes.PAGE
    else:
        job, routes, owner = whole_match_job, whole_match_routes, app.whole_match
        setup = routes.WHOLE_SETUP
    active = opened(app, family)
    progress = job.progress_file(app, active)
    start = Forms(browser.page(setup)).find(routes.PAGE + "/start")
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Unexpected computation or staging")

    with monkeypatch.context() as patch:
        patch.setattr(session_batch, "execute_recorded_session_decision_v1", forbidden)
        patch.setattr(whole_match_job, "execute_match_decision_analysis_v1", forbidden)
        patch.setattr(store, "begin_evidence", forbidden)
        finish(browser, owner, start, **SETTINGS)
        state = progress.read()
        assert state["phase"] == "paused" and not state["refs"]
        receipt = progress.path.read_bytes()
        generation = owner.generation
        for locale in ("en", "de"):
            message = text(locale, "automatic.state." + reason)
            if locale == "de":
                response = browser.submit(Forms(browser.page(routes.PAGE)).find(
                    "/actions/profile/language"), language=locale)
                assert message in follow(browser, response)
            page = browser.page(routes.OVERVIEW)
            watch = re.search('data-batch-watch="([^"]+)"', page)[1]
            with monkeypatch.context() as guard:
                guard.setattr(io, "scan_files", forbidden)
                guard.setattr(store, "snapshot", forbidden)
                status = json.loads(browser.page(watch + "/status"))
            assert message in status["label"] and message in page and message in browser.page(setup)
            for key in ("automatic.state.unsupported_writer", "whole_review.failed",
                        "whole_review.paused", "automatic.state.reconstruction_needed"):
                assert text(locale, key) not in page
            assert status["can_resume"] is False and routes.PAGE + "/resume" not in page
            binding = watch.split("/")[-1]
            retry = {"action": routes.PAGE + "/resume", "values": {"binding": binding}}
            finish(browser, owner, retry)
            finish(browser, owner, start, binding=binding, **SETTINGS)
            assert owner.generation == generation and progress.path.read_bytes() == receipt
            assert not calls and not store._coordinator.candidates and files(store) == original
    if reason == "unsupported_combination":
        assert store.read_evidence(entry.identity).downloads == downloads
    else:
        readable(monkeypatch)
    monkeypatch.setattr(policy, "DEPENDENCIES", policy.DEPENDENCIES | {(B, A)})
    finish(browser, owner, Forms(browser.page(routes.OVERVIEW)).find(routes.PAGE + "/resume"))
    completed = progress.read()
    assert completed["phase"] == "finished" and len(completed["refs"]) == 1
    assert owner.generation == generation + 1 and len(store.snapshot().manifest.sources) == 1


@pytest.mark.parametrize("family", ["sessions", "matches"])
@pytest.mark.parametrize("failure", ["missing", "corrupt", "io", "value"])
def test_batch_damage_and_storage_errors_still_allow_retry(
        localized_server, monkeypatch, family, failure):
    app = localized_server.app_context
    active = recording(app, family)
    execute(app, active, family)
    store = archive_store(app)
    record, = store._manifest().sources
    path = io.object_path(store.root, record.object_ref)
    raw = path.read_bytes()
    browser = Browser(localized_server)
    session = family == "sessions"
    owner = app.session_batch if session else app.whole_match
    routes = session_batch_routes if session else whole_match_routes
    job = session_batch if session else whole_match_job
    if failure == "missing":
        path.unlink()
    elif failure == "corrupt":
        path.write_bytes(b"{}")
    else:
        def fail(*args):
            raise (OSError if failure == "io" else ValueError)("Unavailable")
        monkeypatch.setattr(job, "for_execution", fail)
    page = browser.page(routes.PAGE if session else routes.WHOLE_SETUP)
    finish(browser, owner, Forms(page).find(routes.PAGE + "/start"), **SETTINGS)
    assert job.progress_file(app, active).read()["phase"] == "failed"
    page = browser.page(routes.OVERVIEW)
    assert text("en", "whole_review.failed") in page and routes.PAGE + "/resume" in page
    if failure in ("missing", "corrupt"):
        path.write_bytes(raw)


@pytest.mark.parametrize("family", ["sessions", "matches"])
def test_local_result_can_survive_a_recording_specific_refusal(
        localized_server, monkeypatch, family):
    app = localized_server.app_context
    active = recording(app, family)
    store = archive_other_version(app, active, family, monkeypatch)
    original = files(store)
    for reason in ("unsupported_source", "unsupported_combination"):
        if reason == "unsupported_combination":
            readable(monkeypatch)
        execute(app, active, family)
        assert active.evidence_notice[1] == reason and active.pending_evidence is None
        for locale in ("en", "de"):
            if family == "sessions":
                assert active.execution.result_json_bytes
                feedback = session_receipt(active, locale)
            else:
                report_id = active.evidence_notice[0]
                assert active.capture.report_store.get(report_id)
                feedback, guard = live_retention_delivery(app, active, report_id, locale)
                guard()
            assert text(locale, "automatic.state." + reason) in feedback
            assert "retry-saving" not in feedback
        assert files(store) == original and not store._coordinator.candidates
    other = "matches" if family == "sessions" else "sessions"
    unrelated = recording(app, other)
    execute(app, unrelated, other)
    assert unrelated.evidence_notice[1] == "saved"
    assert all(p.read_bytes() == raw for p, raw in original.items() if p.name != "manifest.json")


def test_match_immediate_and_historical_local_feedback(localized_server, monkeypatch):
    app = localized_server.app_context
    save(app, workspace=_complete_workspace())
    active = opened(app, "matches")
    active.selected_position = 3
    active.selected_review_decision = 28
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        assert immediate(app, active).status == "applied"
        assert active.evidence_notice[1] == "saved"
    store = archive_store(app)
    original = files(store)
    assert immediate(app, active).status == "applied"
    assert active.evidence_notice[1] == "unsupported_source"
    result = execute_unified_match_analysis_v1(active, {
        "operation": "analyze_historical_game", "match_position": "3",
        "expected_revision": str(active.workspace.revision), "decision_snapshots": "true",
        "immediate_review": "false", "immediate_sample_count": "1"}, app_context=app)
    assert result.status == "applied" and active.evidence_notice[1] == "unsupported_source"
    assert files(store) == original


@pytest.mark.parametrize("imported", [True, False])
def test_manual_historical_feedback(localized_server, monkeypatch, genuine_historical, imported):
    app = localized_server.app_context
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        retain_fixture(app, genuine_historical, imported=imported)
    store = archive_store(app)
    original = files(store)
    _, execution, native = genuine_historical
    for reason in ("unsupported_source", "unsupported_combination"):
        if reason == "unsupported_combination":
            readable(monkeypatch)
        state = app.review_state
        retain_manual_review(app, capture_attempt(app, state), state, execution, native)
        assert app.historical_reviews.notice[1] == reason
        assert all(text(loc, "automatic.state." + reason) in manual_receipt(app, loc)
                   for loc in ("en", "de"))
        assert files(store) == original and app.historical_reviews.pending is None


@pytest.mark.parametrize("index", [0, 1, 3, 4])
def test_comparison_requires_compatible_original_before_work(localized_server, monkeypatch, index):
    app = localized_server.app_context
    candidate = tuple(original_comparisons())[index]
    source = policy.decode_original(candidate.objects[0], candidate.source)
    old = policy.decode_report(
        candidate.objects[1], candidate.evidence, source, candidate.objects[0])
    session = candidate.source.source_version.source.family == "session"
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        store = archive_store(app, initialize=True)
        builder = build_managed_session_source if session else build_managed_match_source
        obj, record, _ = builder(source.document)
        before = store._manifest()
        assert store.publish_object(obj) == "saved"
        requested = replace(before, revision=1, sources=(record,), objects=(obj.entry,))
        result = store.update_manifest(requested, expected_manifest=before.fingerprint)
        assert result.status == "saved"
    original = files(store)
    for name in ("compare_auction", "compare_pickup"):
        monkeypatch.setattr(pickup_review, name, lambda *a, **k: pytest.fail("Unexpected work"))
    for reason in ("unsupported_source", "unsupported_combination"):
        if reason == "unsupported_combination":
            readable(monkeypatch)
        with pytest.raises(policy.UnsupportedWriter) as caught:
            pickup_review.run_saved_pickup(app, old.comparison.decision, source.document,
                session=session, guard=lambda: True, cancelled=lambda: False,
                publication=nullcontext)
        assert caught.value.status == reason and files(store) == original


def test_session_auction_uses_the_specific_notice_and_reuses_when_readable(
        localized_server, monkeypatch):
    app = localized_server.app_context
    browser = Browser(localized_server)
    page = follow(browser, browser.submit(create_live(browser), cards=HAND))
    page = follow(browser, browser.submit(bid_form(page, 0), choice="40"))
    follow(browser, browser.submit(direct_choices(page)["hold"]))

    def compare(effort="quick"):
        form = next(f for f in Forms(browser.page("/sessions/decisions")).forms
                    if f["action"] == "/sessions/compare-pickup"
                    and f["values"]["selection"].startswith("a"))
        status, headers, _ = browser.submit(form, analysis_effort=effort)
        assert status == 303
        op = app.pickup_reviews["sessions"]
        op.thread.join(120)
        assert not op.thread.is_alive()
        return op, browser.page(headers["location"].split("#")[0])

    with monkeypatch.context() as patch:
        support_second_writer(patch)
        first, _ = compare()
        assert first.state == "ready"
    store = archive_store(app)
    original = files(store)
    monkeypatch.setattr(pickup_review, "compare_auction", lambda *a, **k: pytest.fail("New work"))
    op, page = compare()
    assert op.state == "unsupported_source" and text("en", "pickup.retry") not in page
    assert text("en", "automatic.state.unsupported_source") in page
    readable(monkeypatch)
    op, page = compare("standard")
    assert op.state == "unsupported_combination"
    assert text("en", "automatic.state.unsupported_combination") in page
    op, page = compare()
    assert op.state == "ready" and op.entry == first.entry and "/result.json" in page
    assert files(store) == original


def fixed_clock(patch):
    """Make the complete positive controls independent of host load."""
    for module, name in ((recommendation_workflow, "evaluate_whole_game_rollout_v1"),
                         (pickup_review, "compare_auction")):
        patch.setattr(module, name, partial(getattr(module, name), clock=lambda: 0.0))


@pytest.mark.parametrize("kind", ["auction", "sessions", "matches"])
@pytest.mark.parametrize("finished", [False, True])
def test_batch_resume_tracks_readable_originals(
        localized_server, monkeypatch, tmp_path, kind, finished):
    app = localized_server.app_context
    browser = Browser(localized_server)
    if kind == "auction":
        page = follow(browser, browser.submit(create_live(browser), cards=HAND))
        page = follow(browser, browser.submit(bid_form(page, 0), choice="40"))
        follow(browser, browser.submit(direct_choices(page)["hold"]))
        active = app.managed_stateful.active_session
    else:
        active = recording(app, kind)
    if kind == "matches":
        job, routes, owner = whole_match_job, whole_match_routes, app.whole_match
        setup = routes.WHOLE_SETUP
    else:
        job, routes, owner = session_batch, session_batch_routes, app.session_batch
        setup = routes.PAGE
    progress = job.progress_file(app, active)

    def start(**changes):
        form = Forms(browser.page(setup)).find(routes.PAGE + "/start")
        finish(browser, owner, form, **(SETTINGS | changes))

    with monkeypatch.context() as patch:
        support_second_writer(patch)
        fixed_clock(patch)
        start()
        completed = progress.read()
        assert completed["phase"] == "finished"
        store = archive_store(app)
        entry, = store.snapshot().manifest.evidence
        assert entry.envelope.codec_version == 2
        key, = completed["refs"]
        assert completed["refs"][key] == ["computed", entry.identity]
    original = files(store)
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Reconciliation must be read-only")

    for module, name in ((pickup_review, "compare_auction"), (pickup_review, "compare_pickup"),
                         (whole_match_job, "execute_match_decision_analysis_v1"),
                         (session_batch, "execute_recorded_session_decision_v1"),
                         (store, "begin_evidence"), (store, "publish_object")):
        monkeypatch.setattr(module, name, forbidden)

    def controls(expected, message=None):
        page = browser.page(routes.OVERVIEW)
        settings = browser.page(setup)
        watch = re.search('data-batch-watch="([^"]+)"', page)[1]
        with monkeypatch.context() as guard:
            for name in ("snapshot", "_admission", "_object_states"):
                guard.setattr(store, name, forbidden)
            guard.setattr(io, "scan_files", forbidden)
            status = json.loads(browser.page(watch + "/status"))
        if message:
            assert all(message in s for s in (page, settings, status["label"]))
        assert status.get("can_resume", True) is expected
        assert all((routes.PAGE + "/resume" in s) == expected for s in (page, settings))
        return (Forms(page).find(routes.PAGE + "/resume") if expected else
                {"action": routes.PAGE + "/resume", "values": {"binding": watch.split("/")[-1]}})

    if not finished:
        progress.path.rename(tmp_path / "original-receipt.json")
        start()
        assert progress.read()["phase"] == "paused" and not progress.read()["refs"]
    before = progress.path.read_bytes()
    generation = owner.generation
    for language in ("en", "de"):
        if language == "de":
            follow(browser, browser.submit(Forms(browser.page(routes.OVERVIEW)).find(
                "/actions/profile/language"), language=language))
        message = text(language, "automatic.state.unsupported_source")
        finish(browser, owner, controls(False, message))
        assert owner.generation == generation and progress.path.read_bytes() == before

    readable(monkeypatch)
    resume = controls(True)
    start()
    assert owner.generation == generation and progress.path.read_bytes() == before
    # A previous page cannot authorize a now unreadable result.
    with monkeypatch.context() as patch:
        patch.setattr(policy, "DEPENDENCIES", frozenset({(A, A)}))
        finish(browser, owner, resume)
        assert owner.generation == generation and progress.path.read_bytes() == before
    finish(browser, owner, resume)
    result = progress.read()
    assert result["phase"] == "finished"
    assert result["refs"] == {key: ["computed" if finished else "reused", entry.identity]}
    controls(True)
    start(random_seed="7")
    assert progress.read()["phase"] == "paused" and not progress.read()["refs"]
    before = progress.path.read_bytes()
    generation = owner.generation
    finish(browser, owner, controls(False))
    start(random_seed="7")
    assert owner.generation == generation and progress.path.read_bytes() == before
    assert not calls and not store._coordinator.candidates and files(store) == original


@pytest.mark.parametrize("initially_readable", [False, True])
def test_blocked_pair_preserves_reused_progress_across_restart(
        tmp_path, monkeypatch, initially_readable):
    from test_match_rollout_retention import make_managed
    from test_match_workspace_contracts import _observed_game, _set_game
    from test_whole_match_job import config, finish, restart, submit

    app, active = make_managed(tmp_path / "home")
    fixed_clock(monkeypatch)
    game = active.workspace.slots[1].observed_game
    workspace = _set_game(active.workspace, _observed_game(active.workspace.match_definition,
        match_position=5, plays=game.plays, declaration=game.declaration,
        declarer_player_id=game.declarer_player_id,
        perspective_initial_hand=game.perspective_initial_hand))
    assert active.capture.save_candidate(workspace) == "saved"
    active = opened(app, "matches")
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        with app.whole_match.lock:
            whole_match_job.control(app, active, "start",
                whole_match_job.proof(active, None, requested_game=5), game=5,
                configuration=config(active))
            thread = app.whole_match.worker.thread
        scoped = finish(app, active, thread)
    if initially_readable:
        readable(monkeypatch)
    store = archive_store(app)
    before = files(store)
    calls = []
    real = whole_match_job.execute_match_decision_analysis_v1

    def counted(*args, **kwargs):
        calls.append(kwargs["match_position"])
        return real(*args, **kwargs)

    monkeypatch.setattr(whole_match_job, "execute_match_decision_analysis_v1", counted)
    state = finish(app, active, submit(app, active))
    if not initially_readable:
        assert state["phase"] == "paused" and not state["refs"]
        app, active = restart(app, active)
        readable(monkeypatch)
        state = finish(app, active, submit(app, active, "resume"))
    assert state["phase"] == "paused" and not calls
    assert state["refs"] == {"5:3": ["reused", scoped["refs"]["5:3"][1]]}
    app, active = restart(app, active)
    progress = whole_match_job.progress_file(app, active)
    receipt = progress.path.read_bytes()
    whole_match_job.control(app, active, "resume", whole_match_job.proof(active, state))
    assert not app.whole_match.generation and progress.path.read_bytes() == receipt
    assert files(store) == before
    monkeypatch.setattr(policy, "DEPENDENCIES", policy.DEPENDENCIES | {(B, A)})
    resumed = finish(app, active, submit(app, active, "resume"))
    assert resumed["phase"] == "finished" and calls == [2]
    assert resumed["refs"]["5:3"] == state["refs"]["5:3"]
