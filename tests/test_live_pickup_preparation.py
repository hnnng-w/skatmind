"""Exercise the successful controls of the post-pickup recorder, including external owners."""

import pytest
from test_auction_review_web import HAND
from test_frontend_language_switching import localized_server
from test_live_hand_preparation import post, winner
from test_match_declaration_drafts import NativePage
from test_match_recording_recovery_web import follow, operation_form
from test_recording_task_focus import Hierarchy
from test_session_recorded_review_web import Browser, Forms

from skatmind.session_transitions import replay_session_state_v1

__all__ = ["localized_server"]


def pickup(browser, family):
    page = winner(browser, family)
    form, = [f for f in Forms(page).forms if f["values"].get("pickup_form") == "pickup"]
    return follow(browser, browser.submit(form))


def controls(page, **edits):
    native = NativePage(page)
    for c in native.controls:
        if c.get("name") in edits and native.owner(c).get("id") == "pickup-editor":
            c.pop("checked", None)
            if c["value"] in edits[c["name"]]:
                c["checked"] = ""
    return native


def submit(native, prefix):
    button = next(c for c in native.controls if c.get("name") == "pickup_action"
                  and c["value"].startswith(prefix))
    return native.submission_for(button)


def chosen(native, name):
    return {c["value"] for c in native.controls if c.get("name") == name and "checked" in c
            and native.owner(c).get("id") == "pickup-editor"}


@pytest.mark.parametrize("family", ("session", "cent", "match"))
def test_recorded_pickup_through_explicit_joint_save(localized_server, family):
    browser = Browser(localized_server)
    page = pickup(browser, family)
    assert "Save Skat cards" in page and 'name="contract" value="grand"' not in page
    assert ("Unbid take" in page) == (family == "session")
    managed = localized_server.app_context.managed_stateful
    session = family != "match"
    active = managed.active_session if session else managed.active_match
    original = active.path.read_bytes()
    native = controls(page, cards=["DJ"])
    switch = submit(native, "language.de.")
    page = follow(browser, post(browser, switch))
    assert "Skatkarten speichern" in page and chosen(controls(page), "cards") == {"DJ"}
    assert active.path.read_bytes() == original
    response = post(browser, submit(controls(page), "save"))
    if session:
        page = follow(browser, response)
        assert replay_session_state_v1(active.state).known_skat == ("DJ",)
        page = follow(browser, post(browser, submit(controls(page, cards=["D8"]), "save")))
        assert sum(r.command.kind == "record_pickup" for r in active.state.command_log) == 1
    else:
        assert response[0] == 400 and active.path.read_bytes() == original
        native = controls(response[2].decode())
        assert chosen(native, "cards") == {"DJ"}
        page = follow(browser, post(browser, submit(native, "save"), cards=["DJ", "D8"]))
    native = controls(page)
    own = set(HAND) | {"DJ", "D8"}
    assert {c["value"] for c in native.controls if c.get("name") == "cards"
             and native.owner(c).get("id") == "pickup-editor"} == own
    contracts = [c["value"] for c in native.controls if c.get("name") == "contract"
                 and c.get("type") == "radio" and native.owner(c).get("id") == "pickup-editor"]
    assert contracts == ["clubs", "spades", "hearts", "diamonds", "grand", "null", "null_ouvert"]
    original = active.path.read_bytes()
    native = controls(page, cards=HAND[:1], contract=["hearts"])
    save = submit(native, "save")
    response = post(browser, save)
    assert response[0] == 400
    native = controls(response[2].decode())
    assert chosen(native, "cards") == set(HAND[:1]) and chosen(native, "contract") == {"hearts"}
    outside = next(c for c in ("S7", "H7", "D7", "DA") if c not in own)
    for invalid in ({"cards": [HAND[0]] * 2}, {"cards": [HAND[0], outside]},
                    {"cards": HAND[:3]}, {"card_two": "D8"}, {"contract": ["null", "grand"]}):
        response = post(browser, save, **invalid)
        assert response[0] == 400
        page = response[2].decode()
    assert active.path.read_bytes() == original
    page = follow(browser, post(browser, submit(controls(page, cards=HAND[:2],
        contract=["grand"]), "language.en.")))
    assert chosen(controls(page), "cards") == set(HAND[:2])
    assert chosen(controls(page), "contract") == {"grand"}
    save = submit(controls(page), "save")
    follow(browser, post(browser, save))
    assert post(browser, save)[0] == 409
    facts = (replay_session_state_v1(active.state) if session
             else active.workspace.slots[0].observed_game)
    assert facts.declaration.game_type == "grand" and not facts.declaration.hand_game
    assert set(facts.discarded_cards) == set(HAND[:2]) and not facts.plays


@pytest.mark.parametrize("session", (True, False))
def test_native_live_returns_adoption_and_late_delivery(localized_server, monkeypatch, session):
    from threading import Event

    from skatmind.app_web import match_live_advice, match_live_http, server, session_live_advice

    browser = Browser(localized_server)
    page = pickup(browser, "session" if session else "match")
    page = follow(browser, post(browser, submit(controls(page, cards=["DJ", "D8"]), "save")))
    managed = localized_server.app_context.managed_stateful
    active = managed.active_session if session else managed.active_match
    disk = active.path.read_bytes()
    entered, release, finished = Event(), Event(), Event()
    module = session_live_advice if session else match_live_advice
    transport = server if session else match_live_http
    run_name = "run_live_attempt" if session else "run_match_live"
    original, execute = module.compare_pickup, getattr(transport, run_name)
    calls = []

    def held(decision, *, cancelled):
        calls.append(decision)
        if len(calls) == 2:
            entered.set()
            assert release.wait(20)
        return original(decision, cancelled=cancelled)

    def run(*args):
        try:
            return execute(*args)
        finally:
            finished.set()

    monkeypatch.setattr(module, "compare_pickup", held)
    monkeypatch.setattr(transport, run_name, run)
    native = controls(page, cards=HAND[:1], contract=["hearts"])
    follow(browser, post(browser, submit(native, "start.")))
    assert finished.wait(15)
    route = "/sessions/current" if session else "/matches/position/1"
    page = browser.page(route)
    assert chosen(controls(page), "cards") == set(HAND[:1])
    assert chosen(controls(page), "contract") == {"hearts"}
    assert page.index("bid-recommendation") < page.index('id="pickup-editor"') < page.index(
        'class="bid-comparison"')
    recommendation = active.live.outcome.ranked[0].choice
    adoption = submit(controls(page), "adopt.")
    page = follow(browser, post(browser, adoption))
    assert chosen(controls(page), "cards") == set(recommendation.discards)
    assert chosen(controls(page), "contract") == {recommendation.contract}
    native = controls(page, cards=HAND[:2], contract=["null_ouvert"])
    page = follow(browser, post(browser, submit(native, "stop.")))
    assert post(browser, adoption)[0] == 409
    assert active.path.read_bytes() == disk and len(calls) == 1
    finished.clear()
    try:
        page = follow(browser, post(browser, submit(controls(page), "start.")))
        assert entered.wait(5)
        page = follow(browser, post(browser, submit(controls(page), "progress.")))
        save = submit(controls(page), "save")
        follow(browser, post(browser, save))
        assert post(browser, save)[0] == 409
    finally:
        release.set()
    assert finished.wait(10)
    facts = (replay_session_state_v1(active.state) if session
             else active.workspace.slots[0].observed_game)
    assert facts.declaration.game_type == "null" and facts.declaration.ouvert
    assert set(facts.discarded_cards) == set(HAND[:2]) and not facts.plays
    assert "bid-recommendation" not in browser.page(route) and len(calls) == 2


def test_selected_match_and_file_bindings(localized_server):
    browser = Browser(localized_server)
    page = pickup(browser, "match")
    save = submit(controls(page, cards=["DJ", "D8"]), "save")
    source = save[1]["selection"]
    active = localized_server.app_context.managed_stateful.active_match
    before = active.path.read_bytes()
    browser.page("/matches/position/2")
    response = browser.request("GET", "/matches/position/1", headers={"X-Pickup-Source": source})
    assert response[0] == 409
    assert active.selected_position == 2 and post(browser, save)[0] == 409
    page = browser.page("/matches/position/1")
    assert post(browser, save)[0] == 409 and active.path.read_bytes() == before
    save = submit(controls(page, cards=["DJ", "D8"]), "save")
    active.path.write_bytes(before + b"\n")
    assert post(browser, save)[0] == 409 and active.path.read_bytes() == before + b"\n"


def test_initialized_score_stays_with_its_game_through_winner_and_pickup(localized_server):
    browser = Browser(localized_server)
    page = winner(browser, "match")
    assert 'class="bid-score"' in page
    page = follow(browser, browser.submit(Forms(page).find("/matches/event-context/create")))
    for boundary in ('id="auction-help"', "data-pickup-panel"):
        assert page.count('id="event-context"') == 1 and 'class="bid-score"' not in page
        assert page.index('id="event-context"') < page.index(boundary)
        assert "0 points · 0 own losses · 36 games remaining" in page
        if boundary == 'id="auction-help"':
            form, = [f for f in Forms(page).forms if f["values"].get("pickup_form") == "pickup"]
            page = follow(browser, browser.submit(form))


_SCORE_WARNING = "The earlier scores disagree."
_INTERIM_METRIC = "Expected personal list pts/game (interim)"


def _assert_pickup_panel(page):
    nodes = Hierarchy(page).nodes
    panels = [node for node in nodes
              if node["tag"] == "section" and "data-pickup-panel" in node["attrs"]]
    assert len(panels) == 1, "Expected one pickup panel"
    panel = panels[0]
    descendants = [node for node in nodes if any(parent is panel for parent in node["parents"])]
    for token, expected in (("bid-score", _SCORE_WARNING), ("bid-recommendation", _INTERIM_METRIC)):
        texts = [node["text"] for node in descendants
                 if token in (node["attrs"].get("class") or "").split()]
        assert texts, f"Missing {token} in pickup panel"
        assert any(expected in text for text in texts), f"Missing text in {token}: {expected}"
    assert "1100" not in panel["text"], "Unexpected 1100 in pickup panel text"


_SCORE = f'<p class="header bid-score">{_SCORE_WARNING}</p>'
_RECOMMENDATION = f'<div class="bid-recommendation primary">{_INTERIM_METRIC}</div>'
_OTHER_METRIC = '<div class="bid-recommendation">Other metric</div>'
_TABLE = f'<table class="bid-comparison"><tr><th>{_INTERIM_METRIC}</th></tr></table>'
_PANEL = "<section data-pickup-panel>{}</section>"


@pytest.mark.parametrize(("inside", "outside"), (
    ('<form data-language-form="aaaabbbb"></form>', ""),
    ('<form data-language-form="aa1100bb"></form>', ""),
    ('<input type="hidden" value="1100">', ""),
    ("", "<p>1100</p>"),
), ids=("clean-id", "id-collision", "hidden-value", "outside-text"))
def test_pickup_panel_ignores_metadata_and_outside_text(inside, outside):
    _assert_pickup_panel(_PANEL.format(_SCORE + _RECOMMENDATION + inside) + outside)


@pytest.mark.parametrize(("page", "reason"), (
    (_PANEL.format(_SCORE + _RECOMMENDATION + "1100"), "Unexpected 1100"),
    (_PANEL.format(_SCORE + _RECOMMENDATION + "<section></section>1100"), "Unexpected 1100"),
    (_PANEL.format(_SCORE + _RECOMMENDATION + "<section>11&#48;0</section>"), "Unexpected 1100"),
    (_PANEL.format(_SCORE + _OTHER_METRIC + _TABLE), "Missing text in bid-recommendation"),
    (_PANEL.format(_SCORE + _OTHER_METRIC) + _RECOMMENDATION, "Missing text in bid-recommendation"),
    (_SCORE + _RECOMMENDATION, "Expected one pickup panel"),
    (_PANEL.format(_SCORE + _RECOMMENDATION) * 2, "Expected one pickup panel"),
    (_PANEL.format('<p class="bid-score">Unknown</p>' + _RECOMMENDATION) + _SCORE,
     "Missing text in bid-score"),
    (_PANEL.format(_SCORE + _TABLE), "Missing bid-recommendation"),
), ids=("panel-text", "after-section", "decoded-in-section", "table-only", "elsewhere-only",
        "no-panel", "duplicate-panel", "no-score-warning", "no-recommendation"))
def test_pickup_panel_rejects_invalid_content(page, reason):
    with pytest.raises(AssertionError, match=f"^{reason}"):
        _assert_pickup_panel(page)


def test_known_match_skat_still_requires_actual_pickup(localized_server, monkeypatch):
    browser = Browser(localized_server)
    page = winner(browser, "match")
    page = follow(browser, browser.submit(operation_form(page, "set_original_skat"),
                                          cards=["DJ", "D8"]))
    active = localized_server.app_context.managed_stateful.active_match
    assert not active.workspace.slots[0].picked_up and "data-pickup-panel" not in page
    monkeypatch.setattr("skatmind.app_web.task_first_match_rendering.match_bidding_score",
                        lambda *args: (None, "conflict"))
    form, = [f for f in Forms(page).forms if f["values"].get("pickup_form") == "pickup"]
    page = follow(browser, browser.submit(form))
    assert 'value="discards"' in page and 'value="skat_cards"' not in page
    # The score warning belongs to the header; the current game's comparison remains eligible.
    page = follow(browser, browser.submit(Forms(page).find("/matches/live-start")))
    _assert_pickup_panel(page)


def test_native_cent_effort_and_editor_ownership(localized_server):
    browser = Browser(localized_server)
    page = pickup(browser, "cent")
    active = localized_server.app_context.managed_stateful.active_session
    disk = active.path.read_bytes()
    native = controls(page, cards=["DJ"])
    owner_buttons = [c for c in native.controls if c["tag"] == "button" and
                     native.owner(c) and native.owner(c).get("id") == "pickup-editor"]
    assert owner_buttons[0]["value"] == "preview"
    page = follow(browser, post(browser, submit(native, "start.")))
    assert active.live.attempt is None and active.live.effort == "quick"
    page = follow(browser, post(browser, submit(controls(page), "effort."),
                                analysis_effort="more_time"))
    assert active.live.attempt is None and active.live.effort == "more_time"
    assert chosen(controls(page), "cards") == {"DJ"} and active.path.read_bytes() == disk
    save = submit(controls(page), "save")
    browser.page("/record-after")
    assert post(browser, save)[0] == 409 and active.path.read_bytes() == disk


@pytest.mark.parametrize("provider_fees", (False, True))
def test_cent_comparison_requires_net_for_adoption(provider_fees):
    from test_pickup_comparison import decision

    from skatmind.app_web.pickup_rendering import _live_result
    from skatmind.live_cent import LiveCentTerms
    from skatmind.pickup_comparison import compare_pickup

    result = compare_pickup(decision(objective="personal_net",
                            cent=LiveCentTerms(("B", "C", "A"), "1", provider_fees)))
    header, comparison = _live_result("en", result, "a" * 32)
    if provider_fees:
        assert "Personal net (mean EUR)" in header and "Personal net (mean EUR)" in comparison
        assert "Use as draft" in header and len(result.ranked) > 1
    else:
        assert "Personal net unavailable" in header and "Use as draft" not in header
        assert not comparison and not result.ranked
