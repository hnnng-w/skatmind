"""Native maintenance against genuine saved originals in disposable managed homes."""

import re
from html import unescape

import pytest
from automatic_learning_helpers import source_fixture
from test_automatic_learning_source_release import cleanup_form, confirm
from test_automatic_learning_ui import EXCLUDE, create, localized_server
from test_automatic_match_learning import rewrite
from test_automatic_match_learning_evidence import forbid_execution
from test_automatic_session_web import install_session
from test_match_recording_recovery_web import follow, operation_form
from test_recorded_review_navigation import chooser_form, home_chooser
from test_saved_match_analyses_web import _live_quick
from test_session_decision_observation import _observed
from test_session_recorded_review_web import Browser, Forms
from test_session_transitions import _apply

from skatmind import automatic_learning_io as io
from skatmind.app_web.match_frontend import reload_unified_match_v1
from skatmind.app_web.saved_match_analyses import archive_store
from skatmind.app_web.stateful_localization import text
from skatmind.match_workspace_persistence import load_match_workspace_file_v1
from skatmind.session_commands import RecordSessionPlayCommandV1
from skatmind.session_persistence import save_session_persistence_file_v1
from skatmind.session_persistence_codec import build_session_persistence_document_v1

__all__ = ["localized_server"]


def saved_downloads(browser, family):
    base = f"/{family}/saved-analyses"
    routes = re.findall(r'href="(' + base + r'/[0-9a-f]{64})"', browser.page(base))
    originals = {}
    for route in routes:
        browser.page(route)
        for kind in ("request", "result"):
            status, _, raw = browser.request("GET", f"{route}/{kind}.json")
            assert status == 200 and raw
            originals[route, kind] = raw
    return originals


def preview_removal(browser):
    page = browser.page("/learning/automatic")
    return follow(browser, browser.submit(cleanup_form(page, "old_evidence")))


def record_versions(server, family, divergent):
    app = server.app_context
    if family == "matches":
        browser, path, original, live = _live_quick(server)
        browser.page(live)
        if divergent:
            rewrite(path, load_match_workspace_file_v1(path).document)
            reload_unified_match_v1(app.managed_stateful.active_match)
            form = operation_form(browser.page("/matches/review/2"), "analyze_decision")
            follow(browser, browser.submit(form, settings_mode="ordinary", analysis_effort="quick"))
    else:
        active = install_session(app)
        path, browser = active.path, Browser(server)
        original = path.read_bytes()
        follow(browser, browser.submit(Forms(browser.page()).find("/sessions/review-decision")))
        if divergent:
            state, _, checkpoint = _observed()
            changed = _apply(state, RecordSessionPlayCommandV1(expected_revision=state.revision,
                player_id=checkpoint.acting_player_id, card="CK"))
            document = build_session_persistence_document_v1(changed,
                decision_checkpoints=(checkpoint,))
            save_session_persistence_file_v1(path, document,
                expected_content_fingerprint=active.document.content_fingerprint)
            follow(browser, browser.submit(chooser_form(home_chooser(browser), family)))
            follow(browser, browser.submit(Forms(browser.page()).find("/sessions/review-decision")))
    return browser, path, original


@pytest.mark.parametrize("family", ("matches", "sessions"))
@pytest.mark.parametrize("divergent", (False, True))
def test_duplicate_owners_preserve_originals_through_confirmed_cleanup(
    localized_server, monkeypatch, family, divergent,
):
    app = localized_server.app_context
    browser, path, original = record_versions(localized_server, family, divergent)
    calls = forbid_execution(monkeypatch)
    create(browser)
    store = archive_store(app)
    before = store.snapshot().manifest
    assert before.current_generation is not None
    assert len(before.evidence) == 1 + divergent
    originals = saved_downloads(browser, family)
    assert len(originals) == 2 * len(before.evidence)
    objects = {io.object_path(store.root, row.reference): store.read_object(row.reference).raw
               for row in before.objects}
    duplicate = path.with_name("copy.json")
    duplicate.write_bytes(original)
    # A real orphan gives the preview an independently confirmable effect.
    _, orphan = source_fixture()
    store.publish_object(orphan)
    preview = preview_removal(browser)
    value = app.automatic_learning_ui.confirmation
    rows = value.view.binding.inventory.rows
    assert [row.status for row in rows] == ["ambiguous", "ambiguous"]
    assert {row.source_version_id for row in rows} == {
        entry.source_version_id for entry in before.evidence}
    confirm(browser, preview)
    after = store.snapshot().manifest
    assert after.evidence == before.evidence
    assert after == value.cleanup.manifest == before
    assert value.cleanup.removed_evidence_ids == value.evidence == ()
    assert text("en", "automatic.cleanup_effect", objects=1, reports=0) in unescape(preview)
    assert not io.object_path(store.root, orphan.reference).exists()
    assert all(file.read_bytes() == raw for file, raw in objects.items())
    duplicate.unlink()
    assert saved_downloads(browser, family) == originals
    assert calls == []


@pytest.mark.parametrize(("family", "raw", "status", "locale"), (
    ("matches", b"{", "invalid", "en"),
    ("sessions", b'{"session_persistence_version":99}', "unsupported", "de"),
    ("sessions", b'{"session_id":"untrusted"}', "invalid", "en"),
))
def test_unknown_identity_blocks_only_report_removal(
    localized_server, family, raw, status, locale,
):
    app = localized_server.app_context
    browser, path, _, _ = _live_quick(localized_server)
    store = archive_store(app)
    before = store.snapshot().manifest
    assert len(before.evidence) == 1
    path.unlink()
    candidate = app.managed_home.category(family).path / path.name
    candidate.write_bytes(raw)
    page = browser.page("/learning/automatic")
    follow(browser, browser.submit(Forms(page).find("/actions/profile/language"), language=locale))
    for with_orphan in (False, True):
        if with_orphan:
            _, orphan = source_fixture()
            store.publish_object(orphan)
        preview = preview_removal(browser)
        value = app.automatic_learning_ui.confirmation
        row, = value.view.binding.inventory.rows
        assert row.status == status and row.source is row.source_version_id is None
        assert value.cleanup.manifest == before
        assert value.cleanup.removed_evidence_ids == value.evidence == ()
        assert text(locale, "automatic.preview.unidentified") in unescape(preview)
        assert text(locale, "automatic.preview.old_evidence") not in unescape(preview)
        if with_orphan:
            assert text(locale, "automatic.preview.cleanup") in unescape(preview)
            confirm(browser, preview)
            assert not io.object_path(store.root, orphan.reference).exists()
        else:
            assert text(locale, "automatic.preview.no_changes") in unescape(preview)
            assert 'name="confirm_apply"' not in preview
    assert store.snapshot().manifest == before
    assert candidate.read_bytes() == raw


@pytest.mark.parametrize("family", ("matches", "sessions"))
def test_explicit_exclusion_preserves_saved_original(localized_server, family):
    browser, _, _ = record_versions(localized_server, family, False)
    page = create(browser)
    confirm(browser, follow(browser, browser.submit(Forms(page).find(EXCLUDE))))
    preview = preview_removal(browser)
    value = localized_server.app_context.automatic_learning_ui.confirmation
    row, = value.view.binding.inventory.rows
    assert row.status == "explicit"
    assert len(value.cleanup.manifest.evidence) == 1
    assert value.cleanup.manifest == value.view.binding.resumed.manifest
    assert 'name="confirm_apply"' not in preview


def test_restored_version_invalidates_consent_but_absent_version_can_be_removed(localized_server):
    app = localized_server.app_context
    browser, path, original, _ = _live_quick(localized_server)
    store = archive_store(app)
    before = store.snapshot().manifest
    report, = before.evidence
    path.unlink()
    form = Forms(preview_removal(browser)).find("/learning/automatic/confirm")
    path.write_bytes(original)
    assert browser.submit(form, confirm_apply="on")[0] == 409
    assert store.snapshot().manifest == before
    rewrite(path, load_match_workspace_file_v1(path).document)
    form = Forms(preview_removal(browser)).find("/learning/automatic/confirm")
    duplicate = path.with_name("copy.json")
    duplicate.write_bytes(original)
    assert browser.submit(form, confirm_apply="on")[0] == 409
    assert store.snapshot().manifest == before
    assert 'name="confirm_apply"' not in preview_removal(browser)
    # Both owners now carry the correction. Neither holds the original version.
    duplicate.write_bytes(path.read_bytes())
    preview = preview_removal(browser)
    value = app.automatic_learning_ui.confirmation
    assert value.cleanup.removed_evidence_ids == (report.identity,)
    assert store.snapshot().manifest == before
    confirm(browser, preview)
    assert store.snapshot().manifest.evidence == ()
    assert not io.object_path(store.root, report.envelope).exists()
    assert duplicate.read_bytes() == path.read_bytes()
