"""Verify the submitted native control, its saved source and its precise landing."""

import re
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import Mock

import pytest
from test_compact_card_entry_web import create_live
from test_frontend_language_switching import localized_server
from test_live_hand_preparation import post
from test_live_pickup_preparation import controls, pickup, submit
from test_match_declaration_drafts import NativePage
from test_match_recording_recovery_web import follow
from test_recording_task_focus import Hierarchy
from test_session_recorded_review_web import Browser, Forms

import skatmind.match_workspace_persistence as match_persistence
import skatmind.session_persistence as session_persistence
from skatmind.app_web.live_effort_preferences import recording_choices_path
from skatmind.app_web.server import SkatMindAppWebRequestHandlerV1 as Handler
from skatmind.app_web.whole_match_progress import file_identity
from skatmind.session_transitions import replay_session_state_v1

__all__ = ["localized_server"]
OPENING = "CJ SJ DJ CA C10 C9 C8 SK DA D8".split()
NULL_HAND = "CA CK CQ CJ C10 C9 C8 C7 SJ S10".split()


def opening(browser, family="session", *, contract="grand"):
    page = pickup(browser, family)
    page = follow(browser, post(browser, submit(controls(page, cards=["DJ", "D8"]), "save")))
    return follow(browser, post(browser, submit(controls(page, cards=["HQ", "D7"],
                                                         contract=[contract]), "save")))


def hand_opening(browser, cards, game_type, *, ouvert=False):
    form = create_live(browser)
    follow(browser, browser.submit(form, cards=cards))
    browser.command("set_declarer")
    browser.command("set_declaration", game_type=game_type, bid_value="18", hand_game="true",
                    ouvert=str(ouvert).lower())
    return browser.page()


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
        assert button["value"] not in choices
        choices[button["value"]] = route, fields
    return choices


@pytest.mark.parametrize(("game_type", "expected"), (
    ("clubs", "CJ SJ HJ DJ CA S10 SK HA H10 D7"),
    ("spades", "CJ SJ HJ DJ S10 SK CA HA H10 D7"),
    ("hearts", "CJ SJ HJ DJ HA H10 CA S10 SK D7"),
    ("diamonds", "CJ SJ HJ DJ D7 CA S10 SK HA H10"),
    ("grand", "CJ SJ HJ DJ CA S10 SK HA H10 D7"),
))
def test_suit_and_grand_group_available_trumps(localized_server, game_type, expected):
    browser = Browser(localized_server)
    cards = "D7 SJ HA CJ HJ DJ CA SK H10 S10".split()
    page = hand_opening(browser, cards, game_type)
    assert list(submissions(page)) == expected.split()


@pytest.mark.parametrize("hand", (False, True))
@pytest.mark.parametrize("ouvert", (False, True))
def test_null_keeps_jack_between_queen_and_ten(localized_server, hand, ouvert):
    browser = Browser(localized_server)
    if hand:
        page = hand_opening(browser, list(reversed(NULL_HAND)), "null", ouvert=ouvert)
        expected = NULL_HAND
    else:
        page = opening(browser, contract="null_ouvert" if ouvert else "null")
        expected = "CA CJ C10 C9 C8 SK SJ DA DJ D8".split()
    state = localized_server.app_context.managed_stateful.active_session.state
    declaration = replay_session_state_v1(state).declaration
    assert declaration.game_type == "null"
    assert (declaration.hand_game, declaration.ouvert) == (hand, ouvert)
    assert list(submissions(page)) == expected


def test_grand_next_lead_orders_remaining_nine(localized_server):
    browser = Browser(localized_server)
    page = opening(browser)
    for card in ("DA", "D9", "DK"):
        page = follow(browser, post(browser, submissions(page)[card]))
    assert list(submissions(page)) == "CJ SJ DJ CA C10 C9 C8 SK D8".split()


@pytest.mark.parametrize("family", ["session", "cent", "match"])
def test_native_play_source_and_help_independent_order(localized_server, family):
    browser = Browser(localized_server)
    page = opening(browser, family)
    offered = submissions(page)
    expected = (OPENING if family == "session" else
                "HJ CK CQ C7 SA S10 SQ S9 S8 S7 HA H10 HK H9 H8 H7 D10 DK DQ D9".split())
    assert list(offered) == expected
    base = "/matches" if family == "match" else "/sessions"
    page = follow(browser, browser.submit(Forms(page).find(base + "/live-start")))
    assert list(offered.items()) == list(submissions(page).items())
    if family == "session":
        result = localized_server.app_context.managed_stateful.active_session.live.outcome
        counts = {c.card: c.successes for c in result.candidates}
        assert result.settings.objective == "complete_settlement"
        assert result.completed_common_worlds == 25
        assert [counts[c] for c in ("D8", "CJ", "SJ")] == [23, 21, 21]
    # Lead a club from the bounded opponent choices, even when a Jack is listed first.
    choice = offered["CJ" if family == "session" else "CK"]
    response = post(browser, choice)
    page = follow(browser, response)
    anchor = response[1]["location"].split("#")[1]
    assert re.fullmatch("next-card-[a-f0-9]{64}", anchor)
    assert f'<h3 tabindex="-1" id="{anchor}">' in page
    assert submissions(page)
    if family == "match":
        assert list(submissions(page)) == ["CA", "C10", "C9", "C8"]
        assert 'id="live-recommendation"' in page  # Forehand's play reached the perspective.
    else:
        assert 'id="live-recommendation"' not in page
    assert post(browser, choice)[0] == 409
    assert post(browser, offered["SJ" if family == "session" else "HJ"])[0] == 409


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


@pytest.mark.parametrize("family", ["session", "cent", "match"])
@pytest.mark.parametrize("same_bytes", [True, False], ids=["identical", "different-valid"])
@pytest.mark.parametrize("propose", [False, True], ids=["play", "proposal"])
def test_native_action_rechecks_identity_at_save(
    localized_server, monkeypatch, family, same_bytes, propose,
):
    browser = Browser(localized_server)
    page = opening(browser, family)
    app = localized_server.app_context
    match = family == "match"
    active = app.managed_stateful.active_match if match else app.managed_stateful.active_session
    if match:
        # A real saved effort choice exercises the existing before-replace callback.
        actions = (("start", {}), ("effort", {"analysis_effort": "quick"}), ("stop", {}))
        for action, fields in actions:
            form = Forms(page).find("/matches/live-" + action)
            page = follow(browser, browser.submit(form, **fields))
        hook = Mock(wraps=active.capture.before_replace)
        monkeypatch.setattr(active.capture, "before_replace", hook)
        effort_path = recording_choices_path(active.path)
        old_effort = effort_path.read_bytes()

    previous_bytes = active.path.read_bytes()
    page = follow(browser, post(browser, next(iter(submissions(page).values()))))
    if match:
        assert active.capture.before_replace is hook
        hook.assert_called_once()
        assert effort_path.read_bytes() != old_effort
    receipts = list(app.managed_home.root.glob(".cent-member-*.receipt"))
    assert bool(receipts) == (family == "cent")
    sidecar_bytes = {p: p.read_bytes() for p in receipts}
    if match:
        sidecar_bytes[effort_path] = effort_path.read_bytes()
    before = active.workspace if match else active.document
    revision = before.revision if match else before.state.revision
    current_bytes = active.path.read_bytes()
    assert current_bytes != previous_bytes
    independent = active.path.with_suffix(".replacement")
    replacement_bytes = current_bytes if same_bytes else previous_bytes
    independent.write_bytes(replacement_bytes)
    persistence = match_persistence if match else session_persistence
    compare_content = persistence._pre_replace_existing_fingerprint
    replacements = []

    def replace_before_final_comparison(path):
        assert path == active.path
        independent.replace(path)
        replacements.append(file_identity(path))
        return compare_content(path)

    monkeypatch.setattr(persistence, "_pre_replace_existing_fingerprint",
                        replace_before_final_comparison)
    if propose:
        route = "/matches/api/v1/operation" if match else "/sessions/command"
        form = next(f for f in Forms(page).forms if f["action"] == route
                    and f["values"].get("observation_form") == "propose")
        response = browser.submit(form)
    else:
        response = post(browser, next(iter(submissions(page).values())))
    status, headers, body = response
    after_revision = active.workspace.revision if match else active.state.revision
    assert (status, after_revision) == (409, revision)
    assert "location" not in headers and b"data-operation-feedback " not in body
    assert active.operation_feedback.pending is None
    assert (active.workspace if match else active.document) is before
    assert replacements == [file_identity(active.path)]
    assert file_identity(active.path) != active.saved_file_identity
    assert active.path.read_bytes() == replacement_bytes
    assert all(p.read_bytes() == contents for p, contents in sidecar_bytes.items())
    if match:
        assert active.capture.before_replace is hook
        hook.assert_called_once()  # A rejected play must not enter the accepted-save callback.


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
