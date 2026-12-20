"""Cooperating accounting replacement can precede its Session notification."""

import logging
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from threading import Event, Thread

import pytest
from test_accounting_web import game_form, native_submit, start
from test_automatic_cent_learning import members
from test_automatic_learning_post_commit import _released
from test_automatic_match_learning_evidence import forbid_execution
from test_automatic_session_web import install_session
from test_frontend_language_switching import localized_server
from test_recorded_cent_review import SETTINGS, change_tariff, prepare_declarer
from test_session_recorded_review import selection
from test_session_recorded_review_web import Forms

from skatmind import automatic_learning_store as storage
from skatmind.accounting_store import (
    ACCOUNTING_FILENAME,
    accounting_publication_lock,
    append_accounting,
    load_accounting,
    save_accounting,
)
from skatmind.app_web import automatic_cent_inventory as cent
from skatmind.app_web.automatic_learning_controller import automatic_controller
from skatmind.app_web.context import AppWebContextV1
from skatmind.app_web.session_recorded_review import execute_recorded_session_decision_v1
from skatmind.mode_accounting import CENT_ACCOUNTING_RULE, CENT_PAIRWISE_RULE

__all__ = ["localized_server"]
log = logging.getLogger(__name__)


@pytest.fixture(params=("bounded", "strict"))
def archive(request, monkeypatch):
    if request.param == "strict":
        monkeypatch.setattr(storage, "_DELIVERY_RECEIPT_MAX_OBJECTS", 0)
    return request.param


def _record(server, *, pairwise=False):
    app = server.app_context
    root = app.managed_home.root
    browser, active = prepare_declarer(server)
    if pairwise:
        journal = load_accounting(root)
        row, = journal.round_heads
        prior = append_accounting(journal, replace(row, rule=CENT_PAIRWISE_RULE))
        assert save_accounting(root, prior, expected_fingerprint=journal.fingerprint,
                               source_guard=lambda: True) == "saved"
    execute_recorded_session_decision_v1(app, active, selection=selection(active),
        rollout_settings=replace(SETTINGS, requested_worlds=1))
    assert active.evidence_notice[1] == "saved"
    return browser, automatic_controller(app), active.evidence_notice[2]


def _watch(view, archive):
    service = view.binding.owner
    assert (service._delivery_snapshot_receipt is None) == (archive == "strict")
    watch, = view.binding.inventory.cent.watches
    log.info("%s: %s, generation %s", archive, view.binding.result.status, watch[2])
    return watch


def _check_released(service, watch):
    _released(service.store)
    owner = watch[1].owner
    available = []

    def check():
        # A reentrant lock leaked by this test's main thread must also be detected.
        for lock in (accounting_publication_lock(), owner.lock, owner.accounting_publication,
                     service.app.lock, *[c.lock for c in service.coordinator.values],
                     service.store._coordinator.lock):
            if not lock.acquire(timeout=5):
                return
            lock.release()
        available.append(True)

    probe = Thread(target=check, daemon=True)
    probe.start()
    probe.join(10)
    assert not probe.is_alive() and available


@contextmanager
def _during_publication(patch, root, watch, write, *, unrelated=False, completed=False):
    """Run the real writer after the reader has obtained the old authority."""
    source, epoch, generation, _ = watch
    owner = epoch.owner
    notify = owner.accepted_write
    replaced, release, done = Event(), Event(), Event()
    contested = Event()
    errors = []
    before = load_accounting(root)
    old = before.for_source(source)
    assert old.context.applicable_terms(1).financial.cent_tariff == "1/2"

    def paused(name):
        assert (name != source.product_id) == unrelated
        log.info("accepted_write entered for %s; notification pending", name)
        replaced.set()
        assert release.wait(30)
        notify(name)
        log.info("notified; watched generation %s", epoch.generation)

    def writer():
        try:
            write()
        except BaseException as error:
            errors.append(error)
        finally:
            done.set()

    publication = cent.CentInventory.publication

    @contextmanager
    def observe(inventory):
        lock = publication(inventory)
        if not release.is_set():
            assert lock is owner.accounting_publication
            assert not lock.acquire(blocking=False)
            log.info("reader reached contested comparison; releasing writer")
            contested.set()
            release.set()
        with lock:
            log.info("reader acquired publication lock at generation %s", epoch.generation)
            yield

    def intervene():
        worker.start()
        assert replaced.wait(30)
        assert not owner.lock.acquire(blocking=False)
        current = load_accounting(root)
        row = current.for_source(source)
        tariff = row.context.applicable_terms(1).financial.cent_tariff
        log.info("independent read: rule %s -> %s, tariff %s, watched generation %s",
                 old.rule, row.rule, tariff, epoch.generation)
        assert current != before and epoch.generation == generation
        if unrelated:
            assert row == old
        elif old.rule == CENT_PAIRWISE_RULE:
            assert row.rule == CENT_ACCOUNTING_RULE and tariff == "1/2"
        else:
            assert tariff == "5"
        if completed:
            release.set()
            assert done.wait(30)
            log.info("writer completed before comparison")
        else:
            # Release at lock entry, never wait for the guarded operation to finish.
            patch.setattr(cent.CentInventory, "publication", observe)

    patch.setattr(owner, "accepted_write", paused)
    worker = Thread(target=writer, daemon=True)
    try:
        yield intervene
    finally:
        release.set()
        if worker.ident is not None:
            worker.join(65)
        assert not worker.is_alive()
        if errors:
            raise errors[0]
    assert replaced.is_set() and (epoch.generation == generation) == unrelated
    assert completed or contested.is_set()


@pytest.mark.parametrize("change,action", [
    (change, action) for change in ("rule", "tariff", "unrelated")
    for action in ("html", "json", "update")
] + [("completed", "json"), ("restore", "update"), ("previous", "json"),
     ("feedback", "update")])
def test_final_http_authority(localized_server, monkeypatch, archive, change, action):
    browser, controller, identity = _record(localized_server, pairwise=change == "rule")
    calls = forbid_execution(monkeypatch)
    service = controller.service
    root = service.home.root
    if change == "unrelated":
        start(browser, forehand_name="Dora", middlehand_name="Erin", rearhand_name="Finn")
    assert members(service) == (identity,)
    if change == "previous":
        other = AppWebContextV1.create(service.home)
        install_session(other, missing=True)
        assert members(automatic_controller(other).service) == (identity,)
    view = controller.capture()
    watch = _watch(view, archive)
    if change == "previous":
        assert view.binding.result.status == "outdated"
        assert view.binding.resumed.manifest.previous_generation == service._installed.reference
    original = service.store.read_evidence(identity).download("result")[1]
    url = view.base + ("/all" if action == "html" else "/session/evidence/0/result.json")
    if action == "update":
        update = Forms(browser.page("/learning/automatic")).find("/learning/automatic/update")
    if change in ("rule", "unrelated"):
        form = game_form(browser.page(), 1)

    def write():
        if change in ("rule", "unrelated"):
            fields = {"declarer": "1"} if "declarer" in form["values"] else {}
            response = native_submit(browser, form, game_status="won", game_value="48", **fields)
            log.info("native confirmation HTTP %s", response[0])
            assert response[0] == 303
        else:
            change_tariff(root, "5")
            if change == "restore":
                change_tariff(root, "1/2")

    validate = service.validate_final_delivery
    with monkeypatch.context() as patch, _during_publication(
            patch, root, watch, write, unrelated=change == "unrelated",
            completed=change in ("completed", "restore")) as intervene:
        def after_validation(binding):
            validate(binding)
            log.info("original final validation complete")
            if change != "feedback":
                intervene()

        patch.setattr(service, "validate_final_delivery", after_validation)
        if change == "feedback":
            authorize = type(controller).authorize_update_feedback

            def before_feedback(*args):
                intervene()
                return authorize(*args)

            patch.setattr(type(controller), "authorize_update_feedback", before_feedback)
        status, headers, body = (browser.submit(update) if action == "update"
                                 else browser.request("GET", url))
        pending = controller.operation_feedback.pending
        location = headers.get("location")
        rendered = b'id="learning-result"' in body
        log.info("HTTP %s location=%s feedback=%s HTML result=%s original=%s body=%s",
                 status, location, pending is not None, rendered, sha256(original).hexdigest(),
                 sha256(body).hexdigest())
    if location:
        destination = browser.request("GET", location.partition("#")[0])[0]
        log.info("independent destination GET %s", destination)
    fresh = service.inspect().status
    log.info("fresh inspection: %s", fresh)
    _check_released(service, watch)
    assert not calls
    if change == "unrelated":
        assert fresh == "current"
        if action == "update":
            assert status == 303 and pending is not None and destination == 200
        else:
            assert status == 200 and (rendered if action == "html" else body == original)
        return
    assert fresh == ("current" if change == "restore" else "excluded")
    assert status == 409 and location is None and pending is None
    assert b"</html>" in body and not rendered and body != original
    assert view.base.encode() not in body


@pytest.mark.parametrize("stage", ("install", "reuse", "consume", "previous", "precommit"))
def test_final_service_authority(localized_server, monkeypatch, archive, stage):
    _, controller, identity = _record(localized_server)
    calls = forbid_execution(monkeypatch)
    service = controller.service
    root = service.home.root
    if stage != "install":
        assert members(service) == (identity,)
    if stage == "previous":
        other = AppWebContextV1.create(service.home)
        install_session(other, missing=True)
        assert members(automatic_controller(other).service) == (identity,)
    if stage == "precommit":
        install_session(service.app, missing=True)
    view = controller.capture()
    watch = _watch(view, archive)
    before = view.binding.resumed.manifest
    if stage == "previous":
        assert before.previous_generation == service._installed.reference
    read = cent.read_accounting_bytes
    old_bytes = (root / ACCOUNTING_FILENAME).read_bytes()
    with monkeypatch.context() as patch, _during_publication(
            patch, root, watch, lambda: change_tariff(root, "5")) as intervene:
        def final_read(path):
            raw = read(path)
            assert raw == old_bytes
            log.info("%s: final journal read obtained previous bytes", stage)
            patch.setattr(cent, "read_accounting_bytes", read)
            intervene()
            return raw

        def arm():
            patch.setattr(cent, "read_accounting_bytes", final_read)

        if stage in ("consume", "previous"):
            inspect = service._inspect

            def recheck(*args, **kwargs):
                result = inspect(*args, **kwargs)
                arm()
                return result

            def project(bundle):
                patch.setattr(service, "_inspect", recheck)
                return bundle.session_evidence[0].entry.identity

            try:
                returned = service.consume(project, allow_outdated=stage == "previous")
            except storage.StoreConflictError:
                returned = "conflict"
            log.info("consume returned %s; original %s", returned, identity)
        else:
            target, name = {"install": (service, "_install"), "reuse": (service, "consume"),
                            "precommit": (service.store, "update_manifest")}[stage]
            original = getattr(target, name)

            def boundary(*args, **kwargs):
                if stage == "reuse":
                    consumed = original(*args, **kwargs)
                    arm()
                    return consumed
                arm()
                return original(*args, **kwargs)

            patch.setattr(target, name, boundary)
            result = service.update(expected=view.binding)
            log.info("update %s committed=%s installed=%s", result.status, result.committed,
                     service._installed is not None)
    _check_released(service, watch)
    after = service.store.snapshot().manifest
    log.info("manifest %s -> %s", before.fingerprint, after.fingerprint)
    if stage == "install":
        assert result.status == "reconstruction_needed" and result.committed
        assert after.current_generation and service._installed is None
        assert service.inspect().status == "excluded"
        change_tariff(root, "1/2")
        assert service.inspect().status == "reconstruction_needed" and service._installed is None
        rebuilt = service.update()
        assert rebuilt.status == "rebuilt" and rebuilt.generation == result.generation
        assert service.store.snapshot().manifest == after
        log.info("explicit reconstruction: %s, same manifest", rebuilt.status)
    else:
        assert after == before
        if stage in ("consume", "previous"):
            assert returned == "conflict"
        else:
            assert result.status == "conflict" and not result.committed
    _released(service.store)
    assert not calls


def test_unchanged_review_and_independent_destination(localized_server, monkeypatch, archive):
    browser, controller, identity = _record(localized_server)
    calls = forbid_execution(monkeypatch)
    service = controller.service
    assert members(service) == (identity,)
    assert service.update().status == "reused"
    view = controller.capture()
    watch = _watch(view, archive)
    assert service.consume(lambda b: b.session_evidence[0].entry.identity) == identity
    assert 'id="learning-result"' in browser.page(view.base + "/all")
    url = view.base + "/session/evidence/0/result.json"
    original = service.store.read_evidence(identity).download("result")[1]
    status, _, body = browser.request("GET", url)
    assert status == 200 and body == original
    form = Forms(browser.page("/learning/automatic")).find("/learning/automatic/update")
    status, headers, _ = browser.submit(form)
    assert status == 303 and controller.operation_feedback.pending is not None
    change_tariff(service.home.root, "5")
    destination = browser.request("GET", headers["location"].partition("#")[0])
    log.info("unchanged review reused, HTML/JSON delivered; HTTP %s, later GET %s",
             status, destination[0])
    assert destination[0] == 409 and b'id="learning-result"' not in destination[2]
    _check_released(service, watch)
    assert not calls


def test_archive_reader_does_not_wait_for_producer_holding_home_lock(tmp_path):
    from skatmind.accounting_store import watch_cent_source

    epoch = watch_cent_source(tmp_path, "session")
    inventory = cent.CentInventory(watches=(("session", epoch, epoch.generation, None),))
    finished = Event()

    def reader():
        with inventory.publication():
            assert inventory.unchanged
        finished.set()

    worker = Thread(target=reader, daemon=True)
    try:
        with epoch.lock:
            worker.start()
            assert finished.wait(5)
    finally:
        worker.join(5)
        assert not worker.is_alive()
    log.info("producer held general home lock throughout reader authorization")
