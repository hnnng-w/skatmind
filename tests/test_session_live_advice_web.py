"""Native accepted input, unlocked current-position advice and final delivery."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_compact_card_entry_web import create_live
from test_frontend_language_switching import localized_server
from test_match_recording_recovery_web import follow
from test_recording_task_focus import Hierarchy
from test_session_recorded_review_web import (
    Browser,
    Forms,
    record_live_game,
    record_score_review_game,
)

import skatmind.api.v1.session.files as files
from skatmind.app_web import session_frontend
from skatmind.app_web import session_live_advice as live
from skatmind.app_web.server import SkatMindAppWebRequestHandlerV1 as Handler
from skatmind.app_web.session_recorded_review import project_recorded_session_decisions_v1
from skatmind.app_web.stateful_localization import card_name, text
from skatmind.deck import get_full_deck

__all__ = ["localized_server"]
START, EFFORT, STOP = live.LIVE_ROUTES


def post(browser, route, page=None, **kwargs):
    return browser.submit(Forms(page or browser.page()).find(route), **kwargs)


def tile_labels(page, group):
    markup = Hierarchy(page)
    tiles = {}
    assert not markup.within(group, "input") and not markup.within(group, "button")
    for tile in markup.within(group, "div"):
        attrs = tile["attrs"]
        if "data-card" in attrs:
            assert attrs["data-card"] not in tiles
            assert markup.visible(tile) == ("data-best" in attrs or group == "forced-card-guidance")
            tiles[attrs["data-card"]] = tile["text"]
    return tiles


def watch(monkeypatch):
    real, calls = live.evaluate_live_position, []

    def counted(request, **kwargs):
        calls.append(request)
        return real(request, **kwargs)

    monkeypatch.setattr(live, "evaluate_live_position", counted)
    return calls


def test_compact_declaration_first_advice_and_stale_generic_form(localized_server, monkeypatch):
    browser = Browser(localized_server)
    hand = create_live(browser)
    calls = watch(monkeypatch)
    follow(browser, post(browser, START))
    follow(browser, browser.submit(hand, cards=get_full_deck()[:10]))
    browser.command("set_declarer")
    page = browser.page()
    current = Forms(page).find("/sessions/command", kind="set_declaration")
    page = follow(browser, browser.submit(current, game_type="grand", hand_game="true"))
    active = localized_server.app_context.managed_stateful.active_session
    assert len(calls) == 1 and 'id="live-recommendation"' in page
    old = Forms(page).find("/sessions/undo")
    follow(browser, post(browser, "/sessions/open", browser.page("/sessions")))
    owner = localized_server.app_context.managed_stateful.active_session
    assert owner is not active and owner.generation == 1 and owner.document == active.document
    follow(browser, post(browser, START))
    before = owner.live.outcome
    assert browser.submit(old, target_revision="0")[0] == 409
    assert len(calls) == 2 and owner.live.outcome is before
    follow(browser, post(browser, "/sessions/undo", target_revision="0"))
    assert owner.state.revision == 0 and owner.live.effort is owner.live.outcome is None
    assert len(calls) == 2


def test_activation_before_setup_then_discard_and_generic_play(localized_server, monkeypatch):
    browser = Browser(localized_server)
    hand = create_live(browser)
    active = localized_server.app_context.managed_stateful.active_session
    calls = watch(monkeypatch)
    start = Forms(browser.page()).find(START)
    follow(browser, browser.submit(start))
    assert active.state.revision == 0 and active.live.effort == "quick"
    assert browser.submit(start)[0] == 409
    assert browser.submit(hand, cards=["CA", "CA"])[0] == 400
    follow(browser, browser.submit(hand, cards=get_full_deck()[:10]))
    browser.command("set_declarer")
    browser.command("set_declaration", game_type="grand", hand_game="false")
    follow(browser, post(browser, "/sessions/cards", cards=["D7", "H7"]))
    assert not calls
    page = follow(browser, post(browser, "/sessions/cards", cards=["D7", "CA"]))
    assert 'id="live-recommendation"' in page
    assert len(calls) == len(active.decision_checkpoints) == 1
    original = active.live.outcome
    assert (original.settings.requested_worlds, original.settings.wall_clock_timeout_ms,
            original.settings.random_seed) == (25, 5000, 0)
    assert calls[0].document["analysis_mode"] == "live_decision"
    assert active.execution is None and active.pending_evidence is None
    assert not active.analysis_forms and active.recorded_review_source is None
    for locale in ("de", "en"):
        page = follow(browser, post(browser, "/actions/profile/language", page, language=locale))
        assert text(locale, "analysis.live.active") in page
        assert 'id="live-recommendation"' in page
    assert len(calls) == 1 and active.live.outcome is original
    page = follow(browser, post(browser, EFFORT, page, analysis_effort="standard"))
    assert (active.live.outcome.settings.requested_worlds,
            active.live.outcome.settings.wall_clock_timeout_ms) == (100, 30000)
    # The specialist form still executes its independent Immediate analysis.
    page = follow(browser, post(browser, "/sessions/analyze", page, analysis_effort="quick"))
    assert active.execution.result.result.document["analysis_report"]
    before = active.execution
    page = follow(browser, post(browser, EFFORT, page, analysis_effort="more_time"))
    assert active.execution is before
    assert (active.live.outcome.settings.requested_worlds,
            active.live.outcome.settings.wall_clock_timeout_ms) == (400, 60000)
    assert active.live.outcome.settings.objective == original.settings.objective
    assert browser.request("GET", "/sessions/downloads/result.json")[2] == before.result_json_bytes
    count = len(calls)
    # A generic accepted own Play leaves another player next.
    response = browser.request("POST", "/sessions/command", {"managed_handle": active.handle,
        "expected_revision": str(active.state.revision), "kind": "record_play",
        "player_id": active.state.local_player_id, "card": "C10"})
    page = follow(browser, response)
    assert 'id="live-recommendation"' not in page and len(calls) == count
    assert 'class="live-frequency"' not in page
    assert active.live.effort == "more_time" and not active.analysis_forms
    assert project_recorded_session_decisions_v1(active).local_play_count == 1
    old_stop = Forms(page).find(STOP)
    follow(browser, browser.submit(old_stop))
    assert active.live.effort is None
    follow(browser, post(browser, START))
    assert active.live.effort == "more_time" and len(calls) == count
    assert browser.submit(old_stop)[0] == 409 and active.live.effort == "more_time"


@pytest.mark.parametrize("fault", ["timeout", "exception"])
def test_post_save_failure_is_not_a_recording_failure(localized_server, monkeypatch, fault):
    browser = Browser(localized_server)
    calls = watch(monkeypatch)
    _, plays = record_live_game(browser, play_count=3)
    active = localized_server.app_context.managed_stateful.active_session
    assert active.state.capture_mode == "live" and not calls and active.live.effort is None
    page = follow(browser, post(browser, START))
    form = Forms(page).find("/sessions/play")
    before = active.document
    with monkeypatch.context() as patch:
        def fail_save(*args, **kwargs):
            raise OSError("Injected save failure")
        patch.setattr(session_frontend, "save_session_persistence_file_v1", fail_save)
        code, _, rejected = browser.submit(form, cards=plays[3]["card"])
        assert code == 409
        retry = Forms(rejected.decode()).find("/sessions/play")
        assert "cards" not in retry["values"] and plays[3]["card"] in retry["card_buttons"]
        assert text("en", "live_capture.unsaved", cards=plays[3]["card"]) in rejected.decode()
        assert active.document is before and not calls
    persisted = []
    def fail(request, **kwargs):
        persisted.append(files.load_session_file(active.path).value.document)
        if fault == "timeout":
            from itertools import count
            return live.evaluate_live_game(live.live_rollout_view(request.to_dict()["document"]),
                worlds=25, timeout_ms=5000, clock=count(0, 6).__next__)
        raise RuntimeError("Injected analysis failure")
    monkeypatch.setattr(live, "evaluate_live_position", fail)
    # The generic command route can bring the perspective player to act.
    page = follow(browser, browser.request("POST", "/sessions/command", {
        "kind": "record_play", "managed_handle": active.handle,
        "expected_revision": str(active.state.revision),
        "player_id": active.state.players[2].player_id,
        "card": plays[3]["card"]}))
    assert persisted == [active.document] and active.state.revision == before.state.revision + 1
    assert active.decision_checkpoints[-1].source_revision == active.state.revision
    assert text("en", "analysis.live.unavailable") in page
    assert 'id="live-recommendation"' not in page
    assert 'class="live-frequency"' not in page and Forms(page).find("/sessions/play")
    if fault == "timeout":
        assert active.live.outcome.status == "timeout" and not active.live.outcome.ranked_cards
    assert Forms(page).find("/sessions/review-decision")
    follow(browser, post(browser, "/sessions/open", browser.page("/sessions")))
    reopened = localized_server.app_context.managed_stateful.active_session
    assert reopened is not active and reopened.document == persisted[0]
    assert reopened.live.effort is None and len(persisted) == 1


def test_visible_outcomes_for_defending_side(localized_server):
    browser = Browser(localized_server)
    record_score_review_game(browser, play_count=11)
    page = follow(browser, post(browser, START))
    advice = page.split('id="live-recommendation"', 1)[1].split("</fieldset>", 1)[0]
    active = localized_server.app_context.managed_stateful.active_session
    outcome = active.live.outcome
    assert outcome.local_side == "defenders" and outcome.status == "complete"
    assert text("en", "trick_progress.defenders") in advice
    tiles = tile_labels(page, "live-recommendation")
    assert set(tiles) == set(outcome.ranked_cards)
    for row in outcome.candidates:
        assert card_name("en", row.card) in tiles[row.card]
        assert f'{row.successes}/25' in tiles[row.card]
        assert f'{4*row.successes}%' in tiles[row.card]
    assert "<details" in advice and "expected point swing" not in advice.lower()


def test_equal_frequency_tiles_retry_then_record_and_keep_other_choices(localized_server):
    browser = Browser(localized_server)
    record_live_game(browser, play_count=7)
    active = localized_server.app_context.managed_stateful.active_session
    page = follow(browser, post(browser, START))
    page = follow(browser, post(browser, "/sessions/play", page, cards="H8"))
    tiles = tile_labels(page, "live-recommendation")
    assert tuple(tiles) == ("SA", "S10")
    for card, margin in (("SA", "-24.16"), ("S10", "-25.36")):
        assert all(value in tiles[card] for value in ("10/25", "40%", margin))
        assert (text("en", "rollout.marker.recommended") in tiles[card]) == (card == "SA")
    assert text("en", "analysis.live.tie_played_game_goal") in page
    revision = active.state.revision
    status, _, body = post(browser, "/sessions/play", page, cards="SQ")
    assert status == 400 and active.state.revision == revision
    retry = Forms(body.decode()).find("/sessions/play")
    assert "cards" not in retry["values"]
    assert text("en", "compact.rejected", cards="SQ") in body.decode()
    page = follow(browser, browser.submit(retry, cards="SA"))
    assert active.state.revision == revision + 1
    tiles = tile_labels(page, "live-recommendation")
    result = active.live.outcome
    assert len(tiles) == 7 and set(tiles) == set(result.ranked_cards)
    assert [card for card in tiles if "%" in tiles[card]] == list(result.ranked_cards)


def test_forced_final_turn_completion_and_undo(localized_server, monkeypatch):
    from test_forced_card_guidance import current_session
    from whole_game_review_fixtures import ten_decision_document

    active = current_session(localized_server)
    browser = Browser(localized_server)
    calls = watch(monkeypatch)
    before = active.path.read_bytes()
    page = follow(browser, post(browser, START))
    forced = 'id="forced-card-guidance"'
    assert forced in page and active.live.outcome.card == "S10"
    tiles = tile_labels(page, "forced-card-guidance")
    assert tuple(tiles) == ("S10",) and text("en", "analysis.live.forced") in tiles["S10"]
    assert "%" not in tiles["S10"]
    assert active.path.read_bytes() == before and not active.decision_checkpoints
    state = ten_decision_document(bid_value=18).state
    for record in state.command_log[active.state.revision:]:
        page = follow(browser, post(browser, "/sessions/play", page, cards=record.command.card))
        assert forced not in page and 'id="live-recommendation"' not in page
    ending = Forms(page).find("/sessions/command", kind="set_game_end")
    page = follow(browser, browser.submit(ending))
    assert active.state.phase == "ended" and active.live.outcome is None
    page = follow(browser, post(browser, "/sessions/undo", page,
                                target_revision=str(state.revision - 3)))
    assert forced in page and not calls and active.execution is None


def test_native_sacrifice_wins_more_games_without_future_or_archive(localized_server, monkeypatch):
    from test_automatic_session_web import install_session
    from test_historical_game import build_historical_input
    from test_session_transitions import _play_commands_from_data, _retrospective_before_play
    from whole_game_rollout_oracle import small_view

    import skatmind.api.v1.session as api
    from skatmind.app_web.saved_match_analyses import archive_store
    from skatmind.app_web.session_frontend import import_guided_session_v1

    app = localized_server.app_context
    browser = Browser(localized_server)
    install_session(app)
    follow(browser, post(browser, "/sessions/review-decision"))
    store = archive_store(app)
    assert store.snapshot().available_evidence_ids

    # Same eight-trick discriminator as the exact oracle, but only the declarer's
    # own hand and two discards are visible. No opponent hand is made public.
    view, hands, discards = small_view(public=False)
    ids = {"left": "player-a", "right": "player-b", "me": "player-c"}
    played = {actor: [] for actor in ids}
    tricks = []
    for trick in view.completed_tricks:
        plays = []
        for p in trick.plays:
            played[p.player].append(p.card)
            plays.append({"player_id": ids[p.player], "card": p.card})
        tricks.append({"plays": plays})
    deck = [card for actor in ("left", "right") for card in (*played[actor], *hands[actor])]
    data = build_historical_input(deck=deck + list(discards) + played["me"] + list(hands["me"]),
                                  declarer_player_id=ids["me"], bid_value=None)
    state = _retrospective_before_play(data, local_player_id=ids["me"])
    # The last opponent input will bring the declarer on lead.
    state = _play_commands_from_data(state, {"tricks": [*tricks[:-1], {
        "plays": tricks[-1]["plays"][:-1]}]})
    active = import_guided_session_v1(app.managed_stateful.root("sessions"), handle="c"*64,
        document=api.build_session_persistence_document(state).value.to_dict())
    app.managed_stateful.activate_session(active)
    def forbidden(*args, **kwargs):
        pytest.fail("Live advice accessed the unrelated archive")
    for method in ("snapshot", "read_evidence", "publish_object"):
        monkeypatch.setattr(type(store), method, forbidden)
    calls = watch(monkeypatch)
    page = follow(browser, post(browser, START))
    assert not calls
    page = follow(browser, post(browser, "/sessions/play", page, cards="SQ"))
    result = active.live.outcome
    assert result.ranked_cards == ("S9", "DA")
    assert [(c.card, c.successes) for c in result.candidates] == [("S9", 13), ("DA", 8)]
    tiles = tile_labels(page, "live-recommendation")
    assert tuple(tiles) == ("S9", "DA")
    assert "13/25" in tiles["S9"] and "52%" in tiles["S9"]
    assert "8/25" in tiles["DA"] and "32%" in tiles["DA"]
    assert result.settings.objective == "played_game_goal" and "no overbid evaluation" in page
    assert ' checked' not in page.split('data-card-mode="play"', 1)[1].split("</fieldset>")[0]
    document = calls[0].to_dict()["document"]
    assert document["analysis_mode"] == "live_decision" and "actual_card_played" not in document
    assert document["hand"] and document["skat"] and "public_declarer_cards" not in document
    assert not active.execution and not active.evidence_notice
    follow(browser, post(browser, "/sessions/analyze", page, analysis_effort="quick"))
    assert active.execution.result.result.document["recommendation"]["card"] == "DA"


@pytest.mark.parametrize("change", ["stop", "reopen", "undo", "correction", "effort", "reject",
                                     "external_restore"])
def test_slow_attempt_cannot_overwrite_newer_advice_or_feedback(
        localized_server, monkeypatch, change):
    browser = Browser(localized_server)
    _, plays = record_live_game(browser, play_count=3)
    app = localized_server.app_context
    active = app.managed_stateful.active_session
    before = active.document
    page = follow(browser, post(browser, START))
    entered, release = Event(), Event()
    real, calls = live.evaluate_live_position, []
    stopped = []

    def paused(request, **kwargs):
        calls.append(request)
        if len(calls) == 1:
            entered.set()
            assert release.wait(30)
            assert kwargs["cancelled"]()
            result = real(request, **kwargs)
            stopped.append(result.status)
            return result
        return real(request, **kwargs)

    monkeypatch.setattr(live, "evaluate_live_position", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(post, browser, "/sessions/play", page, cards=plays[3]["card"])
        try:
            assert entered.wait(15)
            # These acquisitions are on a different thread than the real native POST.
            for lock in (active.lock, app.lock, app.managed_stateful.session_lifecycle_lock):
                assert lock.acquire(timeout=1)
                lock.release()
            page = browser.page()
            assert text("en", "guided.running") in page
            if change == "stop":
                follow(browser, post(browser, STOP, page))
            elif change == "reopen":
                follow(browser, post(browser, "/sessions/open", browser.page("/sessions")))
            elif change == "undo":
                follow(browser, post(browser, "/sessions/undo", page,
                                     target_revision=str(before.state.revision)))
            elif change == "correction":
                response = browser.request("POST", "/sessions/command", {
                    "managed_handle": active.handle,
                    "expected_revision": str(active.state.revision),
                    "kind": "record_play", "target_revision": str(active.state.revision),
                    "player_id": active.state.players[2].player_id, "card": "H8"})
                follow(browser, response)
            elif change == "effort":
                follow(browser, post(browser, EFFORT, page, analysis_effort="standard"))
            elif change == "reject":
                assert post(browser, "/sessions/play", page, cards="CA")[0] == 400
            else:
                admitted = active.document
                for old, new in ((admitted, before), (before, admitted)):
                    saved = files.save_session_file(active.path, new,
                        expected_content_fingerprint=old.content_fingerprint).value
                    assert saved.status == "saved"
            newer = active.live.outcome
            feedback = app.form_feedback.current("sessions", active_identity=active)
        finally:
            release.set()
        status, headers, _ = first.result(timeout=15)
        assert status == 409 and "location" not in headers
    assert active.live.outcome is newer and not active.live.unavailable
    assert stopped == ["cancelled"]
    assert (newer is not None) == (change in {"effort", "correction"})
    assert (feedback is not None) == (change == "reject")
    assert app.form_feedback.current("sessions", active_identity=active) is feedback


def test_final_display_rechecks_original_attempt_after_render(localized_server, monkeypatch):
    browser = Browser(localized_server)
    record_live_game(browser, play_count=0)
    page = follow(browser, post(browser, START))
    assert 'id="live-recommendation"' in page
    entered, release = Event(), Event()
    real = Handler._send_bytes

    def paused(self, status, content, **kwargs):
        if b'id="live-recommendation"' in content and not entered.is_set():
            entered.set()
            assert release.wait(15)
        return real(self, status, content, **kwargs)
    monkeypatch.setattr(Handler, "_send_bytes", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(browser.request, "GET", "/sessions/current")
        try:
            assert entered.wait(10)
            assert post(browser, STOP, page)[0] == 303
        finally:
            release.set()
        status, _, content = first.result(timeout=15)
    assert status == 409 and b'id="live-recommendation"' not in content


@pytest.mark.parametrize("change", ["stop", "resubmit_stale"])
def test_admission_after_save_checks_exact_owner_and_input(localized_server, monkeypatch, change):
    import skatmind.app_web.server as server

    browser = Browser(localized_server)
    _, plays = record_live_game(browser, play_count=3)
    page = follow(browser, post(browser, START))
    calls = watch(monkeypatch)
    form = Forms(page).find("/sessions/play")
    entered, release = Event(), Event()
    real = server.run_live_attempt

    def paused(app, active, attempt):
        entered.set()
        assert release.wait(15)
        return real(app, active, attempt)

    monkeypatch.setattr(server, "run_live_attempt", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(browser.submit, form, cards=plays[3]["card"])
        try:
            assert entered.wait(10)
            if change == "stop":
                assert post(browser, STOP)[0] == 303
            else:
                assert browser.submit(form, cards=plays[3]["card"])[0] == 409
        finally:
            release.set()
        response = first.result(timeout=15)
        if change == "stop":
            assert response[0] == 409 and "location" not in response[1]
            page = browser.page()
        else:
            page = follow(browser, response)
    assert ('id="live-recommendation"' in page) == (change != "stop")
    assert len(calls) == int(change != "stop") and 'class="error-summary"' not in page
