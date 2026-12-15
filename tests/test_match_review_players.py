"""Recorded participant scope across rotation, historical exposure and original reuse."""

import re
from dataclasses import replace
from html import unescape
from threading import Event

import pytest
from test_euroskat_completion_integration import EXPOSED, HAND, event
from test_frontend_language_switching import localized_server as _localized_server
from test_match_recording_recovery_web import follow, operation_form
from test_match_result_only import enter
from test_match_rollout_retention import make_managed
from test_match_workspace_contracts import _definition, _observed_game, _set_game
from test_recorded_review_navigation import chooser_form, home_chooser
from test_session_recorded_review_web import Browser, Forms
from test_whole_match_job import finish, restart

from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.match_review_players import review_player_labels
from skatmind.app_web.pickup_review import match_batch_inputs
from skatmind.app_web.recorded_review_opening import RecordingOpenConflict
from skatmind.app_web.saved_match_analyses import archive_store
from skatmind.app_web.session_batch import SessionProgress
from skatmind.app_web.stateful_localization import text
from skatmind.app_web.whole_match_job import control, progress_file, proof
from skatmind.app_web.whole_match_plan import own_plays
from skatmind.app_web.whole_match_routes import OVERVIEW, PAGE, WHOLE_SETUP
from skatmind.app_web.whole_match_web import batch_settings
from skatmind.game_declaration import GameDeclaration
from skatmind.match_workspace_contracts import create_match_workspace_v1
from skatmind.match_workspace_operations import mark_match_workspace_passed_deal_v1
from skatmind.match_workspace_persistence import save_match_workspace_file_v1
from skatmind.match_workspace_persistence_codec import build_match_workspace_persistence_document_v1
from skatmind.observed_game_trace import ObservedPlayV1


def participant_recording(ids=("player-a", "player-b", "player-c"), labels=("Alex", "Chris", "Bea"),
                          title="Three games at one table"):
    players = tuple(replace(p, player_label=label, player_id=identity)
                    for p, label, identity in zip(
                        _definition().participants, labels, ids, strict=True))
    actors = dict(zip("abc", ids, strict=True))
    definition = _definition(match_id="synthetic-review-350", title=title,
                             participants=players, perspective_player_id=ids[0])
    workspace = create_match_workspace_v1(definition)
    for pos, contract, cards, cutoff in (
        (1, "grand", (("b", "DA"), ("c", "SA"), ("a", "CA")), 0),
        (2, "hearts", (("c", "SA"),), 0),
        (3, "null", (("a", "CA"), ("b", "DA"), ("c", "SA"),
                     ("a", "CK"), ("b", "DK"), ("c", "SK")), 3),
    ):
        exposed = tuple(c for c in EXPOSED if not cutoff or c != "SA")
        observations = (event("expose", ids[2], count=cutoff, cards=exposed),
                        event("give", ids[2], count=len(cards)))
        plays = tuple(ObservedPlayV1(decision_index=i, player_id=actors[p], card=c,
                                     decision_timecode=None) for i, (p, c) in enumerate(cards, 1))
        workspace = _set_game(workspace, _observed_game(definition, match_position=pos,
            declaration=GameDeclaration(contract, hand_game=True, bid_value=18),
            declarer_player_id=ids[2], plays=plays, observations=observations,
            perspective_initial_hand=HAND))
    return workspace


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def test_stable_ids_and_duplicate_player_labels():
    workspace = participant_recording()
    definition = workspace.match_definition
    participants = tuple(replace(p, player_label="Sam") for p in definition.participants)
    definition = replace(definition, participants=participants)
    for locale in ("en", "de"):
        series = review_player_labels(locale, definition, None)
        assert len(set(series.values())) == 3
        assert text(locale, "accounting.game_number", number=1) in series["player-c"]
        for game, seat in ((1, "middlehand"), (2, "forehand"), (3, "rearhand")):
            assert review_player_labels(locale, definition, game)["player-c"] == (
                "Sam — " + text(locale, "creation.seat." + seat))
    plays = own_plays(workspace, player_id="player-c")
    assert [(p.key, p.actual, p.reason) for p in plays] == [
        ("1:2", "SA", ""), ("2:1", "SA", ""), ("3:3", "SA", "acting_hand_unavailable"),
        ("3:6", "SK", "")]
    with pytest.raises(ValueError, match="participant"):
        own_plays(workspace, player_id="Sam")
    workspace = enter(workspace, 4, "player-c", "won", 48).workspace
    workspace = mark_match_workspace_passed_deal_v1(workspace, match_position=5,
        game_timecode=None, expected_revision=workspace.revision).workspace
    assert own_plays(workspace, player_id="player-c") == plays


@pytest.mark.parametrize("interrupt", ("pause", "save", "actor_change"))
def test_new_actor_checkpoint_retry_and_final_publication(tmp_path, monkeypatch, interrupt):
    app, active = make_managed(tmp_path / "home")
    assert active.capture.save_candidate(participant_recording()) == "saved"
    settings = batch_settings({"objective": "played_game_goal", "analysis_effort": "quick"})
    progress = progress_file(app, active)
    store = archive_store(app, initialize=True)
    entered, release = Event(), Event()
    validate = store._validate_update
    with monkeypatch.context() as patch:
        def delayed(*args):
            entered.set()
            assert release.wait(30)
            if interrupt == "save":
                raise OSError("Disposable write failure.")
            return validate(*args)
        patch.setattr(store, "_validate_update", delayed)
        control(app, active, "start", proof(active, None, requested_game=2), game=2,
                player_id="player-c", configuration=(settings, {}))
        thread = app.whole_match.worker.thread
        try:
            assert entered.wait(30)
            state = progress.read()
            if interrupt == "pause":
                control(app, active, "cancel", proof(active, state))
            elif interrupt == "actor_change":
                altered = {**state, "player_id": "player-b", "refs": {}}
                progress.write(altered)
                assert proof(active, altered) != proof(active, state)
                with pytest.raises(RecordingOpenConflict):
                    control(app, active, "cancel", proof(active, altered))
        finally:
            release.set()
        state = finish(app, active, thread)
    if interrupt == "actor_change":
        assert state == altered and not store.snapshot().manifest.evidence
        return
    if interrupt == "save":
        assert state["phase"] == "unsaved"
        with pytest.raises(RecordingOpenConflict):
            control(app, active, "start", proof(active, state, requested_game=2), game=2,
                    player_id="player-a", configuration=(settings, {}))
    else:
        assert state["phase"] == "paused"
        app, active = restart(app, active)

    def forbidden(*args, **kwargs):
        pytest.fail("Retry should admit or save the existing participant's comparison")
    monkeypatch.setattr("skatmind.app_web.whole_match_job.execute_match_decision_analysis_v1",
                        forbidden)
    with app.whole_match.lock:
        control(app, active, "resume", proof(active, state))
        thread = app.whole_match.worker.thread
    restored = finish(app, active, thread)
    assert restored["player_id"] == "player-c" and restored["phase"] == "finished"
    assert set(restored["refs"]) == {"2:1"}


def test_preplay_is_not_prepared_for_another_participant(monkeypatch):
    import skatmind.app_web.pickup_review as preplay

    def forbidden(*args, **kwargs):
        pytest.fail("Another participant's card run prepared a pre-play decision")
    monkeypatch.setattr(preplay, "match_pickup_decision", forbidden)
    monkeypatch.setattr(preplay, "match_auction_observations", forbidden)
    assert match_batch_inputs(participant_recording(), {"player_id": "player-c"}) == {}


def open_participant_recording(localized_server, workspace=None):
    app = localized_server.app_context
    workspace = workspace or participant_recording()
    path = app.managed_stateful.root("matches") / "three-games.json"
    assert save_match_workspace_file_v1(path, build_match_workspace_persistence_document_v1(
        workspace), expected_content_fingerprint=None).status == "saved"
    browser = Browser(localized_server)
    follow(browser, browser.submit(chooser_form(home_chooser(browser), "matches")))
    return browser, path, workspace


@pytest.mark.parametrize("other,actor,game", [
    ("Bea", "Bea selected", 1), ("bea", "Bea", None),
    ("Bea", 'Bea selected "checked" & <value>', 1),
    *(("Bea", "X" * n, 1) for n in (2047, 2048, 2049)),
], ids=["literal", "case", "escaped", "below", "at", "above"])
def test_imported_retry(localized_server, other, actor, game):
    from test_language_switch_context import switch
    from test_task_first_language_preservation import enhanced_switch, envelope

    workspace = participant_recording(("Alex", other, actor), ("Alex", "B selected", "B selected"))
    browser, path, _ = open_participant_recording(localized_server, workspace)
    app = localized_server.app_context
    active = app.managed_stateful.active_match
    original = path.read_bytes()
    action = PAGE + "/start"
    page = browser.page(PAGE + "/game/1" if game else WHOLE_SETUP)

    def options(html):
        select = re.search(r'<select[^>]*name="player_id".*?</select>', html, re.S)[0]
        return [(unescape(key), unescape(label)) for key, label in re.findall(
            r'<option value="([^"]*)"[^>]*>(.*?)</option>', select)]

    choices = options(page)
    key = choices[2][0]
    assert len({k for k, _ in choices}) == 3
    response = browser.submit(Forms(page).find(action), player_id=key, analysis_effort="quick",
                              objective="played_game_goal", random_seed="bad")
    assert response[0] == 400
    page = response[2].decode()
    initial = re.search(r'<html lang="(..)"', page)[1]
    for step, locale in enumerate((initial, "de" if initial == "en" else "en", initial)):
        if step == 1:
            page = switch(browser, page, locale)
        elif step == 2:
            page = follow(browser, enhanced_switch(browser, page,
                envelope(page, action, {"player_id": [key]}), locale))
        assert [k for k, _ in options(page)] == [k for k, _ in choices]
        assert [label for _, label in options(page)] == list(
            review_player_labels(locale, workspace.match_definition, game).values())
        retry = Forms(page).find(action)
        assert retry["values"]["player_id"] == key
        assert progress_file(app, active).read() is None and path.read_bytes() == original
    assert browser.submit(retry, random_seed="71")[0] == 303
    if worker := app.whole_match.worker:
        worker.thread.join(120)
    state = progress_file(app, active).read()
    assert state["phase"] == "finished" and state.get("game") == game
    assert state["player_id"] == actor
    assert set(state["refs"]) == ({"1:2"} if game else {"1:2", "2:1", "3:6"})
    for _, identity in state["refs"].values():
        report = archive_store(app).read_evidence(identity).report
        assert report.value.profile_binding.acting_player_id == actor
        settings = report.value.result.document["whole_game_rollout_result"]["settings"]
        assert settings["random_seed"] == 71 and settings["requested_worlds"] == 25
        assert settings["objective"] == "played_game_goal"
    assert active.workspace == workspace and path.read_bytes() == original


def test_no_prepared_perspective_decision_requires_explicit_selection(localized_server):
    from skatmind.app_web.task_first_match_state import build_task_first_match_page_state_v1
    from skatmind.app_web.task_first_projections import project_task_first_match_v1

    browser, path, workspace = open_participant_recording(localized_server)
    original = path.read_bytes()
    active = localized_server.app_context.managed_stateful.active_match
    page = browser.page("/matches/review/2")
    select = Forms(page).find("/matches/select-decision")
    assert select["values"]["decision_index"] == ""
    page = follow(browser, browser.submit(select, decision_index="1"))
    follow(browser, browser.submit(operation_form(page, "analyze_decision"),
        settings_mode="custom", immediate_sample_count="1", immediate_random_seed="123"))
    bea, = active.capture.report_store.list()
    assert bea.value.profile_binding.acting_player_id == "player-c"
    browser.page("/matches/review/1")
    page = browser.page("/matches/review/2")
    assert Forms(page).find("/matches/select-decision")["values"]["decision_index"] == ""
    assert 'data-ready="false"' in page and 'value="analyze_decision"' not in page
    view = project_task_first_match_v1(workspace, selected_position=2)
    state = build_task_first_match_page_state_v1(active, view)
    assert "match.analysis.analyze_decision" not in state["analysis_forms"]
    assert active.capture.report_store.list() == (bea,) and path.read_bytes() == original


def test_switch_resume_reuse_and_actor_bound_navigation(localized_server):
    app = localized_server.app_context
    browser, path, workspace = open_participant_recording(localized_server)
    original = path.read_bytes()
    active = app.managed_stateful.active_match
    progress = progress_file(app, active)

    def finished(response):
        assert response[0] == 303
        if worker := app.whole_match.worker:
            worker.thread.join(120)
        assert app.whole_match.worker is None
        state = progress.read()
        assert state["phase"] == "finished"
        return state

    def start(route):
        return Forms(browser.page(route)).find(PAGE + "/start")

    game = PAGE + "/game/1"
    fresh = start(game)
    assert fresh["values"]["player_id"] == "player-a"
    invalid = browser.submit(fresh, player_id="PLAYER-A")
    assert invalid[0] == 400 and progress.read() is None
    assert Forms(invalid[2].decode()).find(PAGE + "/start")["values"]["player_id"] == ""
    rejected = browser.submit(start(game), player_id="player-c", random_seed="bad")
    assert rejected[0] == 400 and progress.read() is None
    recovered = Forms(rejected[2].decode()).find(PAGE + "/start")
    assert recovered["values"]["player_id"] == "player-c"
    first = finished(browser.submit(recovered, objective="played_game_goal",
                                    analysis_effort="quick", random_seed="0"))
    assert first["player_id"] == "player-c" and first["game"] == 1
    assert set(first["refs"]) == {"1:2"}
    # Legacy Session/Cent progress cannot acquire a Match participant field.
    session = SessionProgress(app.managed_home.root, "three-games.json")
    session.path, session.root = progress.path, progress.root
    with pytest.raises(ValueError):
        session.read()
    assert browser.submit(fresh)[0] == 409
    page = browser.page(OVERVIEW)
    assert "Bea" in page and text("en", "task.value.declarer") in page
    detail = re.search(r'href="([^"]+/from-review/1/2/[^"]+)"', page)[1]
    original_route = detail.partition("/from-review/")[0]
    def downloads():
        results = [browser.request("GET", original_route + f"/{kind}.json")
                   for kind in ("request", "result")]
        assert all(status == 200 and raw for status, _, raw in results)
        return [raw for _, _, raw in results]
    original_downloads = downloads()
    # The return-to-review route restores the exact card in both single-decision forms.
    direct = browser.page(detail + "/review")
    assert Forms(direct).find("/matches/review-whole-game")["values"]["decision_index"] == "2"
    old_watch = re.search(r'data-batch-watch="([^"]+)"', page)[1]
    resumed = finished(browser.submit(Forms(page).find(PAGE + "/resume")))
    assert resumed["refs"] == first["refs"] and resumed["player_id"] == "player-c"
    assert browser.request("GET", old_watch + "/results")[0] == 409
    assert browser.request("GET", detail + "/overview")[0] == 409
    series = finished(browser.submit(start(WHOLE_SETUP), player_id="player-c",
                                     objective="played_game_goal", analysis_effort="quick"))
    assert series["refs"]["1:2"] == ["reused", first["refs"]["1:2"][1]]
    assert set(series["refs"]) == {"1:2", "2:1", "3:6"}
    store = archive_store(app)
    for key, (_, identity) in series["refs"].items():
        retained = store.read_evidence(identity)
        assert retained.entry.situation.actor_id == retained.comparison.reference.acting_player_id
        assert retained.entry.situation.actor_id == "player-c"
        assert retained.report.match_position == int(key.split(":")[0])
    assert text("en", "recordings.skip.acting_hand_unavailable") in unescape(browser.page(OVERVIEW))
    service = AutomaticMatchLearningServiceV1.open(app)
    generation = service.update().generation
    assert set(generation.recipe.evidence_ids) == {ref[1] for ref in series["refs"].values()}
    excluded = first["refs"]["1:2"][1]
    before = store.snapshot().manifest
    assert store.update_manifest(replace(before, revision=before.revision + 1,
        excluded_analysis_ids=(excluded,)), expected_manifest=before.fingerprint).status == "saved"
    assert set(service.update().generation.recipe.evidence_ids) == (
        set(generation.recipe.evidence_ids) - {excluded})
    returned = finished(browser.submit(start(game), objective="played_game_goal",
                                       analysis_effort="quick"))
    assert "player_id" not in returned and set(returned["refs"]) == {"1:3"}
    assert text("en", "task.value.defender") in browser.page(OVERVIEW)
    assert store.snapshot().manifest.current_generation is not None
    assert store.snapshot().manifest.excluded_analysis_ids == (excluded,)
    assert downloads() == original_downloads
    assert active.workspace == workspace and path.read_bytes() == original
