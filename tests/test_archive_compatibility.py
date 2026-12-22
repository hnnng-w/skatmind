"""Package transitions on genuine, disposable managed recordings."""

import importlib.metadata as metadata
from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

import pytest
from archive_comparison_fixture import original_comparisons
from historical_pre325_fixture import legacy_guided_source
from learning_archive_fixture_helpers import publish_fresh_archive
from test_automatic_historical_evidence import genuine_historical, legacy_candidate
from test_automatic_match_evidence import genuine_candidate, repack
from test_automatic_match_learning import save, setup_service
from test_frontend_language_switching import localized_server
from test_session_recorded_review import context_for, selection
from test_session_recorded_review_web import Browser, Forms
from whole_game_review_fixtures import ten_decision_document

import skatmind
from skatmind import _version
from skatmind import automatic_learning_compatibility as policy
from skatmind.app_web import pickup_review
from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.context import AppWebContextV1
from skatmind.app_web.saved_match_analyses import archive_store
from skatmind.app_web.session_recorded_review import (
    execute_recorded_session_decision_v1,
    project_recorded_session_decisions_v1,
)
from skatmind.app_web.stateful_localization import text
from skatmind.automatic_historical_evidence import (
    build_historical_capture_candidate,
    decode_historical_execution,
    decode_historical_source,
)
from skatmind.automatic_learning_codec import canonical_json, decode_json
from skatmind.automatic_learning_objects import manifest_bytes
from skatmind.automatic_learning_store import (
    StoreConflictError,
    initialize_automatic_learning_store_v1,
    resume_automatic_learning_store_v1,
)
from skatmind.automatic_match_evidence import build_managed_match_source

__all__ = ["genuine_historical", "legacy_candidate", "localized_server"]

A = "0.17.0"
B = "0.17.0+p12.probe"


def runtime(patch, label):
    patch.setattr(skatmind, "__version__", label)
    patch.setattr(_version, "__version__", label)
    patch.setattr(metadata, "version", lambda name: label)
    patch.setattr(metadata, "distributions", lambda **kw: [SimpleNamespace(version=label)])


@pytest.mark.parametrize("label", [B, "0.17.0+p12.unsupported", "0+unknown"])
def test_unsupported_runtime_cannot_initialize_or_displace(tmp_path, monkeypatch, label):
    app, service = setup_service(tmp_path)
    save(app)
    assert service.update().status == "prepared"
    store = service.store
    before = files(store)
    save(app, "another")
    runtime(monkeypatch, label)
    assert service.update().status == "unsupported_writer"
    assert files(store) == before
    root = tmp_path / "absent"
    with pytest.raises(ValueError):
        initialize_automatic_learning_store_v1(root)
    assert not root.exists()
    assert service.inspect().status == "outdated"
    obj, record = legacy_guided_source()
    assert decode_historical_source(obj, record).record == record


def files(store):
    return {p: p.read_bytes() for p in store.root.rglob("*") if p.is_file()}


def test_exact_execution_and_decision_coverage_after_restart(tmp_path, monkeypatch):
    app, active = context_for(tmp_path)
    execute_recorded_session_decision_v1(app, active, selection=selection(active))
    store = archive_store(app)
    service = AutomaticMatchLearningServiceV1.open(app)
    assert service.update().status == "prepared"
    first = store.snapshot().manifest
    original, = first.sources
    support_second_writer(monkeypatch)
    for _ in range(2):
        execute_recorded_session_decision_v1(app, active, selection=selection(active))
        assert active.evidence_notice[1] == "saved"
    save(app, "new-match")
    assert service.update().status == "prepared"
    current = store.snapshot().manifest
    assert current.previous_generation == first.current_generation
    assert original in current.sources and len(current.sources) == 2
    assert {decode_json(store.read_object(s.object_ref).payload)["package_version"]
            for s in current.sources} == {A, B}
    assert len(current.evidence) == 2
    assert [decode_json(store.read_object(e.envelope).payload)["package_version"]
            for e in current.evidence] == [A, B]
    assert all(store.read_object(e.envelope).dependencies == (original.object_ref,)
               for e in current.evidence)
    restarted = AutomaticMatchLearningServiceV1.open(AppWebContextV1.create(app.managed_home))
    assert restarted.inspect().status == "reconstruction_needed"
    assert restarted.update().status == "rebuilt"
    coverage = restarted.consume(lambda bundle: {v.name: v.value for v in bundle.session_coverage})
    assert (coverage["covered_decisions"], coverage["retained_executions"]) == ("1", "2")
    assert store.snapshot().manifest == current
    # Both source-only and mixed-writer originals must come from this strict pass.
    with monkeypatch.context() as patch:
        patch.setattr("skatmind.automatic_learning_store._DELIVERY_RECEIPT_MAX_OBJECTS", 1)
        patch.setattr(restarted.store, "read_object", lambda ref: pytest.fail("Redundant read"))
        resumed, inventory, _ = restarted._capture(restarted.store)
        assert restarted._delivery_snapshot_receipt is None
        assert resumed.manifest == current
        assert {record for _, record, _ in inventory.sources} == set(current.sources)
        assert all(obj == store.read_object(record.object_ref)
                   for obj, record, _ in inventory.sources)


def support_second_writer(patch):
    runtime(patch, B)
    patch.setattr(policy, "READERS", {**policy.READERS, B: policy.READERS[A].copy()})
    patch.setattr(policy, "WRITERS", {**policy.WRITERS, B: policy.WRITERS[A].copy()})
    patch.setattr(policy, "DEPENDENCIES", policy.DEPENDENCIES | {(A, B), (B, B)})


@pytest.mark.parametrize("defect", ["providers", "missing", "module", "export", "reader_only"])
def test_no_mutating_store_path_inherits_read_authority(tmp_path, monkeypatch, defect):
    store = initialize_automatic_learning_store_v1(tmp_path / "store")
    candidate = next(original_comparisons())
    store.publish_object(candidate.objects[0])
    before = store.snapshot().manifest
    preview = store.preview_cleanup(expected_manifest=before.fingerprint)
    assert preview.files
    original = files(store)
    if defect == "providers":
        monkeypatch.setattr(metadata, "distributions",
                            lambda **kw: [SimpleNamespace(version=v) for v in (A, B)])
    elif defect == "missing":
        def absent(name):
            raise metadata.PackageNotFoundError(name)
        monkeypatch.setattr(metadata, "version", absent)
    elif defect == "module":
        monkeypatch.setattr(_version, "__version__", B)
    elif defect == "export":
        monkeypatch.setattr(skatmind, "__version__", B)
    else:
        runtime(monkeypatch, B)
        monkeypatch.setitem(policy.READERS, B, policy.READERS[A])
    for action in (lambda: store.begin_candidate(candidate.objects),
                   lambda: store.publish_object(candidate.objects[1]),
                   lambda: store.update_manifest(before, expected_manifest=before.fingerprint),
                   lambda: store.commit_cleanup(preview)):
        with pytest.raises(policy.UnsupportedWriter):
            action()
        assert not store._coordinator.candidates and files(store) == original


def test_native_rejection_before_initialization_and_before_empty_success(
        localized_server, monkeypatch):
    app = localized_server.app_context
    save(app)
    browser = Browser(localized_server)
    route = "/learning/automatic/update"
    with monkeypatch.context() as patch:
        runtime(patch, B)
        status, _, raw = browser.submit(Forms(browser.page("/learning")).find(route))
        assert status == 409 and text("en", "automatic.state.unsupported_writer") in raw.decode()
        assert not (app.managed_home.root / "automatic-learning").exists()
    assert browser.submit(Forms(browser.page("/learning")).find(route))[0] == 303
    store = archive_store(app)
    before = files(store)
    runtime(monkeypatch, B)
    assert browser.submit(Forms(browser.page("/learning")).find(route))[0] == 409
    assert len(app.automatic_match_learning.inspect().generation.recipe.source_version_ids) == 1
    assert files(store) == before


@pytest.fixture(scope="module")
def ordinary():
    return genuine_candidate()


@pytest.mark.parametrize("defect", [
    "producer", "package_version", "version", "producer_contract", "extra", "missing",
    "codec", "dependency", "retained_result",
])
def test_incompatible_evidence_fails_before_reservation(tmp_path, ordinary, defect):
    store = initialize_automatic_learning_store_v1(tmp_path / "store")
    before = store.snapshot().manifest
    original = files(store)
    data = decode_json(ordinary.objects[1].payload)
    if defect == "missing":
        del data["producer_contract"]
    elif defect == "retained_result":
        data["downloads"][0]["sha256"] = "0" * 64
    elif defect not in ("codec", "dependency"):
        data[defect] = True if defect in ("version", "producer_contract") else B
    candidate = repack(ordinary, data, codec=99 if defect == "codec" else 2)
    if defect == "dependency":
        report = replace(candidate.objects[1], dependencies=())
        candidate = replace(candidate, objects=(ordinary.objects[0], report),
                            evidence=replace(candidate.evidence, envelope=report.reference))
    with pytest.raises(ValueError):
        store.begin_evidence(candidate, before)
    assert not store._coordinator.candidates and files(store) == original


def test_typed_reservation_cannot_authorize_another_manifest(tmp_path, ordinary):
    store = initialize_automatic_learning_store_v1(tmp_path / "store")
    before = store.snapshot().manifest
    requested, reservation = store.begin_evidence(ordinary, before)
    for obj in ordinary.objects:
        assert store.publish_object(obj, candidate=reservation) == "saved"
    changed = replace(requested, excluded_analysis_ids=(ordinary.evidence.identity,))
    assert store.update_manifest(changed, expected_manifest=before.fingerprint,
                                 candidate=reservation).status == "conflict"
    assert store._manifest() == before
    assert store.update_manifest(requested, expected_manifest=before.fingerprint,
                                 candidate=reservation).status == "saved"


def test_frozen_attempt_cannot_adopt_another_writers_original(tmp_path, monkeypatch, ordinary):
    store = initialize_automatic_learning_store_v1(tmp_path / "store")
    other = resume_automatic_learning_store_v1(store.root)
    empty = store.snapshot().manifest
    original = files(store)
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        pending = genuine_candidate(decision=29)
        assert ordinary.source.source_version == pending.source.source_version
        assert ordinary.source.object_ref != pending.source.object_ref
        _, reservation = other.begin_evidence(pending, empty)
    requested, winner = store.begin_evidence(ordinary, empty)
    for obj in ordinary.objects:
        assert store.publish_object(obj, candidate=winner) == "saved"
    assert store.update_manifest(requested, expected_manifest=empty.fingerprint,
                                 candidate=winner).status == "saved"
    # Windows locks the coordination byte until the losing reservation is released.
    original[store.root / "manifest.json"] = manifest_bytes(requested)
    for obj in ordinary.objects:
        original[store.root / obj.area / (obj.reference.fingerprint + ".json")] = obj.raw
    support_second_writer(monkeypatch)
    with pytest.raises(StoreConflictError):
        other.publish_object(pending.objects[0], candidate=reservation)
    other.release_candidate(reservation)
    with pytest.raises(StoreConflictError):
        other.begin_evidence(pending, empty)
    with pytest.raises(ValueError, match="different original"):
        other.begin_evidence(pending, requested)
    assert not store._coordinator.candidates and files(store) == original
    source = policy.decode_original(ordinary.objects[0], ordinary.source)
    live = build_managed_match_source(source.document)
    assert policy.resolve_source(live, other, requested) == (
        ordinary.objects[0], ordinary.source, source.snapshot)
    obj, record, snapshot = live
    with pytest.raises(ValueError, match="disagrees"):
        policy.resolve_source((obj, replace(record, revision=record.revision + 1), snapshot),
                              other, requested)
    monkeypatch.setattr(policy, "DEPENDENCIES", {(A, A), (B, B)})
    with pytest.raises(policy.UnsupportedWriter):
        policy.for_execution(live, store)
    assert files(store) == original


def test_both_historical_reconstructions_use_original_package(
        tmp_path, monkeypatch, legacy_candidate, genuine_historical):
    draft, execution, native = genuine_historical
    obj, record = legacy_guided_source()
    source = decode_historical_source(obj, record)
    imported = build_historical_capture_candidate("imported", 0, execution, native)
    store = initialize_automatic_learning_store_v1(tmp_path / "store")
    publish_fresh_archive(store, store.snapshot(), (legacy_candidate, imported),
                          live_historical=True)
    original = files(store)
    runtime(monkeypatch, "0+unknown")
    assert decode_historical_source(obj, record) == source
    retained = decode_historical_execution(
        legacy_candidate.objects[1], legacy_candidate.evidence, source)
    assert retained.guided_draft == draft
    with pytest.raises(ValueError):
        decode_historical_execution(legacy_candidate.objects[1], legacy_candidate.evidence,
                                    replace(source, package=B))
    for value in (legacy_candidate, imported):
        actual = store.read_evidence(value.evidence.identity)
        assert actual.download("request")[1] == execution.request_json_bytes
        assert actual.download("result")[1] == execution.result_json_bytes
    assert files(store) == original


def test_legacy_comparisons_remain_headerless_and_exact(tmp_path, monkeypatch):
    candidates = tuple(original_comparisons())
    assert len(candidates) == 7
    store = initialize_automatic_learning_store_v1(tmp_path / "comparisons")
    before = publish_fresh_archive(store, store.snapshot(), candidates)
    original = files(store)
    runtime(monkeypatch, "0+unknown")
    store = resume_automatic_learning_store_v1(store.root)
    admitted = {}
    assert store.snapshot(_admitted=admitted).manifest == before
    for candidate in candidates:
        obj = candidate.objects[1]
        data = decode_json(obj.payload)
        assert set(data) == {"request", "result"}
        retained = admitted[candidate.evidence.identity]
        for key in data:
            name = f"{candidate.evidence.evidence_class}-{key}.json"
            assert retained.download(key) == (name, canonical_json(data[key]) + b"\n")
    assert files(store) == original


@pytest.mark.parametrize("index,codec", [(0, 2), (1, 5), (2, 6), (3, 2), (4, 2), (5, 2), (6, 2)])
def test_real_comparison_requires_writer_before_work_and_reopens(
        tmp_path, monkeypatch, index, codec):
    app, _ = setup_service(tmp_path)
    store = archive_store(app, initialize=True)
    candidate = tuple(original_comparisons())[index]
    source = policy.decode_original(candidate.objects[0], candidate.source)
    old = policy.decode_report(candidate.objects[1], candidate.evidence, source,
                               candidate.objects[0])
    decision = old.comparison.decision
    session = candidate.source.source_version.source.family == "session"

    def run():
        return pickup_review.run_saved_pickup(app, decision, source.document, session=session,
            guard=lambda: True, cancelled=lambda: False, publication=nullcontext)

    original = files(store)
    with monkeypatch.context() as patch:
        runtime(patch, B)
        for method in ("compare_auction", "compare_pickup"):
            patch.setattr(pickup_review, method, lambda *a, **k: pytest.fail("unexpected analysis"))
        with pytest.raises(policy.UnsupportedWriter):
            run()
        assert files(store) == original and not store._coordinator.candidates
    # Bind an A source before the genuine second execution. Do not copy its result.
    before = store._manifest()
    assert store.publish_object(candidate.objects[0]) == "saved"
    requested = replace(before, revision=1, sources=(candidate.source,),
                        objects=(candidate.objects[0].entry,))
    assert store.update_manifest(requested, expected_manifest=before.fingerprint).status == "saved"
    support_second_writer(monkeypatch)
    entry, status = run()
    assert status == "computed" and entry.envelope.codec_version == codec
    restarted = resume_automatic_learning_store_v1(store.root)
    report = restarted.read_object(entry.envelope)
    assert report.dependencies == (candidate.source.object_ref,)
    data = decode_json(report.payload)
    assert data["package_version"] == B and data["producer"] == decision.method
    retained = restarted.read_evidence(entry.identity)
    assert retained.comparison.decision == decision
    assert retained.download("request") == old.download("request")
    if retained.comparison.status == "complete":
        assert run() == (entry, "reused")
    for change in ({"package_version": A}, {"producer_contract": True}, {"extra": True}):
        wire = replace(report, payload=canonical_json({**data, **change}))
        bad = replace(candidate, objects=(candidate.objects[0], wire),
                      evidence=replace(entry, envelope=wire.reference))
        with pytest.raises(ValueError):
            store.begin_evidence(bad, store._manifest())
        assert not store._coordinator.candidates


@pytest.mark.parametrize("loss", ["source", "report"])
def test_compatibility_loss_cannot_replace_mixed_current(tmp_path, monkeypatch, loss):
    app, active = context_for(tmp_path)
    save(app)
    if loss == "report":
        execute_recorded_session_decision_v1(app, active, selection=selection(active))
    service = AutomaticMatchLearningServiceV1.open(app)
    assert service.update().status == "prepared"
    with monkeypatch.context() as patch:
        support_second_writer(patch)
        if loss == "source":
            save(app, "new")
        else:
            execute_recorded_session_decision_v1(app, active, selection=selection(active))
        result = service.update()
        assert result.status == "prepared"
        assert len(result.generation.recipe.source_version_ids) == (3 if loss == "source" else 2)
    restarted = AutomaticMatchLearningServiceV1.open(AppWebContextV1.create(app.managed_home))
    store = service.store
    original = files(store)
    assert restarted.inspect().status == "excluded"
    assert restarted.update().status == "unsupported"
    assert files(store) == original and not store._coordinator.candidates
    if loss == "report":
        assert len(store.snapshot().available_evidence_ids) == 1


def test_fifteen_executions_cover_ten_decisions(tmp_path, monkeypatch):
    doc = ten_decision_document(bid_value=18)
    app, active = context_for(tmp_path, doc.state, doc.decision_checkpoints)
    decisions = project_recorded_session_decisions_v1(active).decisions
    assert len(decisions) == 10
    for rows in (decisions[:5], decisions):
        if len(rows) == 10:
            support_second_writer(monkeypatch)
        for row in rows:
            execute_recorded_session_decision_v1(app, active, selection=row.selection)
            assert active.evidence_notice[1] == "saved"
    service = AutomaticMatchLearningServiceV1.open(app)
    assert service.update().status == "prepared"
    coverage = service.consume(lambda b: {v.name: v.value for v in b.session_coverage})
    assert coverage["retained_executions"] == "15"
    assert coverage["covered_decisions"] == coverage["eligible_decisions"] == "10"
