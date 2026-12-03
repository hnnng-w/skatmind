"""Use the delivered forms, including the native external submitters."""

from threading import Event

import pytest
from test_accounting_web import open_form, result, start
from test_auction_review_web import HAND
from test_bidding_capture_web import direct_choices
from test_direct_match_evidence import started
from test_frontend_language_switching import localized_server
from test_match_declaration_drafts import NativePage
from test_match_recording_recovery_web import follow, operation_form
from test_session_direct_card_start_web import create
from test_session_recorded_review_web import Browser, Forms

from skatmind.session_transitions import replay_session_state_v1

__all__ = ["localized_server"]


def action(page, prefix):
    native = NativePage(page)
    button = next(c for c in native.controls if c.get("name") == "hand_action"
                  and c["value"].startswith(prefix))
    assert "formnovalidate" in button
    return native.submission_for(button)


def post(browser, submission, **edits):
    route, values = submission
    return browser.request("POST", route, values | edits)


def winner(browser, family, *, full=True):
    browser.page("/live-play")
    if family == "cent":
        page = result(browser, start(browser), 1)
        page = follow(browser, browser.submit(open_form(page, 2)))
        choices = ("18", "pass", "20", "pass")
    else:
        page = started(browser) if family == "match" else create(browser, seat="forehand")
        choices = ("18", "pass", "pass") if family == "match" else ("pass", "pass", "take")
    if full:
        form = (operation_form(page, "set_perspective_hand") if family == "match" else
                Forms(page).find("/sessions/cards"))
        page = follow(browser, browser.submit(form, cards=HAND))
    for choice in choices:
        response = browser.submit(direct_choices(page)[choice])
        page = follow(browser, response)
    assert response[1]["location"].endswith("#auction-help")
    assert 'class="hand-paths"' in page and 'id="prepare-game"' not in page
    if family == "match":
        assert page.index('id="auction-help"') < page.index('id="match-original-ten"')
    return page


@pytest.mark.parametrize("family", ("session", "cent", "match"))
def test_native_winner_draft_and_validated_save(localized_server, family):
    browser = Browser(localized_server)
    page = winner(browser, family)
    managed = localized_server.app_context.managed_stateful
    active = managed.active_match if family == "match" else managed.active_session
    before = active.path.read_bytes()
    assert ("Unbid take" in page) == (family == "session")
    draft = follow(browser, post(browser, action(page, "open")))
    assert draft.count('type="radio" name="game_type"') == 6
    stale = action(draft, "back")
    page = follow(browser, post(browser, stale, matadors="-"))
    draft = follow(browser, post(browser, action(page, "open")))
    assert NativePage(draft).field("matadors")["value"] == "-"
    assert post(browser, stale)[0] == 409
    # No selected game: language must work despite native `required` on the radios.
    switch = action(draft, "language.de.")
    draft = follow(browser, post(browser, switch, ouvert="true", matadors=""))
    assert '<html lang="de">' in draft and 'name="ouvert" value="true" checked' in draft
    assert before == active.path.read_bytes()
    owner = NativePage(draft)
    form_id = "match-recording-input" if family == "match" else "session-hand-declaration"
    save_button = next(c for c in owner.controls if c["tag"] == "button" and
                       c["parent"] and c["parent"].get("id") == form_id)
    save = owner.submission_for(save_button)
    assert save[0] == ("/matches/recording-input" if family == "match" else "/sessions/command")
    rejected = post(browser, save, game_type="grand")
    assert rejected[0] == 400 and b'data-open-hand' in rejected[2]
    assert before == active.path.read_bytes()
    completed = follow(browser, post(browser, save, game_type="grand", schneider_announced="true",
                                     schwarz_announced="true"))
    assert 'class="accepted-declaration"' in completed and 'data-hand-owner' not in completed
    facts = (active.workspace.slots[0].observed_game if family == "match"
             else replay_session_state_v1(active.state))
    assert not facts.plays
    declaration = facts.declaration
    assert declaration.hand_game and declaration.ouvert and declaration.schwarz_announced
    assert declaration.schneider_announced and declaration.game_type == "grand"
    assert declaration.bid_value == (20 if family == "cent" else 18)
    assert post(browser, save)[0] == 409


@pytest.mark.parametrize("family", ("match", "session"))
def test_winner_without_original_ten_can_save_pickup(localized_server, family):
    browser = Browser(localized_server)
    page = winner(browser, family, full=False)
    assert "original ten are needed" in page
    form, = [f for f in Forms(page).forms if f["values"].get("pickup_form") == "pickup"]
    assert "card_one" not in form["values"]
    page = follow(browser, browser.submit(form))
    assert 'data-hand-owner' not in page and 'id="prepare-game"' in page
    managed = localized_server.app_context.managed_stateful
    if family == "match":
        slot = managed.active_match.workspace.slots[0]
        assert slot.picked_up and not slot.observed_game.plays
        assert slot.observed_game.original_skat is slot.observed_game.declaration is None
    else:
        facts = replay_session_state_v1(managed.active_session.state)
        assert facts.picked_up and not facts.known_skat
        assert not facts.plays and not facts.declaration


def test_native_progress_stop_and_adoption_after_restart(localized_server, monkeypatch):
    from skatmind.app_web import server, session_live_advice

    browser = Browser(localized_server)
    page = winner(browser, "session")
    active = localized_server.app_context.managed_stateful.active_session
    before = active.path.read_bytes()
    draft = follow(browser, post(browser, action(page, "open")))
    entered, release, finished = Event(), Event(), Event()
    compare, run = session_live_advice.compare_auction, server.run_live_attempt

    def held(decision, *, cancelled):
        entered.set()
        assert release.wait(20)
        return compare(decision, cancelled=cancelled)

    def delivered(*args):
        try:
            return run(*args)
        finally:
            finished.set()

    monkeypatch.setattr(session_live_advice, "compare_auction", held)
    monkeypatch.setattr(server, "run_live_attempt", delivered)
    try:
        running = follow(browser, post(browser, action(draft, "start.")))
        assert entered.wait(5)
        running = follow(browser, post(browser, action(running, "progress"), matadors="-"))
        assert NativePage(running).field("matadors")["value"] == "-"
        stop = action(running, "stop.")
        stopped = follow(browser, post(browser, stop))
        assert post(browser, stop, matadors="3")[0] == 409
    finally:
        release.set()
    assert finished.wait(5)
    assert "data-auction-working" not in stopped and not active.live.outcome
    assert NativePage(stopped).field("matadors")["value"] == "-"
    finished.clear()
    assert post(browser, action(stopped, "start."))[0] == 303 and finished.wait(15)
    page = browser.page()
    assert "Expected signed settlement" in page
    adopt = next(c["value"] for c in NativePage(page).controls
                 if c.get("name") == "hand_action" and c["value"].endswith(".null.ouvert"))
    adopted = follow(browser, post(browser, action(page, adopt)))
    native = NativePage(adopted)
    assert [c["value"] for c in native.controls if c.get("name") == "game_type"
            and c.get("type") == "radio" and "checked" in c] == ["null"]
    assert "checked" in native.field("ouvert")
    assert all("checked" not in native.field(k)
               for k in ("schneider_announced", "schwarz_announced"))
    stale = action(adopted, adopt)
    page = follow(browser, post(browser, action(adopted, "stop.")))
    assert post(browser, stale)[0] == 409 and active.path.read_bytes() == before
    save = Forms(page).find("/sessions/command", kind="set_declaration")
    follow(browser, browser.submit(save))
    facts = replay_session_state_v1(active.state)
    assert facts.declaration.game_type == "null" and facts.declaration.ouvert
    assert facts.declaration.hand_game and not facts.plays


def test_match_evidence_successor_keeps_only_the_draft(localized_server):
    browser = Browser(localized_server)
    page = winner(browser, "match", full=False)
    page = follow(browser, post(browser, action(page, "open")))
    native = NativePage(page)
    native.choose("perspective_hand", HAND)
    stale = action(page, "back")
    route, fields = native.submission("perspective_hand_selected")
    returned = browser.request("POST", route, fields | {"game_type": "hearts", "ouvert": "true"})
    assert not any(card in returned[1]["location"] for card in HAND)
    page = follow(browser, returned)
    assert "data-open-hand" in page and post(browser, stale)[0] == 409
    controls = NativePage(page)
    assert [c["value"] for c in controls.controls if c.get("name") == "game_type"
            and "checked" in c] == ["hearts"]
    assert "checked" in controls.field("ouvert")
    active = localized_server.app_context.managed_stateful.active_match
    slot = active.workspace.slots[0]
    assert set(slot.observed_game.perspective_initial_hand) == set(HAND)
    assert slot.before_pickup_hand is slot.observed_game.declaration is None
    assert not slot.picked_up and not slot.observed_game.plays
    pickup = follow(browser, post(browser, action(page, "back")))
    form, = [f for f in Forms(pickup).forms if f["values"].get("pickup_form") == "pickup"]
    follow(browser, browser.submit(form))
    slot = active.workspace.slots[0]
    assert slot.picked_up and set(slot.before_pickup_hand) == set(HAND)
    assert slot.observed_game.original_skat is None and not slot.observed_game.plays


def test_partial_session_hand_keeps_the_winner_and_card_entry(localized_server):
    browser = Browser(localized_server)
    page = winner(browser, "session", full=False)
    cards = Forms(page).find("/sessions/cards")
    page = follow(browser, browser.submit(cards, cards=HAND[:3]))
    assert page.index('id="auction-help"') < page.index('action="/sessions/cards"')
    assert "original ten are needed" in page and Forms(page).find("/sessions/cards")
    page = follow(browser, post(browser, action(page, "open")))
    owner = NativePage(page)
    assert any("disabled" in c for c in owner.controls if c["tag"] == "button" and c["parent"]
               and c["parent"].get("id") == "session-hand-declaration")
    active = localized_server.app_context.managed_stateful.active_session
    facts = replay_session_state_v1(active.state)
    assert len(facts.initial_hand_for(facts.local_player_id) or ()) == 3
    assert not facts.declaration and not facts.picked_up and not facts.plays


@pytest.mark.parametrize(("provider_fees", "basis"), ((True, "net"), (False, "gross")))
def test_cent_hand_comparison_labels_the_basis_and_every_equal_choice(monkeypatch,
                                                                     provider_fees, basis):
    from test_auction_comparison import original

    from skatmind import auction_comparison
    from skatmind.app_web.auction_rendering import _live_hand_result, action_name
    from skatmind.app_web.stateful_localization import text
    from skatmind.bidding import BidAction
    from skatmind.live_cent import LiveCentTerms
    from skatmind.tournament_money_valuation import ListGame

    decision = original(actor="C", objective="personal_net", phase="before_pickup",
        cent=LiveCentTerms(("C", "A", "B"), "1", provider_fees),
        terms_identity=("round", 2, "c" * 64, 2),
        prefix=(BidAction("B", "bid", 18), BidAction("A", "pass"),
                BidAction("C", "bid", 20), BidAction("B", "pass")))
    monkeypatch.setattr(auction_comparison, "_common_deal", lambda *args:
                        dict.fromkeys(decision.actions, ListGame("C", 48)))
    result = auction_comparison.compare_auction(decision)
    summary, details = _live_hand_result("en", result, "session-hand-declaration", "a" * 32)
    assert result.money_basis == basis
    assert len(result.best) == len(decision.actions) and "4/4 common deals" in summary
    assert text("en", "bidding." + basis) in summary and "Expected signed" not in details
    assert all(action_name("en", key) in summary for key in result.best)
    assert all(text("en", "accounting." + gap) in summary for gap in result.net_gaps)
