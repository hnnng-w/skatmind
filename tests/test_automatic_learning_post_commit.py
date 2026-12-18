"""A committed automatic generation survives loss of live recording freshness."""

from html import unescape

import pytest
from test_automatic_match_learning import save, setup_service
from test_automatic_session_web import install_session
from test_frontend_language_switching import localized_server
from test_session_recorded_review_web import Browser, Forms

from skatmind import automatic_learning_io as io
from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.context import AppWebContextV1
from skatmind.app_web.managed_item_contracts import MANAGED_ITEM_MAX_IMPORT_BYTES
from skatmind.app_web.stateful_localization import text
from skatmind.automatic_mixed_preparation import admit_generation

__all__ = ["localized_server"]


def _after_publication(patch, service, intervene):
    """Arm only after real replacement and sync, never during store initialization."""
    sync = io.sync_directory
    committed = []

    def synced(directory):
        sync(directory)
        store = service.store
        if store is not None and directory == store.root and not committed:
            manifest = store._manifest()
            if manifest.current_generation is not None:
                committed.append(manifest)
                intervene()

    patch.setattr(io, "sync_directory", synced)
    return committed


def _live_fault(patch, app, path, fault):
    read = io.read_bounded
    denied = []

    def controlled(target, limit):
        if target == path and (fault == "persistent" or fault == "once" and not denied):
            denied.append(target)
            raise OSError("Controlled live recording read failure")
        return read(target, limit)

    def intervene():
        if fault == "oversized":
            with path.with_name("extra.json").open("xb") as stream:
                stream.truncate(MANAGED_ITEM_MAX_IMPORT_BYTES + 1)
        elif fault == "additional":
            save(app, "extra")
        else:
            patch.setattr(io, "read_bounded", controlled)

    return intervene, denied


def _released(store):
    assert not store._coordinator.pins and not store._coordinator.candidates
    assert store._coordinator.lease is None


@pytest.mark.parametrize("family", ("match", "session"))
@pytest.mark.parametrize("fault", ("persistent", "once", "oversized", "additional", "unchanged"))
def test_installation_requires_fresh_live_inputs_after_commit(tmp_path, monkeypatch, family, fault):
    app, service = setup_service(tmp_path)
    path = save(app)[0] if family == "match" else install_session(app).path
    original = path.read_bytes()
    with monkeypatch.context() as patch:
        intervene, denied = _live_fault(patch, app, path, fault)
        committed = _after_publication(patch, service, intervene)
        result = service.update()
    manifest, = committed
    store = service.store
    _released(store)
    assert store.snapshot().manifest == manifest and path.read_bytes() == original
    generation = admit_generation(store.read_object(manifest.current_generation), manifest)
    assert len(generation.recipe.source_version_ids) == 1
    if fault == "unchanged":
        assert result.status == "prepared" and result.committed
        assert result.generation == service._installed.generation == generation
        return
    assert result.status == "reconstruction_needed" and result.committed
    assert service._installed is None and result.generation == generation
    if fault in ("persistent", "once"):
        assert denied == [path]
    elif fault == "oversized":
        path.with_name("extra.json").unlink()
    else:
        assert service.inspect().status == "outdated"
        (app.managed_home.category("matches").path / "extra.json").unlink()
    assert service.inspect().status == "reconstruction_needed" and service._installed is None
    rebuilt = service.update()
    assert rebuilt.status == "rebuilt" and rebuilt.generation == generation
    assert service._installed.reference == manifest.current_generation
    assert store.snapshot().manifest == manifest
    _released(store)


@pytest.mark.parametrize("fault", ("persistent", "once", "oversized"))
def test_update_post_reports_reconstruction_and_requires_explicit_retry(
        localized_server, monkeypatch, fault):
    app = localized_server.app_context
    path = install_session(app).path
    browser = Browser(localized_server)
    route = "/learning/automatic/update"
    form = Forms(browser.page("/learning")).find(route)
    service = app.automatic_match_learning
    with monkeypatch.context() as patch:
        intervene, _ = _live_fault(patch, app, path, fault)
        committed = _after_publication(patch, service, intervene)
        status, headers, body = browser.submit(form)
    manifest, = committed
    assert status == 409 and "location" not in headers
    assert text("en", "automatic.state.reconstruction_needed") in unescape(body.decode())
    assert service._installed is None and service.store._manifest() == manifest
    _released(service.store)
    if fault == "oversized":
        path.with_name("extra.json").unlink()
    form = Forms(browser.page("/learning")).find(route)
    assert service._installed is None
    status, headers, _ = browser.submit(form)
    assert status == 303 and headers["location"].endswith("/all#learning-result")
    assert service._installed.reference == manifest.current_generation
    assert service.store._manifest() == manifest
    _released(service.store)


def test_superseding_publication_takes_precedence_over_live_read_failure(tmp_path, monkeypatch):
    app, service = setup_service(tmp_path)
    path, _ = save(app)
    store = service._store(initialize=True)
    publish = store.update_manifest
    winner = AutomaticMatchLearningServiceV1.open(AppWebContextV1.create(app.managed_home))

    def advance(*args, **kwargs):
        result = publish(*args, **kwargs)
        assert result.status == "saved"
        save(app, "second")
        assert winner.update().status == "prepared"
        intervene, _ = _live_fault(monkeypatch, app, path, "persistent")
        intervene()
        return result

    monkeypatch.setattr(store, "update_manifest", advance)
    result = service.update()
    assert result.status == "committed_superseded" and result.committed
    assert service._installed is None
    manifest = store.snapshot().manifest
    assert winner._installed.reference == manifest.current_generation
    assert admit_generation(store.read_object(manifest.previous_generation), manifest) == (
        result.generation)
    _released(store)


@pytest.mark.parametrize("fault", ("unconfirmed", "invalid_storage"))
def test_archive_failures_remain_distinct_from_stale_live_inputs(tmp_path, monkeypatch, fault):
    app, service = setup_service(tmp_path)
    save(app)
    read = io.read_bounded

    def unreadable(root):
        raise OSError("Controlled archive inventory failure")

    def invalid(target, limit):
        return b"{}" if target == service.store.root / "manifest.json" else read(target, limit)

    with monkeypatch.context() as patch:
        def intervene():
            if fault == "unconfirmed":
                patch.setattr(io, "scan_files", unreadable)
            else:
                patch.setattr(io, "read_bounded", invalid)

        committed = _after_publication(patch, service, intervene)
        result = service.update()
    assert not result.committed and result.generation is None and service._installed is None
    assert (result.status, result.failure) == (
        ("unconfirmed", None) if fault == "unconfirmed" else ("failed", "invalid_storage"))
    assert committed == [service.store.snapshot().manifest]
    _released(service.store)
