"""Verify the submitted native control, its saved source and its precise landing."""

import re
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from test_frontend_language_switching import localized_server
from test_live_hand_preparation import post
from test_live_pickup_preparation import controls, pickup, submit
from test_match_declaration_drafts import NativePage
from test_match_recording_recovery_web import follow
from test_recording_task_focus import Hierarchy
from test_session_recorded_review_web import Browser, Forms

from skatmind.app_web.server import SkatMindAppWebRequestHandlerV1 as Handler

__all__ = ["localized_server"]
OPENING = "CJ CA C10 C9 C8 SJ SK DJ DA D8".split()


def opening(browser, family="session"):
    page = pickup(browser, family)
    page = follow(browser, post(browser, submit(controls(page, cards=["DJ", "D8"]), "save")))
    return follow(browser, post(browser, submit(controls(page, cards=["HQ", "D7"],
                                                         contract=["grand"]), "save")))


def submissions(page):
    native = NativePage(page)
    choices = {}
    for button in native.controls:
        if button.get("name") != "cards" or button["tag"] != "button":
            continue
        assert button["type"] == "submit" and button["aria-label"]
        route, fields = native.submission_for(button)
        assert fields["cards"] == button["value"]
        assert native.owner(button)["class"] == "direct-cards"
        choices[button["value"]] = route, fields
    return choices


@pytest.mark.parametrize("family", ["session", "cent", "match"])
def test_native_play_source_and_help_independent_order(localized_server, family):
    browser = Browser(localized_server)
    page = opening(browser, family)
    offered = submissions(page)
    assert offered
    base = "/matches" if family == "match" else "/sessions"
    page = follow(browser, browser.submit(Forms(page).find(base + "/live-start")))
    assert offered == submissions(page)
    if family == "session":
        assert list(offered) == OPENING
        result = localized_server.app_context.managed_stateful.active_session.live.outcome
        counts = {c.card: c.successes for c in result.candidates}
        assert result.settings.objective == "complete_settlement"
        assert result.completed_common_worlds == 25
        assert [counts[c] for c in ("D8", "CJ", "SJ")] == [23, 21, 21]
    choice = next(iter(offered.values()))
    response = post(browser, choice)
    page = follow(browser, response)
    anchor = response[1]["location"].split("#")[1]
    assert re.fullmatch("next-card-[a-f0-9]{64}", anchor)
    assert f'<h3 tabindex="-1" id="{anchor}">' in page
    assert submissions(page)
    if family == "match":
        assert 'id="live-recommendation"' in page  # Forehand's play reached the perspective.
    else:
        assert 'id="live-recommendation"' not in page
    assert post(browser, choice)[0] == 409
    assert post(browser, list(offered.values())[1])[0] == 409


@pytest.mark.parametrize("family", ["session", "cent", "match"])
def test_live_bidding_history_collapses_without_losing_correction_target(localized_server, family):
    browser = Browser(localized_server)
    markup = Hierarchy(opening(browser, family))
    bidding = markup.by_id("bidding")
    assert bidding["attrs"]["tabindex"] == "-1" and not markup.visible(bidding)
    details = bidding["parents"][-1]
    assert details["tag"] == "details" and "open" not in details["attrs"]
    assert any(node["attrs"].get("name") == "confirm_suffix"
               for node in markup.within("bidding", "input"))
    browser.page("/record-after")
    route = "/matches/current" if family == "match" else "/sessions/current"
    retrospective = Hierarchy(browser.page(route))
    assert retrospective.visible(retrospective.by_id("bidding"))


def test_final_session_redirect_checks_position_even_without_advice(localized_server, monkeypatch):
    browser = Browser(localized_server)
    first = submissions(opening(browser))["D8"]
    entered, release = Event(), Event()
    send = Handler._send_bytes

    def delayed(self, status, content, **kwargs):
        if status == 303 and not entered.is_set():
            entered.set()
            assert release.wait(20)
        return send(self, status, content, **kwargs)

    monkeypatch.setattr(Handler, "_send_bytes", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(post, browser, first)
        try:
            assert entered.wait(10)
            page = browser.page()
            follow(browser, post(browser, submissions(page)["D9"]))
        finally:
            release.set()
        status, headers, _ = pending.result(timeout=10)
        assert status == 409 and "location" not in headers


def test_same_actor_leads_again_but_old_submitter_is_stale(localized_server):
    browser = Browser(localized_server)
    page = opening(browser)
    for card in ("D8", "D9"):
        page = follow(browser, post(browser, submissions(page)[card]))
    stale = submissions(page)
    page = follow(browser, post(browser, stale["DK"]))
    assert "Clara" in page and "DQ" in submissions(page)
    active = localized_server.app_context.managed_stateful.active_session
    saved = active.path.read_bytes()
    assert post(browser, stale["DQ"])[0] == 409
    assert active.path.read_bytes() == saved


def test_session_unavailable_export_never_starts_calculation(localized_server, monkeypatch):
    from types import SimpleNamespace

    import skatmind.api.v1.session as api

    browser = Browser(localized_server)
    page = opening(browser)
    monkeypatch.setattr(api, "export_session_position_request", lambda *_:
                        SimpleNamespace(value=SimpleNamespace(status="unavailable")))
    page = follow(browser, browser.submit(Forms(page).find("/sessions/live-start")))
    active = localized_server.app_context.managed_stateful.active_session
    assert active.live.attempt and active.live.outcome is None and not active.live.card_running
    assert 'Analysis is running.' not in page and list(submissions(page)) == OPENING


@pytest.mark.parametrize("family", ["session", "match"])
def test_two_tabs_and_external_replacement(localized_server, family):
    browser = Browser(localized_server)
    page = opening(browser, family)
    route = "/sessions/current" if family == "session" else "/matches/current"
    first = submissions(page)
    second = submissions(browser.page(route))
    barrier = Barrier(2)

    def activate(choices):
        barrier.wait(timeout=10)
        return post(browser, next(iter(choices.values())))[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(activate, [first, second])) == [303, 409]
    choice = next(iter(submissions(browser.page(route)).values()))
    managed = localized_server.app_context.managed_stateful
    active = managed.active_session if family == "session" else managed.active_match
    before = active.path.read_bytes()
    replacement = active.path.with_suffix(".replacement")
    replacement.write_bytes(before)
    replacement.replace(active.path)
    assert post(browser, choice)[0] == 409 and active.path.read_bytes() == before


def test_duplicate_labels_use_game_seats_in_the_live_trick(localized_server):
    from dataclasses import replace

    from test_match_completion_navigation_web import completion_workspace, open_workspace

    from skatmind.match_workspace_operations import replace_match_workspace_definition_v1

    workspace = completion_workspace()
    definition = workspace.match_definition
    names = tuple(replace(p, player_label="Sam") for p in definition.participants)
    workspace = replace_match_workspace_definition_v1(workspace,
        replace(definition, participants=names), expected_revision=workspace.revision).workspace
    _, page = open_workspace(localized_server, workspace)
    panel = next(n for n in Hierarchy(page).nodes if n["attrs"].get("class") == "direct-capture")
    assert "Perspective: Sam — Forehand" in panel["text"]
    for seat in ("Forehand", "Middlehand", "Rearhand"):
        assert f"Sam — {seat}" in panel["text"]
