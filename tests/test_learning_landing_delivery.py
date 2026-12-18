"""Passive Learning responses, with capture/final byte checks and real retained evidence."""

from dataclasses import replace
from time import perf_counter

import pytest
from learning_archive_fixture_helpers import measure_work, publish_fresh_archive, work_phase
from test_automatic_learning_bulk_read import passive_browser
from test_automatic_learning_delivery_receipt import rewrite_same_metadata
from test_automatic_learning_entry_language import observe_passive
from test_automatic_match_evidence import genuine_candidate
from test_automatic_match_learning import save
from test_frontend_language_switching import localized_server
from test_match_decision_analysis import _complete_workspace

from skatmind.app_web.automatic_learning_controller import automatic_controller
from skatmind.app_web.context import AppWebContextV1
from skatmind.app_web.saved_match_analyses import archive_store

__all__ = ["localized_server", "passive_browser"]


@pytest.fixture(scope="module")
def candidate():
    start = perf_counter()
    result = genuine_candidate()
    print({"fixture_execution_seconds": perf_counter() - start})
    return result


@pytest.fixture
def landing(localized_server, candidate, monkeypatch):
    app = localized_server.app_context
    path, document = save(app, workspace=_complete_workspace())
    store = archive_store(app, initialize=True)
    with work_phase(monkeypatch, store, "landing_fixture_publication"):
        publish_fresh_archive(store, store.snapshot(), (candidate,))
    with work_phase(monkeypatch, store, "landing_explicit_update"):
        controller = automatic_controller(app)
        assert controller.service.update().status == "prepared"
    return app, store, path, document


@pytest.fixture
def empty_landing(localized_server):
    app = localized_server.app_context
    path, document = save(app)
    controller = automatic_controller(app)
    assert controller.service.update().status == "prepared"
    return app, controller.service.store, path, document


@pytest.mark.parametrize("fallback", (False, True))
def test_result_get_work_includes_independent_final_and_guarded_closure(
    landing, passive_browser, monkeypatch, fallback,
):
    import skatmind.automatic_learning_store as storage

    app, _, _, _ = landing
    controller = automatic_controller(app)
    service = controller.service
    view = controller.capture()
    store = service.store
    manifest = view.binding.resumed.manifest
    generation = manifest.current_generation
    original = store.read_evidence(manifest.evidence[0].identity).download("result")[1]
    # This fresh archive contains exactly the generation, its Report and its source.
    assert len(manifest.objects) == 3 and service._delivery_snapshot_receipt is not None
    if fallback:
        monkeypatch.setattr(storage, "_DELIVERY_RECEIPT_MAX_OBJECTS", 1)
    observe_passive(monkeypatch)
    counts = measure_work(monkeypatch, store)
    inspect, read = service._inspect, store._read
    def inspected(owner):
        counts["inspections"] += 1
        if store._coordinator.pins:
            counts["pinned_inspections"] += 1
        return inspect(owner)
    def reading(ref):
        counts["envelopes"] += 1
        return read(ref)
    monkeypatch.setattr(service, "_inspect", inspected)
    monkeypatch.setattr(store, "_read", reading)
    review = view.base + "/all"
    download = view.base + "/evidence/0/result.json"
    routes = (review, download) if fallback else (
        review, review, view.base + "/source/0", view.base + "/evidence/0",
        download, "/learning/automatic", "/learning")
    total = sum(row.reference.size_bytes for row in manifest.objects)
    for path in routes:
        counts.clear()
        status, headers, raw = passive_browser.request("GET", path)
        assert status == 200 and not store._coordinator.pins
        if path == download:
            assert "content-disposition" in headers and raw == original
        elif path == review:
            assert b'id="learning-result"' in raw
        else:
            assert view.base.encode() in raw
        print({"route": path, "fallback": fallback, "work": dict(counts)})
        # Two complete snapshots, one guarded pin pass, one descriptor per inspection.
        assert counts["inspections"] == 2 and counts["pinned_inspections"] == 1
        assert counts["object_reads"] == 3 * len(manifest.objects) + 2
        assert counts["object_bytes"] == 3 * total + 2 * generation.size_bytes
        assert counts["envelopes"] == (counts["object_reads"] if fallback else 2)
        assert counts["admissions"] == counts["retained_results_loaded"] == (2 if fallback else 0)


@pytest.mark.parametrize("fallback", (False, True))
def test_fresh_and_unchanged_get_share_work_but_keep_both_boundaries(
    landing, localized_server, passive_browser, monkeypatch, fallback,
):
    import skatmind.app_web.automatic_match_inventory as inventory
    import skatmind.app_web.automatic_session_inventory as sessions
    import skatmind.automatic_learning_store as storage
    from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1

    old, store, path, _document = landing
    before = {p: p.read_bytes() for p in old.managed_home.root.rglob("*") if p.is_file()}
    app = localized_server.app_context = AppWebContextV1.create(old.managed_home)
    observe_passive(monkeypatch)
    for name in ("build_mixed_bundle", "build_historical_bundle"):
        monkeypatch.setattr("skatmind.app_web.automatic_match_learning." + name,
                            lambda *a, **kw: pytest.fail("Passive preparation"))
    if fallback:
        monkeypatch.setattr(storage, "_DELIVERY_RECEIPT_MAX_OBJECTS", 1)
    counts = measure_work(monkeypatch, store)
    inspect, capture = AutomaticMatchLearningServiceV1._inspect, inventory._capture
    def inspected(service, owner):
        counts["inspections"] += 1
        return inspect(service, owner)
    def captured(root):
        counts["recording_inventory_captures"] += 1
        return capture(root)
    monkeypatch.setattr(AutomaticMatchLearningServiceV1, "_inspect", inspected)
    monkeypatch.setattr(inventory, "_capture", captured)
    monkeypatch.setattr(sessions, "_capture", captured)
    for first in (True, False):
        counts.clear()
        start = perf_counter()
        assert passive_browser.request("GET", "/learning")[0] == 200
        assert counts["inspections"] == 2
        expected_admissions = (4 if first else 2) if fallback else (2 if first else 0)
        assert counts["admissions"] == expected_admissions
        assert counts["retained_results_loaded"] == counts["admissions"]
        assert counts["object_reads"] > 0
        assert counts["reservations"] == counts["manifest_publications"] == 0
        assert not app.automatic_match_learning.store._coordinator.pins
        assert app.automatic_match_learning._installed is None
        print({"first_get": first, "fallback": fallback, "seconds": perf_counter() - start,
               "work": dict(counts)})
    assert all(p.read_bytes() == raw for p, raw in before.items())
    assert path.read_bytes() == before[path]


@pytest.mark.parametrize("change", ("source", "same_metadata", "manifest", "attempt",
                                   "installed", "store", "controller"))
@pytest.mark.parametrize("boundary", ("render", "headers"))
def test_landing_scope_never_authorizes_changed_final_delivery(
    empty_landing, localized_server, passive_browser, monkeypatch, change, boundary,
):
    import skatmind.app_web.automatic_learning_http as http
    from skatmind.app_web.automatic_learning_controller import AutomaticLearningController
    from skatmind.app_web.server import SkatMindAppWebRequestHandlerV1 as Handler
    from skatmind.automatic_learning_io import object_path
    from skatmind.automatic_learning_objects import manifest_bytes
    from skatmind.automatic_learning_store import AutomaticLearningStoreV1

    app, _archive, path, _document = empty_landing
    service = app.automatic_match_learning
    old_store = service.store
    manifest = old_store.snapshot().manifest
    other = AutomaticLearningStoreV1(old_store.root) if change == "store" else None
    observe_passive(monkeypatch)
    fired = []
    def mutate():
        if fired:
            return
        fired.append(True)
        assert old_store._coordinator.pins  # Pin survives rendering and the final header boundary.
        if change == "source":
            rewrite_same_metadata(path)
        elif change == "same_metadata":
            rewrite_same_metadata(object_path(old_store.root, manifest.current_generation))
        elif change == "manifest":
            (old_store.root / "manifest.json").write_bytes(manifest_bytes(
                replace(manifest, revision=manifest.revision + 1)))
        elif change == "attempt":
            service.attempt = object()
        elif change == "installed":
            service._installed = None
        elif change == "store":
            service.store = other
        else:
            app.automatic_learning_ui = AutomaticLearningController()
    if boundary == "render":
        original = http.render_entry
        def render(*args, **kwargs):
            result = original(*args, **kwargs)
            mutate()
            return result
        monkeypatch.setattr(http, "render_entry", render)
    else:
        original = Handler._send_bytes
        def send(handler, status, content, **kwargs):
            if handler.path == "/learning" and status == 200:
                mutate()
            return original(handler, status, content, **kwargs)
        monkeypatch.setattr(Handler, "_send_bytes", send)
    status, _headers, raw = passive_browser.request("GET", "/learning")
    assert fired == [True] and status == 409 and b"</html>" in raw
    assert not old_store._coordinator.pins


def test_landing_reader_pins_survive_actual_body_write(empty_landing, passive_browser, monkeypatch):
    from skatmind.app_web.server import SkatMindAppWebRequestHandlerV1 as Handler

    app, _archive, _path, _document = empty_landing
    original = Handler._headers
    seen = []
    def headers(handler, status, *args, **kwargs):
        if handler.path == "/learning" and status == 200:
            writer = handler.wfile
            class PinnedWriter:
                def write(self, raw):
                    assert app.automatic_match_learning.store._coordinator.pins
                    seen.append(True)
                    return writer.write(raw)

                def __getattr__(self, name):
                    return getattr(writer, name)
            handler.wfile = PinnedWriter()
        return original(handler, status, *args, **kwargs)
    monkeypatch.setattr(Handler, "_headers", headers)
    assert passive_browser.request("GET", "/learning")[0] == 200
    assert seen and not app.automatic_match_learning.store._coordinator.pins


def test_store_owner_changed_inside_final_validation_is_rejected(
    empty_landing, passive_browser, monkeypatch,
):
    from skatmind.automatic_learning_store import AutomaticLearningStoreV1

    app, old, _path, _document = empty_landing
    service = app.automatic_match_learning
    other = AutomaticLearningStoreV1(old.root)
    original = old._snapshot_for_delivery
    captures = []
    def snapshot(*args, **kwargs):
        result = original(*args, **kwargs)
        captures.append(True)
        if len(captures) == 2:
            service.store = other
        return result
    monkeypatch.setattr(old, "_snapshot_for_delivery", snapshot)
    status, _headers, raw = passive_browser.request("GET", "/learning")
    assert len(captures) == 2 and status == 409 and b"</html>" in raw
    assert not old._coordinator.pins


@pytest.mark.parametrize("stage", ("before_pin", "before_headers"))
def test_original_download_rejects_same_metadata_dependency_change(
    landing, passive_browser, monkeypatch, stage,
):
    from skatmind.automatic_learning_io import object_path

    app, _, _, _ = landing
    view = automatic_controller(app).capture()
    store = app.automatic_match_learning.store
    manifest = view.binding.resumed.manifest
    entry, = manifest.evidence
    route = view.base + "/evidence/0/result.json"
    expected = view.binding.installed.bundle.evidence[0].download("result")[1]
    pin, final = store.pin_objects, app.automatic_match_learning.validate_final_delivery
    reached = []
    def before_pin(*args, **kwargs):
        reached.append("pin")
        if stage == "before_pin":
            rewrite_same_metadata(object_path(store.root, entry.envelope))
        return pin(*args, **kwargs)
    def before_headers(binding):
        reached.append("headers")
        assert set(store._coordinator.pins) == {row.reference for row in manifest.objects}
        rewrite_same_metadata(object_path(store.root, entry.envelope))
        return final(binding)
    observe_passive(monkeypatch)
    monkeypatch.setattr(store, "pin_objects", before_pin)
    monkeypatch.setattr(app.automatic_match_learning, "validate_final_delivery", before_headers)
    status, headers, raw = passive_browser.request("GET", route)
    assert reached == (["pin"] if stage == "before_pin" else ["pin", "headers"])
    assert status == 409 and "content-disposition" not in headers
    assert expected not in raw and b"</html>" in raw
    assert not store._coordinator.pins and store._coordinator.lease is None


@pytest.mark.parametrize("route", ("/evidence/0/result.json", "/all"))
@pytest.mark.parametrize("change", ("fingerprint", "terminator"))
def test_final_receipt_rejects_report_swap_around_strict_admission(
    landing, localized_server, passive_browser, monkeypatch, route, change,
):
    import os

    from skatmind import automatic_learning_io as io
    from skatmind.automatic_learning_codec import decode_json
    from skatmind.automatic_learning_store import StoreConflictError

    app, _, _, _ = landing
    view = automatic_controller(app).capture()
    service = app.automatic_match_learning
    store = service.store
    manifest = view.binding.resumed.manifest
    entry, = manifest.evidence
    expected = view.binding.installed.bundle.evidence[0].download("result")[1]
    path = io.object_path(store.root, entry.envelope)
    good, info = path.read_bytes(), path.stat()
    if change == "fingerprint":
        offset = good.index(b'"fingerprint":"') + len(b'"fingerprint":"')
        digit = b"1" if good[offset] == ord("0") else b"0"
        bad = good[:offset] + digit + good[offset + 1:]
    else:
        bad = good[:-1] + b" "
    assert bad != good and len(bad) == len(good) and decode_json(bad)["payload"]
    def write(raw):
        path.write_bytes(raw)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        assert io.stamp(path.stat()) == io.stamp(info)

    handler = localized_server.RequestHandlerClass
    read, send = io.read_bounded, handler._headers
    final, snapshot = service.validate_final_delivery, store.snapshot
    reads, statuses = [], []
    def reading(file, limit):
        raw = read(file, limit)
        if file == path:
            assert raw in (good, bad)
            reads.append("original" if raw == good else "altered")
        return raw
    def sending(self, status, *args, **kwargs):
        statuses.append(status)
        return send(self, status, *args, **kwargs)
    def strict(**kwargs):
        # Only the strict intermediate snapshot sees the genuine Report.
        write(good)
        try:
            resumed = snapshot(**kwargs)
            assert resumed == view.binding.resumed and entry.identity in kwargs["_admitted"]
            return resumed
        finally:
            write(bad)
    def before_headers(binding):
        assert reads == ["original", "original"] and not statuses
        assert set(store._coordinator.pins) == {row.reference for row in manifest.objects}
        assert store._coordinator.lease is not None
        write(bad)
        try:
            return final(binding)
        finally:
            assert path.read_bytes() == bad

    observe_passive(monkeypatch)
    with monkeypatch.context() as hooks:
        hooks.setattr(io, "read_bounded", reading)
        hooks.setattr(handler, "_headers", sending)
        hooks.setattr(store, "snapshot", strict)
        hooks.setattr(service, "validate_final_delivery", before_headers)
        status, headers, raw = passive_browser.request("GET", view.base + route)
    assert reads == ["original", "original", "altered", "original", "altered"]
    assert path.read_bytes() == bad and io.stamp(path.stat()) == io.stamp(info)
    assert not store._coordinator.pins and store._coordinator.lease is None
    receipt = service._delivery_snapshot_receipt
    retained = None if receipt is None else dict(receipt.archive.objects)[entry.envelope]
    print({"report_reads": reads, "statuses": statuses, "original_result": raw == expected,
           "review": b'id="learning-result"' in raw, "attachment": "content-disposition" in headers,
           "altered_receipt": retained == bad})
    assert statuses == [409] and status == 409 and "content-disposition" not in headers
    assert expected not in raw and b'id="learning-result"' not in raw and b"</html>" in raw
    if receipt is not None:
        assert retained == good
        with pytest.raises(StoreConflictError):
            store.read_delivery_evidence(entry.identity, receipt.archive)
    write(good)
    status, headers, raw = passive_browser.request("GET", view.base + route)
    assert status == 200 and not store._coordinator.pins and store._coordinator.lease is None
    if route == "/all":
        assert b'id="learning-result"' in raw
    else:
        assert "content-disposition" in headers and raw == expected


def test_result_token_cannot_transfer_to_a_new_store_owner(empty_landing, passive_browser):
    from skatmind.automatic_learning_store import AutomaticLearningStoreV1

    app, store, _, _ = empty_landing
    controller = automatic_controller(app)
    original = controller.capture()
    controller.service.store = AutomaticLearningStoreV1(store.root)
    status, headers, raw = passive_browser.request(
        "GET", original.base + "/downloads/player-catalog.json")
    assert status == 409 and "content-disposition" not in headers and b"</html>" in raw
    replacement = controller.capture()
    assert replacement.token != original.token
    assert 'id="learning-result"' in passive_browser.page(replacement.base + "/all")
    assert not store._coordinator.pins


def test_entry_cannot_bind_a_replacement_after_descriptor_read(
    empty_landing, passive_browser, monkeypatch,
):
    from skatmind.automatic_learning_store import AutomaticLearningStoreV1

    app, store, _, _ = empty_landing
    other = AutomaticLearningStoreV1(store.root)
    original = store.read_object
    def replace_owner(ref):
        obj = original(ref)
        app.automatic_match_learning.store = other
        return obj
    monkeypatch.setattr(store, "read_object", replace_owner)
    status, _, raw = passive_browser.request("GET", "/learning/automatic")
    assert app.automatic_match_learning.store is other
    assert status == 409 and b"</html>" in raw and not store._coordinator.pins


def test_guarded_pin_rejects_a_byte_swap_around_strict_admission(
    empty_landing, passive_browser, monkeypatch,
):
    import os

    from skatmind.automatic_learning_io import object_path

    app, store, _, _ = empty_landing
    service = app.automatic_match_learning
    ref = store.snapshot().manifest.sources[0].object_ref
    path = object_path(store.root, ref)
    good, info = path.read_bytes(), path.stat()
    bad = good.replace(b'"version":1', b'"version":2', 1)
    assert bad != good and len(bad) == len(good)
    def write(raw):
        path.write_bytes(raw)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    # Both bracketing reads see the same invalid envelope. Only the strict
    # snapshot inside them sees the real canonical object.
    snapshot = store.snapshot
    admissions = []
    def swapped(**kwargs):
        write(good)
        try:
            admissions.append(True)
            return snapshot(**kwargs)
        finally:
            write(bad)
    write(bad)
    service._delivery_snapshot_receipt = None
    monkeypatch.setattr(store, "snapshot", swapped)
    status, _, raw = passive_browser.request("GET", "/learning/automatic")
    assert admissions == [True] and not store._coordinator.pins
    assert status == 409 and b"</html>" in raw


@pytest.mark.parametrize("change", ("store", "inventory", "directory", "manifest", "projection"))
def test_result_rejection_releases_reader(
    empty_landing, localized_server, passive_browser, monkeypatch, change,
):
    from automatic_learning_helpers import source_fixture

    import skatmind.app_web.automatic_learning_http as http
    from skatmind.automatic_learning_objects import manifest_bytes
    from skatmind.automatic_learning_store import AutomaticLearningStoreV1

    app, store, _, _ = empty_landing
    view = automatic_controller(app).capture()
    manifest = view.binding.resumed.manifest
    render = http.render_review
    handler = localized_server.RequestHandlerClass
    send = handler._headers
    statuses = []
    def sending(self, status, *args, **kwargs):
        statuses.append(status)
        return send(self, status, *args, **kwargs)
    monkeypatch.setattr(handler, "_headers", sending)
    reached = []
    def changed(*args):
        result = render(*args)
        reached.append(set(store._coordinator.pins))
        if change == "store":
            app.automatic_match_learning.store = AutomaticLearningStoreV1(store.root)
        elif change == "inventory":
            assert store.publish_object(source_fixture()[1]) == "saved"
        elif change == "directory":
            (store.root / "reports").rename(store.root / "old-reports")
            (store.root / "reports").mkdir()
        elif change == "manifest":
            (store.root / "manifest.json").write_bytes(manifest_bytes(
                replace(manifest, revision=manifest.revision + 1)))
        else:
            raise ValueError("Interrupted projection")
        return result
    monkeypatch.setattr(http, "render_review", changed)
    status, headers, raw = passive_browser.request("GET", view.base + "/all")
    assert reached == [{entry.reference for entry in manifest.objects}]
    assert statuses == [409] and status == 409 and "content-disposition" not in headers
    assert b'id="learning-result"' not in raw and b"</html>" in raw
    assert not store._coordinator.pins and store._coordinator.lease is None


def test_retained_generation_pinned_until_interrupted_body_write(
    empty_landing, localized_server, passive_browser, monkeypatch,
):
    from http.client import IncompleteRead

    from skatmind.automatic_learning_io import object_path

    app, store, _, _ = empty_landing
    controller = automatic_controller(app)
    old = controller.capture()
    prior = old.binding.resumed.manifest
    save(app, "two")
    other = automatic_controller(AppWebContextV1.create(app.managed_home)).service
    assert other.update().status == "prepared"
    view = controller.capture()
    current = view.binding.resumed.manifest
    assert view.binding.result.status == "outdated"
    assert current.previous_generation == prior.current_generation
    assert passive_browser.request("GET", old.base + "/all")[0] == 409
    assert 'id="learning-result"' in passive_browser.page(view.base + "/all")
    route = view.base + "/downloads/player-catalog.json"
    expected = old.binding.installed.bundle.download("player_catalog").content
    assert passive_browser.request("GET", route)[2] == expected

    # Interleave a different owner's real cleanup precisely at body write.
    handler = localized_server.RequestHandlerClass
    headers = handler._headers
    reached = []
    def interrupt(self, status, *args, **kwargs):
        headers(self, status, *args, **kwargs)
        if status == 200 and self.path == route:
            writer = self.wfile
            class Interrupted:
                def write(self, data):
                    assert data == expected
                    assert set(store._coordinator.pins) == {row.reference for row in prior.objects}
                    preview = other.store.preview_cleanup(expected_manifest=current.fingerprint,
                        release_source_version_ids=(prior.sources[0].source_version.identity,))
                    assert other.store.commit_cleanup(preview).status == "saved"
                    assert all(object_path(store.root, row.reference).exists()
                               for row in prior.objects)
                    reached.append(preview.manifest)
                    raise BrokenPipeError

                def __getattr__(self, name):
                    return getattr(writer, name)
            self.wfile = Interrupted()
    monkeypatch.setattr(handler, "_headers", interrupt)
    with pytest.raises(IncompleteRead):
        passive_browser.request("GET", route)
    assert len(reached) == 1 and not store._coordinator.pins and store._coordinator.lease is None
    cleanup = other.store.preview_cleanup(expected_manifest=reached[0].fingerprint)
    assert other.store.commit_cleanup(cleanup).status == "saved"
    assert all(not object_path(store.root, row.reference).exists() for row in prior.objects)
    assert passive_browser.request("GET", route)[0] == 409
