"""Archive publication under individual damage, changed ownership and read-only runtimes."""

import importlib.metadata as metadata
import json
import re
from types import SimpleNamespace

import pytest
from test_archive_compatibility import A, B, files, runtime, support_second_writer
from test_automatic_match_learning import save
from test_automatic_session_web import install_session
from test_frontend_language_switching import localized_server
from test_match_evidence_retention import execute as immediate
from test_match_rollout_retention import execute as rollout
from test_match_rollout_review import alex_workspace
from test_session_recorded_review import selection
from test_session_recorded_review_web import Browser, Forms

from skatmind import automatic_learning_io as io
from skatmind.app_web import (
    session_batch,
    session_batch_routes,
    whole_match_job,
    whole_match_routes,
)
from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.context import AppWebContextV1
from skatmind.app_web.managed_item_discovery import discover_managed_items_v1
from skatmind.app_web.match_evidence_retention import save_pending_match
from skatmind.app_web.match_frontend import open_unified_match_v1
from skatmind.app_web.recorded_review_opening import RecordingOpenConflict
from skatmind.app_web.saved_match_analyses import archive_store
from skatmind.app_web.session_evidence_retention import save_pending_session
from skatmind.app_web.session_frontend import open_guided_session_v1
from skatmind.app_web.session_recorded_review import (
    RecordedDecisionReviewConflictError,
    execute_recorded_session_decision_v1,
)
from skatmind.app_web.stateful_localization import text
from skatmind.app_web.whole_match_progress import file_identity
from skatmind.automatic_learning_store import StoreConflictError

__all__ = ["localized_server"]


def opened(app, family):
    root = app.managed_stateful.root(family)
    entry, = discover_managed_items_v1(root, family=family, generation=1).entries
    if family == "sessions":
        active = open_guided_session_v1(root, entry)
        app.managed_stateful.activate_session(active)
    else:
        active = open_unified_match_v1(root, entry)
        active.selected_position = 2
        active.selected_review_decision = 3
        app.managed_stateful.activate_match(active)
    return active


def recording(app, family):
    if family == "sessions":
        install_session(app)
    else:
        save(app, workspace=alex_workspace(count=3))
    return opened(app, family)


def execute(app, active, family):
    if family == "sessions":
        execute_recorded_session_decision_v1(app, active, selection=selection(active))
    else:
        immediate(app, active, match_position="2", decision_index="3")


def mixed(app):
    rollout(app, recording(app, "matches"))
    active = recording(app, "sessions")
    execute(app, active, "sessions")
    service = AutomaticMatchLearningServiceV1.open(app)
    assert service.update().status == "prepared"
    assert len(service.store.snapshot().available_evidence_ids) == 2
    return service, active


@pytest.mark.parametrize("kind", ["match_source", "match_rollout"])
@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_individual_damage_preserves_the_independent_review(
        localized_server, monkeypatch, kind, damage):
    app = localized_server.app_context
    service, _ = mixed(app)
    delivery = service.capture_delivery()
    before = delivery.resumed.manifest
    assert before.revision == 3 and service._delivery_snapshot_receipt is not None
    target, = (e.reference for e in before.objects if e.reference.kind == kind)
    path = io.object_path(service.store.root, target)
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(b"{}")
        monkeypatch.setattr("skatmind.automatic_learning_store._DELIVERY_RECEIPT_MAX_OBJECTS", 1)
    original = files(service.store)
    with pytest.raises(StoreConflictError):
        service.validate_final_delivery(delivery)
    assert service.inspect().status == "excluded"
    browser = Browser(localized_server)
    form = Forms(browser.page("/learning/automatic")).find("/learning/automatic/update")
    status, headers, _ = browser.submit(form)
    assert status == 303
    page = browser.page(headers["location"].split("#")[0])
    outcome = "dependency_unavailable" if kind == "match_source" else damage
    assert text("en", "automatic.evidence." + outcome) in page
    assert text("en", "automatic.evidence." + damage) in page
    after = service.store.snapshot().manifest
    assert after.revision == 4 and after.previous_generation == before.current_generation
    assert after.sources == before.sources and after.evidence == before.evidence
    assert all(p.read_bytes() == raw for p, raw in original.items() if p.name != "manifest.json")
    assert path.exists() == (damage == "corrupt")
    restarted = AutomaticMatchLearningServiceV1.open(AppWebContextV1.create(app.managed_home))
    result = restarted.update()
    assert result.status == "rebuilt"
    recipe = result.generation.recipe
    assert len(recipe.source_version_ids) == (1 if kind == "match_source" else 2)
    session, = (e for e in before.evidence if e.envelope.kind == "session_decision")
    assert recipe.evidence_ids == (session.identity,)
    assert restarted.consume(lambda bundle: bool(bundle.session_coverage))
    assert restarted.store.snapshot().manifest == after


@pytest.mark.parametrize("family", ["source", "report"])
def test_unrelated_damage_does_not_hide_incompatibility(localized_server, monkeypatch, family):
    app = localized_server.app_context
    service, session = mixed(app)
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        if family == "report":
            execute(app, session, "sessions")
        else:
            save(app, "another")
        assert service.update().status == "prepared"
    store = service.store
    ref, = (r.reference for r in store.snapshot().objects if r.reference.kind == "match_rollout")
    io.object_path(store.root, ref).unlink()
    before = files(store)
    restarted = AutomaticMatchLearningServiceV1.open(AppWebContextV1.create(app.managed_home))
    result = restarted.update()
    assert result.status == "unsupported" and not result.committed
    assert not store._coordinator.candidates and files(store) == before


def change_owner(active, change):
    path = active.path
    if change == "duplicate":
        path.with_name("copy.json").write_bytes(path.read_bytes())
    else:
        replacement = path.with_suffix(".tmp")
        replacement.write_bytes(path.read_bytes())
        replacement.replace(path)
        assert file_identity(path) != active.saved_file_identity


@pytest.mark.parametrize("family", ["sessions", "matches"])
@pytest.mark.parametrize("change", ["duplicate", "replace"])
@pytest.mark.parametrize("when", ["opened", "commit", "retry", "retry_commit"])
def test_direct_original_needs_the_current_unique_file(
        localized_server, monkeypatch, family, change, when):
    app = localized_server.app_context
    active = recording(app, family)
    execute(app, active, family)
    assert active.evidence_notice[1] == "saved"
    store = archive_store(app)
    before = store.snapshot().manifest
    original, = before.sources
    first, = before.evidence
    downloads = store.read_evidence(first.identity).downloads
    support_second_writer(monkeypatch)
    retry = save_pending_session if family == "sessions" else save_pending_match
    conflict = (RecordedDecisionReviewConflictError if family == "sessions"
                else RecordingOpenConflict)
    real = io.write_temporary
    changed = []

    def intervene(folder, raw):
        if when.startswith("retry") and folder.name == "reports" and not failed:
            failed.append(True)
            raise OSError("Controlled failure before staging")
        tmp = real(folder, raw)
        if when.endswith("commit") and folder == store.root:
            change_owner(active, change)
            changed.append(True)
        return tmp

    failed = []
    with monkeypatch.context() as patch:
        patch.setattr(io, "write_temporary", intervene)
        if when.startswith("retry"):
            execute(app, active, family)
            assert active.evidence_notice[1] == "unsaved"
            token = active.pending_evidence.token
        if not when.endswith("commit"):
            change_owner(active, change)
            patch.setattr(store, "begin_evidence", lambda *a: pytest.fail("Attempted staging"))
        with pytest.raises(conflict):
            if when.startswith("retry"):
                retry(app, active, token)
            else:
                execute(app, active, family)
    assert bool(changed) == when.endswith("commit")
    assert active.evidence_notice is None or active.evidence_notice[1] != "saved"
    assert store.snapshot().manifest == before and not store._coordinator.candidates
    assert store.read_evidence(first.identity).downloads == downloads
    if change == "duplicate":
        active.path.with_name("copy.json").unlink()
    fresh = opened(app, family)
    for _ in range(2):
        execute(app, fresh, family)
        assert fresh.evidence_notice[1] == "saved"
    after = store.snapshot().manifest
    assert after.sources == (original,) and len(after.evidence) == 2
    assert after.revision == before.revision + 1


@pytest.mark.parametrize("family", ["sessions", "matches"])
@pytest.mark.parametrize("label", [B, "0.17.0+p12.unsupported", "0+unknown", "conflict"])
def test_batch_read_only_feedback_and_supported_resume(
        localized_server, monkeypatch, family, label):
    app = localized_server.app_context
    active = recording(app, family)
    browser = Browser(localized_server)
    if family == "sessions":
        job, routes, owner = session_batch, session_batch_routes, app.session_batch
        setup = routes.PAGE
    else:
        job, routes, owner = whole_match_job, whole_match_routes, app.whole_match
        setup = routes.WHOLE_SETUP
    progress = job.progress_file(app, active)

    def finish(form, **fields):
        assert browser.submit(form, **fields)[0] == 303
        if worker := owner.worker:
            worker.thread.join(120)
            assert not worker.thread.is_alive()
        return progress.read()

    form = Forms(browser.page(setup)).find(routes.PAGE + "/start")
    with monkeypatch.context() as patch:
        if label == "conflict":
            patch.setattr(metadata, "distributions",
                          lambda **kw: [SimpleNamespace(version=v) for v in (A, B)])
        else:
            runtime(patch, label)

        def forbidden(*args, **kwargs):
            pytest.fail("Mandatory work ran on a read-only runtime")

        patch.setattr(session_batch, "execute_recorded_session_decision_v1", forbidden)
        patch.setattr(whole_match_job, "execute_match_decision_analysis_v1", forbidden)
        assert text("en", "automatic.state.unsupported_writer") in browser.page(setup)
        state = finish(form, objective="played_game_goal", analysis_effort="quick", random_seed="0")
        assert state["phase"] == "paused" and not state["refs"]
        for locale in ("en", "de"):
            page = browser.page(routes.OVERVIEW)
            if locale == "de":
                assert browser.submit(Forms(page).find("/actions/profile/language"),
                                      language=locale)[0] == 303
                page = browser.page(routes.OVERVIEW)
            watch = re.search('data-batch-watch="([^"]+)"', page)[1]
            status = json.loads(browser.page(watch + "/status"))
            message = text(locale, "automatic.state.unsupported_writer")
            assert message in page and message in status["label"]
            assert status["can_resume"] is False and routes.PAGE + "/resume" not in page
            assert message in browser.page(routes.PAGE)
            assert text(locale, "whole_review.failed") not in page
            assert text(locale, "whole_review.paused") not in page
            retry = {"action": routes.PAGE + "/resume", "values": {"binding": watch.split("/")[-1]}}
            assert finish(retry) == state
        assert archive_store(app) is None
    resume = Forms(browser.page(routes.OVERVIEW)).find(routes.PAGE + "/resume")
    completed = finish(resume)
    assert completed["phase"] == "finished" and len(completed["refs"]) == 1
    archive = archive_store(app)
    before = files(archive)
    runtime(monkeypatch, B)
    resume = Forms(browser.page(routes.OVERVIEW)).find(routes.PAGE + "/resume")
    reused = finish(resume)
    assert reused["phase"] == "finished" and reused["refs"] == completed["refs"]
    assert files(archive) == before


def test_read_only_match_reuses_one_game_then_resumes_only_the_gap(tmp_path, monkeypatch):
    from test_match_rollout_retention import make_managed
    from test_match_workspace_contracts import _observed_game, _set_game
    from test_whole_match_job import config, finish, restart, submit

    app, active = make_managed(tmp_path / "home")
    game = active.workspace.slots[1].observed_game
    workspace = _set_game(active.workspace, _observed_game(active.workspace.match_definition,
        match_position=5, plays=game.plays, declaration=game.declaration,
        declarer_player_id=game.declarer_player_id,
        perspective_initial_hand=game.perspective_initial_hand))
    assert active.capture.save_candidate(workspace) == "saved"
    active = opened(app, "matches")
    with app.whole_match.lock:
        whole_match_job.control(app, active, "start",
            whole_match_job.proof(active, None, requested_game=5), game=5,
            configuration=config(active))
        thread = app.whole_match.worker.thread
    scoped = finish(app, active, thread)
    original = files(archive_store(app))
    calls = []
    real = whole_match_job.execute_match_decision_analysis_v1

    def counted(*args, **kwargs):
        calls.append(kwargs["match_position"])
        return real(*args, **kwargs)

    monkeypatch.setattr(whole_match_job, "execute_match_decision_analysis_v1", counted)
    with monkeypatch.context() as patch:
        runtime(patch, B)
        state = finish(app, active, submit(app, active))
        assert state["phase"] == "paused" and not calls
        assert state["refs"] == {"5:3": ["reused", scoped["refs"]["5:3"][1]]}
        assert original == files(archive_store(app))
    app, active = restart(app, active)
    resumed = finish(app, active, submit(app, active, "resume"))
    assert resumed["phase"] == "finished" and calls == [2]
    assert resumed["refs"]["5:3"] == state["refs"]["5:3"]
