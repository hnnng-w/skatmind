"""Physical archive work and authority at retention, selection and preparation boundaries."""

from dataclasses import replace

import pytest
from automatic_learning_helpers import commit_fixture, evidence_fixture
from learning_archive_fixture_helpers import measure_work, publish_fresh_archive
from test_automatic_learning_delivery_receipt import rewrite_same_metadata
from test_automatic_match_evidence import genuine_candidate
from test_automatic_match_learning import save
from test_automatic_match_learning_evidence import forbid_execution
from test_automatic_session_evidence import genuine
from test_frontend_language_switching import localized_server
from test_match_evidence_retention import execute, managed
from test_session_recorded_review import context_for, selection
from test_session_recorded_review_web import Browser, Forms

from skatmind import automatic_learning_io as io
from skatmind import automatic_learning_store as storage
from skatmind.app_web import automatic_match_learning as learning
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE, archive_store
from skatmind.app_web.session_recorded_review import execute_recorded_session_decision_v1

__all__ = ["localized_server", "managed"]


def test_new_report_checks_exact_closure_including_existing_source(tmp_path, monkeypatch):
    store = storage.initialize_automatic_learning_store_v1(tmp_path / "archive")
    before, (source, _, _) = commit_fixture(store, generation=True)
    entry, obj = evidence_fixture(before.sources[0], source, run=2)
    assert store.publish_object(obj) == "saved"
    requested = replace(before, revision=before.revision + 1,
        evidence=(*before.evidence, entry), objects=(*before.objects, obj.entry))
    path = io.object_path(store.root, source.reference)
    original = path.read_bytes()
    rewrite_same_metadata(path)
    with pytest.raises(ValueError, match="intact dependencies"):
        store.update_manifest(requested, expected_manifest=before.fingerprint)
    assert store._manifest() == before
    path.write_bytes(original)
    work = measure_work(monkeypatch, store)
    assert store.update_manifest(requested, expected_manifest=before.fingerprint).status == "saved"
    assert work["object_reads"] == 2
    assert work["object_bytes"] == len(original) + len(obj.raw)
    assert not work["admissions"]


def test_normal_and_duplicate_saves_do_not_admit_prior_executions(tmp_path, monkeypatch):
    app, active = context_for(tmp_path)
    store = archive_store(app, initialize=True)
    prior = genuine_candidate()
    before = publish_fresh_archive(store, store.snapshot(), (prior,))
    work = measure_work(monkeypatch, store)
    for _ in range(2):
        work.clear()
        execute_recorded_session_decision_v1(app, active, selection=selection(active))
        assert active.evidence_notice[1] == "saved"
        assert work["admissions"] == 0
        assert work["object_reads"] == 3  # Dependency plus two new or two occupied objects.
        assert work["manifest_publications"] == work["reservations"] == 1
        assert not store._coordinator.candidates and store._coordinator.lease is None
    after = store.snapshot()
    assert after.manifest.revision == before.revision + 1
    assert after.available_evidence_ids == (prior.evidence.identity, active.evidence_notice[2])
    assert store.read_evidence(active.evidence_notice[2]).execution == active.execution


def test_match_saves_reuse_no_prior_execution_authority(managed, monkeypatch):
    app, active = managed
    store = archive_store(app, initialize=True)
    work = measure_work(monkeypatch, store)
    for _ in range(2):
        work.clear()
        assert execute(app, active).status == "applied"
        assert active.evidence_notice[1] == "saved"
        assert work["admissions"] == 0 and work["object_reads"] == 3
        assert work["reservations"] == work["manifest_publications"] == 1
    assert store.snapshot().available_evidence_ids == (active.evidence_notice[2],)


def test_saved_choices_admit_once_per_post_and_reauthorize_each_get(
        localized_server, tmp_path, monkeypatch):
    browser = Browser(localized_server)
    app = localized_server.app_context
    store = archive_store(app, initialize=True)
    candidates = (genuine_candidate(), genuine(tmp_path / "other")[0])
    manifest = publish_fresh_archive(store, store.snapshot(), candidates)
    forbid_execution(monkeypatch)
    work = measure_work(monkeypatch, store)
    for family, candidate in zip(("matches", "sessions"), candidates, strict=True):
        token = app.saved_match_analyses.token(manifest.space_id, candidate.evidence)
        path = f"/{family}/saved-analyses/{token}"
        page = browser.page(path)
        for choice in ("exclude", "include"):
            form = Forms(page).find(SELECTION_ROUTE)
            assert form["values"]["choice"] == choice
            work.clear()
            status, headers, _ = browser.submit(form)
            assert status == 303 and headers["location"] == path
            assert work["admissions"] == work["manifest_publications"] == 1
            assert work["object_reads"] == len(manifest.objects)
            assert not work["object_publications"]
            work.clear()
            page = browser.page(path)
            assert work["admissions"] == 1 and work["retained_results_loaded"] == 2
            assert work["object_reads"] == 2 * len(manifest.objects) + 2
            assert browser.submit(form)[0] == 409
            current = store._manifest()
            assert current.evidence == manifest.evidence
            assert current.excluded_analysis_ids == (
                (candidate.evidence.identity,) if choice == "exclude" else ())
    assert app.automatic_match_learning is None or app.automatic_match_learning.attempt is None


@pytest.mark.parametrize("change", ("source", "envelope", "unrelated", "limit", "missing"))
def test_saved_page_rechecks_bytes_under_pin_and_falls_back_to_strict_admission(
        localized_server, tmp_path, monkeypatch, change):
    browser = Browser(localized_server)
    app = localized_server.app_context
    store = archive_store(app, initialize=True)
    match, other = genuine_candidate(), genuine(tmp_path / "other")[0]
    manifest = publish_fresh_archive(store, store.snapshot(), (match, other))
    path = "/matches/saved-analyses/" + app.saved_match_analyses.token(
        manifest.space_id, match.evidence)
    handler = localized_server.RequestHandlerClass
    send = handler._send_bytes
    work = measure_work(monkeypatch, store)
    reached = []

    def intervene(self, status, content, **kwargs):
        if self.path == path and status == 200:
            assert set(store._coordinator.pins) == {obj.reference for obj in match.objects}
            assert work["admissions"] == 1
            if change == "limit":
                monkeypatch.setattr(storage, "_DELIVERY_RECEIPT_MAX_BYTES", 1)
            else:
                ref = (other.evidence.envelope if change == "unrelated" else
                       match.source.object_ref if change == "source" else match.evidence.envelope)
                target = io.object_path(store.root, ref)
                if change == "missing":
                    target.unlink()
                else:
                    rewrite_same_metadata(target)
            reached.append(True)
        return send(self, status, content, **kwargs)

    monkeypatch.setattr(handler, "_send_bytes", intervene)
    status, _, raw = browser.request("GET", path)
    available = change in ("unrelated", "limit")
    assert reached == [True] and work["admissions"] == 2
    assert status == (200 if available else 409)
    assert (b'id="saved-analysis"' in raw) == available


@pytest.mark.parametrize("fallback", (False, True))
def test_preparation_admissions_and_exact_reconstruction(tmp_path, monkeypatch, fallback):
    app, active = context_for(tmp_path)
    execute_recorded_session_decision_v1(app, active, selection=selection(active))
    store = archive_store(app)
    if fallback:
        monkeypatch.setattr(storage, "_DELIVERY_RECEIPT_MAX_BYTES", 1)
    service = learning.AutomaticMatchLearningServiceV1.open(app)
    assert service.inspect().status == "missing"
    forbid_execution(monkeypatch)
    work = measure_work(monkeypatch, store)
    first = service.update()
    assert first.status == "prepared"
    assert first.generation.recipe.evidence_ids == (active.evidence_notice[2],)
    # Strict ordered bulk admission and new descriptor admission. Unbounded
    # inputs also require independent capture and post-build admission.
    assert work["admissions"] == (4 if fallback else 2)
    assert work["retained_results_loaded"] == work["admissions"]
    installed = service._installed
    work.clear()
    assert service.update().status == "reused"
    assert service._installed is installed
    assert work["admissions"] == (3 if fallback else 0)
    assert not work["manifest_publications"] and not work["reservations"]
    restarted = learning.AutomaticMatchLearningServiceV1.open(app)
    assert restarted.inspect().status == "reconstruction_needed"
    work.clear()
    assert restarted.update().status == "rebuilt"
    assert restarted._installed.generation == installed.generation
    assert work["admissions"] == (4 if fallback else 1)
    assert not store._coordinator.candidates and not store._coordinator.pins
    assert store._coordinator.lease is None


def test_update_post_validates_form_and_new_view_then_checks_headers_independently(
        localized_server, monkeypatch):
    browser = Browser(localized_server)
    app = localized_server.app_context
    save(app)
    route = "/learning/automatic/update"
    form = Forms(browser.page("/learning")).find(route)
    service = app.automatic_match_learning
    inspect = service._inspect
    inspections = []

    def checked(store):
        result = inspect(store)
        inspections.append(result[0].status)
        return result

    monkeypatch.setattr(service, "_inspect", checked)
    status, headers, _ = browser.submit(form)
    assert status == 303 and inspections == ["missing", "current", "current"]
    installed = service._installed
    inspections.clear()
    assert 'id="learning-result"' in browser.page(headers["location"].split("#")[0])
    assert inspections == ["current", "current"]
    assert browser.submit(form)[0] == 409
    assert service._installed is installed


@pytest.mark.parametrize("change", ("owner", "replacement", "attempt", "archive"))
def test_update_rejects_changes_between_form_resolution_and_preparation(
        localized_server, monkeypatch, change):
    app = localized_server.app_context
    path, _ = save(app)
    store = archive_store(app, initialize=True)
    browser = Browser(localized_server)
    form = Forms(browser.page("/learning")).find("/learning/automatic/update")
    service = app.automatic_match_learning
    original = service.update
    reached = []

    def intervene(*, expected):
        reached.append(True)
        if change == "replacement":
            other = path.with_suffix(".copy")
            other.write_bytes(path.read_bytes())
            other.replace(path)
        elif change == "owner":
            service.store = storage.AutomaticLearningStoreV1(store.root)
        elif change == "attempt":
            service.attempt = object()
        else:
            publish_fresh_archive(store, store.snapshot(), (genuine_candidate(),))
        return original(expected=expected)

    monkeypatch.setattr(service, "update", intervene)
    monkeypatch.setattr(learning, "build_automatic_match_bundle",
                        lambda *a, **kw: pytest.fail("A stale form started preparation"))
    assert browser.submit(form)[0] == 409 and reached == [True]
    assert not store._manifest().generations and service._installed is None
    assert not store._coordinator.candidates and not store._coordinator.pins


def test_changed_selection_keeps_previous_generation_and_original(tmp_path, monkeypatch):
    app, active = context_for(tmp_path)
    execute_recorded_session_decision_v1(app, active, selection=selection(active))
    store = archive_store(app)
    service = learning.AutomaticMatchLearningServiceV1.open(app)
    assert service.update().status == "prepared"
    first = store._manifest()
    entry, = first.evidence
    original = store.read_evidence(entry.identity).download("result")
    forbid_execution(monkeypatch)
    work = measure_work(monkeypatch, store)
    for excluded in ((entry.identity,), ()):
        before = store._manifest()
        requested = replace(before, revision=before.revision + 1,
                            excluded_analysis_ids=excluded)
        result = store.update_manifest(requested, expected_manifest=before.fingerprint)
        assert result.status == "saved"
        assert service.inspect().status in ("excluded", "outdated")
        work.clear()
        assert service.update().status == "prepared"
        assert work["admissions"] == (1 if excluded else 2)
        assert work["manifest_publications"] == 1
        latest = store._manifest()
        assert latest.previous_generation == before.current_generation
        assert service._installed.generation.recipe.evidence_ids == (
            () if excluded else (entry.identity,))
        assert store.read_evidence(entry.identity).download("result") == original
    assert latest.current_generation == first.current_generation


def test_absent_store_form_cannot_initialize_after_identical_file_replacement(
        localized_server, monkeypatch):
    app = localized_server.app_context
    path, _ = save(app)
    browser = Browser(localized_server)
    form = Forms(browser.page("/learning")).find("/learning/automatic/update")
    service = app.automatic_match_learning
    original = service.update
    changed = []

    def replace_before_update(*, expected):
        assert expected.store is None
        other = path.with_suffix(".copy")
        other.write_bytes(path.read_bytes())
        other.replace(path)
        changed.append(True)
        return original(expected=expected)

    monkeypatch.setattr(service, "update", replace_before_update)
    assert browser.submit(form)[0] == 409 and changed == [True]
    assert not (app.managed_home.root / "automatic-learning").exists()
    assert service._installed is service.store is None


@pytest.mark.parametrize("change", ("selection", "report", "source"))
def test_changed_input_after_unlocked_build_prevents_publication(tmp_path, monkeypatch, change):
    app, active = context_for(tmp_path)
    execute_recorded_session_decision_v1(app, active, selection=selection(active))
    store = archive_store(app)
    before = store.snapshot().manifest
    service = learning.AutomaticMatchLearningServiceV1.open(app)
    build = learning.build_mixed_bundle
    reached = []

    def intervene(*args, **kwargs):
        result = build(*args, **kwargs)
        assert store._coordinator.pins and store._coordinator.candidates
        if change == "selection":
            requested = replace(before, revision=before.revision + 1,
                                excluded_analysis_ids=(before.evidence[0].identity,))
            assert store.update_manifest(requested,
                expected_manifest=before.fingerprint).status == "saved"
        else:
            ref = (before.evidence[0].envelope if change == "report"
                   else before.sources[0].object_ref)
            rewrite_same_metadata(io.object_path(store.root, ref))
        reached.append(True)
        return result

    monkeypatch.setattr(learning, "build_mixed_bundle", intervene)
    assert service.update().status == "conflict" and reached == [True]
    assert service._installed is None and not store._manifest().generations
    assert bool(store._manifest().excluded_analysis_ids) == (change == "selection")
    assert not store._coordinator.candidates and not store._coordinator.pins
    assert store._coordinator.lease is None
