"""Exercise the real archive writer, checkpoint lease and competing HTTP operations."""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from threading import Event
from unittest.mock import patch

import pytest
from test_frontend_language_switching import localized_server as _localized_server
from test_match_recording_recovery_web import operation_form
from test_match_rollout_review import TRACE
from test_match_rollout_web import open_alex
from test_recorded_analysis_races import interleaved_run
from test_session_recorded_review_web import Browser, Forms, record_live_game
from test_unified_local_app_managed_items import _save_match, _save_session

from skatmind.app_web import (
    session_batch,
    session_batch_routes,
    whole_match_job,
    whole_match_routes,
)
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE, archive_store
from skatmind.automatic_learning_io import release_local_lease
from skatmind.automatic_learning_store import resume_automatic_learning_store_v1


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def finish(owner):
    if worker := owner.worker:
        worker.thread.join(120)
    assert owner.worker is None


def batch(server, family):
    app = server.app_context
    if family == "sessions":
        client = Browser(server)
        _, plays = record_live_game(client)
        active = app.managed_stateful.active_session
        routes, job, owner = session_batch_routes, session_batch, app.session_batch

        def edit():
            assert client.submit(edit_form, cards=plays[6]["card"])[0] == 303
    else:
        client, _, _ = open_alex(server, count=6)
        active = app.managed_stateful.active_match
        routes, job, owner = whole_match_routes, whole_match_job, app.whole_match

        def edit():
            form = operation_form(client.page("/matches/position/2"), "append_plays")
            assert client.submit(form, cards=TRACE[6][1])[0] == 303

    start = Forms(client.page(routes.PAGE)).find(routes.PAGE + "/start")
    assert client.submit(start, analysis_effort="quick", objective="played_game_goal")[0] == 303
    finish(owner)
    details = re.findall(r'href="([^"]+/from-(?:game|review)/[^"]+)"',
                         client.page(routes.OVERVIEW))
    first, second = dict.fromkeys(details)
    # Keep an unrelated exclusion in the manifest throughout the race.
    assert client.submit(Forms(client.page(second)).find(SELECTION_ROUTE))[0] == 303
    resume = Forms(client.page(routes.PAGE)).find(routes.PAGE + "/resume")
    if family == "sessions":
        edit_form = Forms(client.page()).find("/sessions/play")
    return client, active, owner, job.progress_file(app, active), first, resume, edit


def foreign(active, family):
    path = active.path.with_name("another.json")
    (_save_session if family == "sessions" else _save_match)(path)
    return path


def switch(client, active, family):
    other = foreign(active, family)
    original = other.read_bytes()
    form = next(f for f in Forms(client.page("/" + family)).forms
                if f["action"] == f"/{family}/open" and f["values"]["handle"] != active.handle)
    assert client.submit(form)[0] == 303
    return other, original


@contextmanager
def busy_lease(progress):
    lease = progress.lease()
    try:
        yield
    finally:
        release_local_lease(lease)


def disk_state(root):
    store = resume_automatic_learning_store_v1(root)
    values = {}
    snapshot = store.snapshot(_admitted=values)
    manifest = snapshot.manifest
    assert set(snapshot.available_evidence_ids) == {e.identity for e in manifest.evidence}
    originals = {e.identity: tuple(values[e.identity].download(kind)
                                  for kind in ("request", "result"))
                 for e in manifest.evidence}
    return manifest, (root / "manifest.json").read_bytes(), originals


@pytest.mark.parametrize("family", ["matches", "sessions"])
def test_current_row_while_local_worker_holds_progress_lease(localized_server, family, monkeypatch):
    from learning_archive_fixture_helpers import measure_work

    with interleaved_run(localized_server, family, returned=True) as run:
        client, page, _, _, _, _ = run
        detail = re.search(r'href="([^"]+/from-(?:game|review)/[^"]+)"',
                           client.page(page + "/overview"))[1]
        selection = Forms(client.page(detail)).find(SELECTION_ROUTE)
        store = archive_store(localized_server.app_context)
        original, = store.snapshot().available_evidence_ids
        with monkeypatch.context() as patch:
            work = measure_work(patch, store)
            status, headers, _ = client.submit(selection)
            assert status == 303 and headers["location"] == detail
            assert work["admissions"] == work["retained_results_loaded"] == 1
            assert work["manifest_publications"] == 1 and not work["object_publications"]
            work.clear()
            form = Forms(client.page(headers["location"])).find(SELECTION_ROUTE)
            assert form["values"]["choice"] == "include" and form["values"]["origin"] == detail
            assert work["admissions"] == work["retained_results_loaded"] == 1
            assert work["object_reads"] == 6  # Capture, pinned pair, fresh header check.
            assert not work["manifest_publications"] and not work["object_publications"]
        assert disk_state(store.root)[0].excluded_analysis_ids == (original,)


def selection_race(server, family, choice, change):
    client, active, owner, progress, detail, resume, edit = batch(server, family)
    app = server.app_context
    store = archive_store(app)
    select = Forms(client.page(detail)).find(SELECTION_ROUTE)
    if choice == "include":
        assert client.submit(select)[0] == 303
        select = Forms(client.page(detail)).find(SELECTION_ROUTE)
    assert select["values"]["choice"] == choice and select["values"]["origin"] == detail
    before = disk_state(store.root)
    source = active.path.read_bytes()
    run = progress.read()["run"]
    validate, replace = store._validate_update, os.replace
    reached, release, completed = Event(), Event(), Event()
    replacements = []

    def pause(*args):
        result = validate(*args)
        reached.set()
        assert release.wait(60)
        return result

    def count(src, dest):
        if dest == store.root / "manifest.json" and change == "none":
            # A cooperating writer cannot change the run at the actual replacement.
            with pytest.raises(OSError), busy_lease(progress):
                pytest.fail("The progress lease was released before the manifest CAS")
        replace(src, dest)
        if dest == store.root / "manifest.json":
            replacements.append(dest.stat().st_ino)

    update = store.update_manifest

    def observed(*args, **kwargs):
        try:
            return update(*args, **kwargs)
        finally:
            completed.set()

    other = None
    lock = active.lock if family == "sessions" else active.capture.lock
    fence = {"busy": lock, "app": app.lock, "lease": busy_lease(progress)}.get(change)
    with (ThreadPoolExecutor(1) as pool, patch.object(store, "_validate_update", pause),
          patch.object(store, "update_manifest", observed), patch.object(os, "replace", count)):
        future = pool.submit(client.submit, select)
        try:
            assert reached.wait(60)
            if change == "resume":
                assert client.submit(resume)[0] == 303
                assert progress.read()["run"] != run
            elif change == "switch":
                other = switch(client, active, family)
            elif change == "edit":
                edit()
                assert active.path.read_bytes() != source
            elif change in ("same", "different"):
                copy = foreign(active, family)
                if change == "same":
                    copy.write_bytes(source)
                inode = active.path.stat().st_ino
                copy.replace(active.path)
                assert inode != active.path.stat().st_ino
            with fence or nullcontext():
                release.set()
                assert completed.wait(30)
        finally:
            release.set()
        status, headers, _ = future.result(timeout=60)
    finish(owner)
    after = disk_state(store.root)
    if other:
        path, raw = other
        current = (app.managed_stateful.active_session if family == "sessions"
                   else app.managed_stateful.active_match)
        assert current.path == path and path.read_bytes() == raw
    assert after[2] == before[2]
    return client, select, before, after, status, headers, replacements


@pytest.mark.parametrize("family", ["matches", "sessions"])
@pytest.mark.parametrize("choice", ["include", "exclude"])
@pytest.mark.parametrize("change", ["resume", "switch", "edit", "same", "different",
                                    "busy", "app", "lease", "none"])
def test_selection_publication(localized_server, family, choice, change):
    client, select, before, after, status, headers, writes = selection_race(
        localized_server, family, choice, change)
    if change == "none":
        assert status == 303
        assert headers["location"] == select["values"]["origin"]
        form = Forms(client.page(headers["location"])).find(SELECTION_ROUTE)
        assert form["values"]["choice"] != choice
        assert len(writes) == 1 and after[0].revision == before[0].revision + 1
        scope = localized_server.app_context.saved_match_analyses
        target, = (e.identity for e in before[0].evidence
                   if scope.token(before[0].space_id, e) == select["values"]["analysis"])
        expected = set(before[0].excluded_analysis_ids) ^ {target}
        assert set(after[0].excluded_analysis_ids) == expected
    else:
        assert status == 409 and "location" not in headers
        assert not writes and after == before
        if change in ("resume", "switch", "edit", "same", "different"):
            assert client.submit(select)[0] == 409
            assert disk_state(archive_store(localized_server.app_context).root) == before
        if change == "same":
            independent = select["values"]["origin"].split("/from-")[0]
            form = Forms(client.page(independent)).find(SELECTION_ROUTE)
            assert "origin" not in form["values"] and form["values"]["choice"] == choice
            response = client.submit(form)
            assert response[0] == 303 and response[1]["location"] == independent
            assert disk_state(archive_store(localized_server.app_context).root)[2] == before[2]
