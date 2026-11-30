"""Presentation-only navigation over canonical accepted Match views."""

import re
from dataclasses import replace
from html import escape
from types import SimpleNamespace

import pytest
from test_match_workspace_contracts import (
    _complete_observed_game,
    _definition,
    _observed_game,
    _seat_order,
)

from skatmind.app_web.match_review_rendering import render_match_review_v1
from skatmind.app_web.task_first_match_rendering import render_task_first_match_v1
from skatmind.app_web.task_first_match_state import build_task_first_match_page_state_v1
from skatmind.app_web.task_first_projections import project_task_first_match_v1
from skatmind.app_web.translation_catalog import translate_frontend_message_v1 as text
from skatmind.capture_web.report_store import MatchAnalysisReportStoreV1
from skatmind.match_workspace_contracts import create_match_workspace_v1
from skatmind.match_workspace_operations import (
    mark_match_workspace_passed_deal_v1,
    set_match_workspace_observed_game_v1,
)


def workspace_for(states):
    definition = _definition()
    definition = replace(definition, participants=tuple(replace(p,
        player_label=f'<Player {i}> & "' + "Long Name " * 8 + '"')
        for i, p in enumerate(definition.participants, 1)))
    workspace = create_match_workspace_v1(definition)
    complete = _complete_observed_game(definition)
    for number, state in enumerate(states, 1):
        if state == "empty":
            continue
        if state == "passed":
            workspace = mark_match_workspace_passed_deal_v1(workspace, match_position=number,
                game_timecode=None, expected_revision=workspace.revision).workspace
            continue
        mapping = dict(zip(_seat_order(definition, 3), _seat_order(definition, number),
                           strict=True))
        game = _observed_game(definition, match_position=number,
            declaration=None if state == "started" else complete.declaration,
            declarer_player_id=None if state == "started" else mapping[complete.declarer_player_id],
            plays=tuple(replace(play, player_id=mapping[play.player_id]) for play in
                complete.plays[:state if type(state) is int else
                    30 if state == "complete" else 4 if state == "partial" else 0]))
        workspace = set_match_workspace_observed_game_v1(workspace, game,
            expected_revision=workspace.revision).workspace
    return workspace


def rendered(workspace, selected, locale):
    """Intermediate renderer output for projection assertions, not browser submission."""
    view = project_task_first_match_v1(workspace, selected_position=selected)
    context = SimpleNamespace(workspace=workspace, analysis_forms={},
                              selected_position=selected, selected_review_decision=None,
                              capture=SimpleNamespace(report_store=MatchAnalysisReportStoreV1()))
    state = build_task_first_match_page_state_v1(context, view)
    html = render_task_first_match_v1(state, view, managed_handle="a" * 64, locale=locale)
    return view, state, html


@pytest.fixture(scope="module")
def mixed():
    return workspace_for(("complete", "passed", "started", "declaration", "partial"))


@pytest.mark.parametrize("locale", ("de", "en"))
@pytest.mark.parametrize("selected,action", ((1, None), (2, None), (3, "set_declaration"),
    (4, "append_plays"), (5, "append_plays"), (6, "start_game"), (36, "start_game")))
def test_selected_identity_controls_seats_and_single_overview(mixed, selected, action, locale):
    view, state, html = rendered(mixed, selected, locale)
    assert view.next_position == 3 and view.workflow.primary_action == action
    recording, overview = html.split('<section id="match-games"', 1)
    assert 'class="match-tile' not in recording
    heading = text(locale, "task.match.game_heading", number=selected)
    assert f'<h2 id="match-recording-heading">{heading}</h2>' in recording
    assert text(locale, "task.match.round", number=view.selected.round_number) not in recording
    seats = re.search(r'<dl class="match-game-seats">(.*?)</dl>', recording, re.S)[1]
    for seat in ("forehand", "middlehand", "rearhand"):
        player = next(p for p in mixed.match_definition.participants
                      if p.player_id == getattr(view.selected, seat + "_player_id"))
        assert ('<dt>' + text(locale, "creation.seat." + seat) + '</dt><dd>'
                + escape(player.player_label) + '</dd>') in seats
    assert "<Player" not in html
    assert ('href="/matches/position/3#match-recording"' in recording) == (selected != 3)
    continuation_key = ("task.match.open_game" if selected in (1, 2)
                        else "task.match.first_unfinished")
    assert (text(locale, continuation_key, number=3) in recording) == (selected != 3)
    assert 'href="#match-games"' in recording
    assert recording.count(f'href="/matches/review/{selected}"') == 1
    for step in view.workflow.completed_steps:
        assert (text(locale, f"task.match.action.{step}") + ' — '
                + text(locale, "task.recorded")) not in recording
    assert text(locale, view.workflow.next_task_key) not in recording
    assert 'aria-labelledby="match-games-heading"' in overview and 'tabindex="-1"' in overview
    assert re.findall(r'class="match-tile(?: selected)?" href="([^"]+)"', overview) == [
        f"/matches/position/{n}#match-recording" for n in range(1, 37)]
    assert overview.count('class="round-slots"') == 12
    assert overview.count('aria-current="page"') == 1
    assert len(re.findall(r'\bid="([^"]+)"', html)) == len(set(re.findall(r'\bid="([^"]+)"', html)))
    hand_editor = re.search(
        r'<details class="advanced-settings match-source-editor" '
        r'data-source="perspective_initial_hand"[^>]*>'
        r'<summary id="match-initial-hand">.*?</details>',
        recording, re.S)
    assert bool(hand_editor) == (state["game"] is not None)
    current_task = recording
    if hand_editor:
        assert hand_editor[0].count('class="primary"') == 1
        assert 'name="recording_action" value="perspective_hand_selected"' in hand_editor[0]
    source_editors = re.findall(
        r'<details class="advanced-settings match-source-editor"[^>]*>.*?</details>',
        recording, re.S)
    assert len(source_editors) == (3 if state["game"] is not None else 0)
    for editor in source_editors:
        assert editor.count('class="primary"') == 1
        current_task = current_task.replace(editor, "")
    if action:
        assert f'value="{action}"' in current_task and current_task.count('class="primary"') == 1
    else:
        assert 'class="primary"' not in current_task
    assert recording.count('class="primary"') == int(action is not None) + len(source_editors)
    perspective = next(p for p in mixed.match_definition.participants
                       if p.player_id == mixed.match_definition.perspective_player_id)
    caption = escape(text(locale, "creation.match.recording_perspective",
                          player=perspective.player_label))
    assert '<p id="match-recording-perspective">' + caption + '</p>' in recording
    if selected in (1, 5):
        assert recording.index('class="recorded-history"') > recording.index(
            'recording-progress-layout')
    if selected == 1:
        assert 'data-unplayed-cards' in recording
    if selected in (2, 6, 36):
        assert state["game"] is None and 'data-unplayed-cards' not in recording
    review = render_match_review_v1(state, view, managed_handle="a" * 64, locale=locale)
    from test_review_return_labels import assert_link
    assert_link(recording, f"/matches/review/{selected}", text(locale, "batch.analyze_game"))
    assert caption in review
    assert_link(review, f"/matches/position/{selected}#match-recording",
        text(locale, "match_nav.record"))
    assert text(locale, "task.match.position", number=selected) in review
    assert "Position " not in review


def test_intermediate_evidence_fragments_are_not_native_submission_documents(mixed):
    from test_match_declaration_drafts import NativePage

    _, _, html = rendered(mixed, 3, "en")
    page = NativePage(html)
    assert page.owner(page.button("perspective_hand_selected")) is None
    with pytest.raises(AssertionError, match="final emitted native form ownership"):
        page.submission("perspective_hand_selected")


@pytest.mark.parametrize("kind,next_position,observed,complete,passed", (
    ("empty", 1, 0, 0, 0), ("started", 1, 36, 0, 0),
    ("passed", None, 0, 0, 36), ("complete", None, 36, 36, 0)))
@pytest.mark.parametrize("locale", ("en", "de"))
def test_recording_completion_is_not_occupancy(
    kind, next_position, observed, complete, passed, locale,
):
    workspace = workspace_for((kind,) * 36)
    view, state, html = rendered(workspace, 2, locale)
    assert view.next_position == next_position
    assert state["progress"]["status"] == ("empty" if kind == "empty" else "complete")
    assert text(locale, "task.match.progress_value", observed=observed,
                complete=complete, passed=passed) in html
    assert (text(locale, "task.match.all_complete") in html) == (next_position is None)
    assert (text(locale, "task.match.first_unfinished", number=1) in html) == (next_position == 1)
    assert view.selected_position == 2


PROGRESS = {
    "en": {
        "empty": "Not yet recorded", "started": "Declaration needed",
        "declaration": "Ready to record Cards; no Cards recorded yet",
        1: "Partially recorded: 0 of 10 Tricks; 1 Card in Trick 1",
        2: "Partially recorded: 0 of 10 Tricks; 2 Cards in Trick 1",
        3: "Partially recorded: 1 of 10 Tricks",
        4: "Partially recorded: 1 of 10 Tricks; 1 Card in Trick 2",
        29: "Partially recorded: 9 of 10 Tricks; 2 Cards in Trick 10",
        30: "Play record complete", "passed": "Passed",
    },
    "de": {
        "empty": "Noch nicht erfasst", "started": "Ansage erforderlich",
        "declaration": "Bereit zur Kartenerfassung; noch keine Karten erfasst",
        1: "Teilweise erfasst: 0 von 10 Stichen; 1 Karte in Stich 1",
        2: "Teilweise erfasst: 0 von 10 Stichen; 2 Karten in Stich 1",
        3: "Teilweise erfasst: 1 von 10 Stichen",
        4: "Teilweise erfasst: 1 von 10 Stichen; 1 Karte in Stich 2",
        29: "Teilweise erfasst: 9 von 10 Stichen; 2 Karten in Stich 10",
        30: "Spielverlauf vollständig erfasst", "passed": "Eingepasst",
    },
}


@pytest.fixture(scope="module")
def progress_workspace():
    # One legal complete trace supplies all prefixes, rather than one full replay per label.
    return workspace_for(tuple(PROGRESS["en"]))


@pytest.mark.parametrize("locale", ("de", "en"))
@pytest.mark.parametrize("number,kind", tuple(enumerate(PROGRESS["en"], 1)))
def test_literal_accepted_progress(progress_workspace, number, kind, locale):
    view, _, html = rendered(progress_workspace, number, locale)
    caption = PROGRESS[locale][kind]
    recording, overview = html.split('<section id="match-games"', 1)
    assert f'<p class="match-recording-status">{caption}</p>' in recording
    tile = re.search(r'<a class="match-tile selected".*?</a>', overview, re.S)[0]
    assert f'<span class="match-tile-status">{caption}</span>' in tile
    assert text(locale, "task.match.plays", count=view.selected.play_count) not in tile
    if type(kind) is int:
        assert view.selected.play_count == kind
        assert view.selected.completed_trick_count == kind // 3
        assert view.selected.current_trick_play_count == kind % 3
        assert view.selected.game_state == ("play_complete" if kind == 30 else "play_in_progress")
    assert '<span>' + text(locale, "task.match.selected") + '</span>' in tile
    assert tile.count('aria-current="page"') == overview.count('aria-current="page"') == 1
    round_caption = text(locale, "task.match.round", number=view.selected.round_number)
    assert f'<p>{round_caption}</p>' not in recording
    assert re.findall(r'<h3[^>]*>(.*?)</h3><div class="round-slots">', overview) == [
        text(locale, "task.match.round", number=n) for n in range(1, 13)]


@pytest.mark.parametrize("locale,caption,context", (
    ("en", "Open Game 3 for recording", "First Game with incomplete recording"),
    ("de", "Spiel 3 zur Erfassung öffnen", "Erstes Spiel mit unvollständiger Erfassung"),
))
def test_literal_earlier_unfinished_target(mixed, locale, caption, context):
    view, _, html = rendered(mixed, 5, locale)
    assert view.next_position == 3
    recording, overview = html.split('<section id="match-games"', 1)
    assert f'{context}: <a href="/matches/position/3#match-recording">{caption}</a>' in recording
    tile = re.search(
        r'<a class="match-tile" href="/matches/position/3#match-recording".*?</a>',
        overview, re.S)[0]
    assert context in tile and 'aria-current' not in tile


@pytest.mark.parametrize("plays,tricks", (
    (0, 0), (30, 10), (31, 10), (-1, 0), (2, 1), (29, 10), (4, 0),
    (True, 0), (3, True), (3.0, 1), (3, 1.0), ("3", 1), (3, -1),
))
def test_defensive_partial_counts_are_not_clamped_or_completed(plays, tricks):
    from skatmind.app_web.task_first_match_rendering import _recording_status
    with pytest.raises(ValueError, match="Partial recording counts"):
        _recording_status(SimpleNamespace(game_state="play_in_progress",
            play_count=plays, completed_trick_count=tricks), "en")
