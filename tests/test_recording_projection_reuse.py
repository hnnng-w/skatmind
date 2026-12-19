"""Count reconstruction below imported aliases, separately from physical discovery."""

import os
from collections import Counter
from dataclasses import replace

import pytest
from test_automatic_learning_delivery_receipt import rewrite_same_metadata
from test_automatic_match_learning import save
from test_automatic_session_web import install_session
from test_event_context_web import activate_match, create_context
from test_frontend_language_switching import localized_server
from test_historical_game import build_historical_input
from test_session_decision_observation import _observed
from test_session_position_export import _options
from test_session_recorded_review import context_for
from test_session_recorded_review_web import Browser
from test_session_transitions import _apply, _retrospective_before_play

import skatmind.app_web.server as server
import skatmind.match_workspace_persistence_codec as matches
import skatmind.session_history as history
import skatmind.session_persistence_codec as sessions
import skatmind.session_transitions as transitions
from skatmind.app_web.automatic_session_inventory import capture_mixed_inventory
from skatmind.app_web.translation_catalog import translate_frontend_message_v1 as text
from skatmind.automatic_match_evidence import build_managed_match_source
from skatmind.automatic_session_evidence import build_managed_session_source
from skatmind.errors import SkatMindInvariantError, SkatMindValidationError
from skatmind.session_checkpoint_collection import collect_session_decision_checkpoint_v1
from skatmind.session_commands import RecordSessionPlayCommandV1
from skatmind.session_decision_observation import observe_session_decision_checkpoint_v1
from skatmind.session_recorded_coverage import project_saved_session_coverage

__all__ = ["localized_server"]


def count_work(monkeypatch):
    counts = Counter()

    def count(module, name, key):
        original = getattr(module, name)

        def counted(*args, **kwargs):
            counts[key] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, counted)

    count(sessions, "_build_state", "session")
    count(matches, "_build_workspace", "match")
    count(transitions, "create_empty_session_projection_v1", "current")
    count(history, "create_empty_session_projection_v1", "prefix")
    return counts


@pytest.fixture(scope="module")
def complete():
    data = build_historical_input(hand_game=True, declarer_player_id="player-a", bid_value=24)
    state = _retrospective_before_play(data, local_player_id="player-a")
    saved = ()
    for trick in data["tricks"]:
        for play in trick["plays"]:
            if play["player_id"] == state.local_player_id:
                saved = collect_session_decision_checkpoint_v1(
                    state=state, decision_checkpoints=saved, export_options=_options(),
                ).decision_checkpoints
            state = _apply(state, RecordSessionPlayCommandV1(
                expected_revision=state.revision, player_id=play["player_id"], card=play["card"]))
    assert len(saved) == 10
    return state, saved


@pytest.mark.parametrize("size", (0, 1, 2, 10))
def test_coverage_shares_current_replay_but_reconstructs_historical_prefixes(
    complete, size, monkeypatch,
):
    state, saved = complete
    document = sessions.build_session_persistence_document_v1(
        state, decision_checkpoints=saved[:size])
    expected = tuple((index, cp, observe_session_decision_checkpoint_v1(
        state=state, checkpoint=cp)) for index, cp in enumerate(document.decision_checkpoints))
    counts = count_work(monkeypatch)
    coverage = project_saved_session_coverage(document)
    assert coverage.decisions == expected
    assert (coverage.recorded_plays, coverage.own_plays, coverage.missing_checkpoints) == (
        30, 10, 10 - size)
    assert counts == Counter(current=1, prefix=size)


def test_later_checkpoint_still_validated_after_shared_replay(complete):
    state, saved = complete
    invalid = replace(saved[1])
    document = sessions.build_session_persistence_document_v1(
        state, decision_checkpoints=(saved[0], invalid))
    object.__setattr__(document.decision_checkpoints[1], "source_capture_mode", "unknown")
    with pytest.raises(SkatMindInvariantError, match="immutable contract"):
        project_saved_session_coverage(document)


def test_same_revision_variants_share_only_the_prefix(monkeypatch):
    before, state, first = _observed()
    variants = collect_session_decision_checkpoint_v1(
        state=before, export_options=replace(_options(), sample_count=13),
        decision_checkpoints=(first,)).decision_checkpoints
    assert len(variants) == 2
    document = sessions.build_session_persistence_document_v1(
        state, decision_checkpoints=variants)
    counts = count_work(monkeypatch)
    row, = project_saved_session_coverage(document).decisions
    assert row[0] == 0 and row[1] is document.decision_checkpoints[0]
    assert row[2].observed_play_revision == state.revision
    assert counts == {"current": 1, "prefix": 1}


def test_discovery_and_each_panel_have_independent_single_resumes(localized_server, monkeypatch):
    app = localized_server.app_context
    active = activate_match(app)
    browser = Browser(localized_server)
    before = active.path.read_bytes()
    counts = count_work(monkeypatch)
    browser.page("/review/recorded")
    assert counts["match"] == 1
    for route in ("/matches/position/25", "/matches/review/25", "/matches/position/24"):
        counts.clear()
        page = browser.page(route)
        assert 'id="event-context"' in page and 'id="accounting"' in page
        assert text("en", "event.unavailable") not in page
        assert text("en", "accounting.unavailable") not in page
        assert counts["match"] == 2
    assert active.path.read_bytes() == before


def test_accounting_rechecks_same_metadata_replacement_after_event_panel(
    localized_server, monkeypatch,
):
    active = activate_match(localized_server.app_context)
    browser = Browser(localized_server)
    create_context(browser)
    path = active.path
    before = path.read_bytes()
    stamp = path.stat()
    original = server.render_event_context

    def replace_after_event(*args, **kwargs):
        panels = original(*args, **kwargs)
        replacement = path.with_suffix(".replacement")
        replacement.write_bytes(b"!" + before[1:])
        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        replacement.replace(path)
        return panels

    with monkeypatch.context() as patch:
        patch.setattr(server, "render_event_context", replace_after_event)
        page = browser.page("/matches/current")
    assert text("en", "event.unavailable") not in page
    assert text("en", "accounting.unavailable") in page
    assert text("en", "event.unavailable") in browser.page("/matches/current")
    path.write_bytes(before)
    assert text("en", "accounting.unavailable") not in browser.page("/matches/current")


def test_inventory_reconstructs_each_source_once_and_matches_standalone_builders(
    tmp_path, monkeypatch,
):
    app, active = context_for(tmp_path)
    _, match = save(app)
    expected_match = build_managed_match_source(match)
    expected_session = build_managed_session_source(active.document)
    counts = count_work(monkeypatch)
    for _ in range(2):
        counts.clear()
        inventory = capture_mixed_inventory(app.managed_home)
        assert inventory.matches.sources == (expected_match,)
        assert inventory.sessions.sources == (expected_session,)
        assert counts == {"session": 1, "match": 1, "current": 2, "prefix": 2}


def test_session_panels_and_archive_free_landing_recheck_independently(
    localized_server, monkeypatch,
):
    app = localized_server.app_context
    active = install_session(app)
    browser = Browser(localized_server)
    counts = count_work(monkeypatch)
    browser.page()
    assert counts["session"] == 2
    counts.clear()
    browser.page("/learning")
    assert counts == {"session": 2, "current": 4, "prefix": 4}
    handler = server.SkatMindAppWebRequestHandlerV1
    send = handler._send_bytes

    def change_before_headers(self, status, content, **kwargs):
        if self.path == "/learning" and status == 200:
            rewrite_same_metadata(active.path)
        return send(self, status, content, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(handler, "_send_bytes", change_before_headers)
        assert browser.request("GET", "/learning")[0] == 409
    browser.page("/learning")
    assert app.automatic_match_learning.store is None


def test_independent_source_builders_still_reject_inconsistent_documents(tmp_path):
    app, active = context_for(tmp_path)
    _, match = save(app)
    for document in (match, active.document):
        object.__setattr__(document, "content_fingerprint", "0" * 64)
    with pytest.raises(SkatMindInvariantError):
        build_managed_match_source(match)
    with pytest.raises(SkatMindValidationError):
        build_managed_session_source(active.document)
