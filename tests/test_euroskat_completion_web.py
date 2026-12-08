"""Observed actions use the emitted recording forms and ordinary guarded writers."""

import pytest
from test_accounting_web import open_form, start
from test_compact_card_entry_web import create_live
from test_direct_live_card_capture_web import hand_opening, opening, submissions
from test_direct_match_evidence import started
from test_event_context_web import native_submit
from test_frontend_language_switching import localized_server
from test_historical_game import build_historical_input
from test_live_hand_preparation import post
from test_match_declaration_drafts import NativePage
from test_match_recording_recovery_web import declarer_choice, entry_action, follow, operation_form
from test_null_recording_end_web import record_null_prefix
from test_recording_task_focus import Hierarchy
from test_session_recorded_review_web import Browser, Forms, record_live_game

from skatmind.accounting_store import load_accounting
from skatmind.app_web.completion_rendering import table_names
from skatmind.app_web.recorded_trick_progress import RecordedPlayer
from skatmind.app_web.stateful_localization import card_name
from skatmind.auction_money import recorded_table_score
from skatmind.event_context_sources import build_recording_facts_v1
from skatmind.match_decision_review_preparation import build_match_decision_review_preparation_v1
from skatmind.match_workspace_persistence import load_match_workspace_file_v1
from skatmind.session_transitions import replay_session_state_v1

__all__ = ["localized_server"]
HAND = "CA C10 CK CQ CJ C9 C8 C7 SJ S10".split()
MATCH_EXPOSED = "CJ SJ HJ CA C10 CK CQ HA H10".split()


def test_seat_disambiguation_handles_a_name_that_already_contains_a_seat():
    players = (RecordedPlayer("a", "Alex T", "forehand", 1),
               RecordedPlayer("b", "Alex  T", "middlehand", 2),
               RecordedPlayer("c", "Alex T — Forehand", "rearhand", 3))
    labels = table_names("en", players)
    assert labels == {"a": "Alex T — Forehand", "b": "Alex  T — Middlehand",
                      "c": "Alex T — Forehand — Rearhand"}


def observation(page, action):
    native = NativePage(page)
    marker = next(
        c for c in native.controls if c.get("name") == "observation_form" and c["value"] == action
    )
    button = next(
        c
        for c in native.controls
        if c["tag"] == "button" and native.owner(c) is native.owner(marker)
    )
    return native.submission_for(button)


def defender_game(browser, family, *, contract="hearts", bid="18", **declaration):
    if family == "match":
        page = started(browser)
        return follow(
            browser,
            browser.submit(
                operation_form(page, "set_declaration"),
                declarer_player_id=declarer_choice(page, "Clara"),
                game_type=contract,
                bid_value=bid,
                **declaration,
            ),
        )
    form = (
        Forms(start(browser)).find("/sessions/cards") if family == "cent" else create_live(browser)
    )
    follow(browser, browser.submit(form, cards=HAND))
    active = browser.server.app_context.managed_stateful.active_session
    actor = next(
        p.player_id for p in active.state.players if p.player_id != active.state.local_player_id
    )
    browser.command("set_declarer", player_id=actor)
    browser.command("set_declaration", game_type=contract, bid_value=bid, **declaration)
    return browser.page()


def cent_winning_prefix(browser):
    source = build_historical_input("grand", True, "player-a")
    page = start(browser, perspective_seat="forehand")
    follow(
        browser,
        browser.submit(
            Forms(page).find("/sessions/cards"), cards=source["players"][0]["initial_hand"]
        ),
    )
    browser.command("set_declarer")
    browser.command("set_declaration", game_type="grand", hand_game="true", bid_value="24")
    for trick in source["tricks"][:8]:
        for play in trick["plays"]:
            browser.command("record_play", card=play["card"])
    return browser.page()


def match_exposure_prefix(browser):
    page = started(browser)
    native = NativePage(page)
    native.choose("perspective_hand", "DK D10 DQ D9 D8 H7 H8 S7 S8 S9".split())
    page = follow(browser, native.submit(browser, "perspective_hand_selected"))
    page = follow(
        browser,
        browser.submit(
            operation_form(page, "set_declaration"),
            declarer_player_id=declarer_choice(page, "Clara"),
            game_type="hearts",
            bid_value="18",
        ),
    )
    for card in ("DA", "DK", "DJ"):
        page = follow(browser, post(browser, submissions(page)[card]))
    return page


@pytest.mark.parametrize("family", ["session", "cent", "match"])
@pytest.mark.parametrize("help_on", [False, True])
def test_unanswered_offer_survives_trick_without_blocking_a_new_offer(
    localized_server, family, help_on
):
    browser = Browser(localized_server)
    page = defender_game(browser, family)
    match = family == "match"
    managed = localized_server.app_context.managed_stateful
    active = managed.active_match if match else managed.active_session
    if help_on:
        page = follow(
            browser,
            browser.submit(
                Forms(page).find("/matches/live-start" if match else "/sessions/live-start")
            ),
        )
    offered = observation(page, "propose")
    page = follow(browser, post(browser, offered))
    tree = Hierarchy(page)
    landing = tree.by_id("observed-completion")
    assert landing["tag"] == "h3" and landing["attrs"]["tabindex"] == "-1"
    assert "Gift proposed by " in page and submissions(page)
    assert "You can continue recording cards." not in page
    assert "autofocus" not in page[page.index('class="completion-panel"'):].split("</section>")[0]
    responder = observation(page, "accept")[1]["player_id"]
    assert observation(page, "decline")[1]["player_id"] == responder != offered[1]["player_id"]
    assert post(browser, offered)[0] == 409
    old = observation(page, "accept")
    assert post(browser, old, player_id=offered[1]["player_id"])[0] == 400
    played = []
    for _ in range(4):
        card, form = next(iter(submissions(page).items()))
        played.append(card)
        page = follow(browser, post(browser, form))

    def facts():
        return (
            active.workspace.slots[0].observed_game
            if match
            else replay_session_state_v1(active.state)
        )

    source = facts()
    assert (active.live.effort is not None) == help_on
    assert [e.action for e in source.observations] == ["propose"]
    assert [p.card if match else p[1] for p in source.plays] == played
    assert "No response was recorded" in page and "You can continue recording cards" not in page
    before = active.path.read_bytes()
    fresh = observation(page, "propose")
    assert post(browser, old)[0] == 409
    assert post(browser, old, selection=fresh[1]["selection"], play_count="4")[0] == 400
    assert active.path.read_bytes() == before
    page = follow(browser, post(browser, fresh))
    response = observation(page, "accept")
    assert post(browser, response, proposal=old[1]["proposal"])[0] == 400
    page = follow(browser, post(browser, response))
    assert submissions(page) == {} and "Defender gift accepted" in page
    assert "9 tricks gifted to the declarer" in page
    assert "Playable cards awarded: 27." in page and "in the unfinished trick: 1." in page
    assert [(e.action, e.play_count, e.proposal) for e in facts().observations] == [
        ("propose", 0, None),
        ("propose", 4, None),
        ("accept", 4, 2),
    ]
    doc = load_match_workspace_file_v1(active.path).document if match else active.document
    assert build_recording_facts_v1(doc, through_position=1).outcomes[0].status in (
        "settled",
        "unsettled",
    )


@pytest.mark.parametrize("expose", [True, False])
def test_decline_and_gift_preserve_public_hand(localized_server, expose):
    browser = Browser(localized_server)
    page = opening(browser)
    if expose:
        page = follow(browser, post(browser, observation(page, "expose")))
    page = follow(browser, post(browser, observation(page, "propose")))
    page = follow(browser, post(browser, observation(page, "decline")))
    assert "declined after 0 cards" in page
    page = follow(browser, post(browser, submissions(page)["CJ"]))
    active = localized_server.app_context.managed_stateful.active_session
    source = replay_session_state_v1(active.state)
    hand = source.public_hand_for(source.declarer_player_id)
    assert (len(hand) == 9 and "CJ" not in hand) if expose else hand is None
    page = follow(browser, post(browser, observation(page, "propose")))
    page = follow(browser, post(browser, observation(page, "accept")))
    assert Hierarchy(page).by_id("observed-completion")["text"] == "Declarer wins"


@pytest.mark.parametrize("hand", [True, False])
@pytest.mark.parametrize("ouvert", [True, False])
@pytest.mark.parametrize("give", [True, False])
def test_null_gifts_have_an_observed_outcome_without_allocation(
    localized_server, hand, ouvert, give
):
    browser = Browser(localized_server)
    page = (
        hand_opening(browser, HAND, "null", ouvert=ouvert)
        if hand
        else opening(browser, contract="null_ouvert" if ouvert else "null")
    )
    if not give:
        page = follow(browser, post(browser, observation(page, "propose")))
    page = follow(browser, post(browser, observation(page, "give" if give else "accept")))
    assert ("Defenders win" if give else "Declarer wins") in page
    assert "Playable cards awarded:" not in page
    active = localized_server.app_context.managed_stateful.active_session
    (fact,) = build_recording_facts_v1(active.document).outcomes
    value = {(False, False): 23, (True, False): 35, (False, True): 46, (True, True): 59}[
        hand, ouvert
    ]
    assert fact.settlement_score == (-2 if give else 1) * value
    tree = Hierarchy(page)
    outcome, = [n for n in tree.nodes if n["attrs"].get("class") == "completion-outcome"]
    assert f"{fact.settlement_score:+d} Game value" in outcome["text"]
    assert "Recorded: 0 cards · 0 tricks" in outcome["text"]
    assert tree.by_id("observed-completion")["tag"] == "h2"
    assert not tree.within("session-recording", "a")
    inspection, = [n for n in tree.nodes if n["tag"] == "a"
                   and n["text"] == "Inspect recorded decisions"]
    assert not tree.visible(inspection)
    if inspection["attrs"]["href"] == "#recorded-decisions":
        assert not tree.visible(tree.by_id("recorded-decisions"))
    else:
        assert inspection["attrs"]["href"] == "/sessions/decisions"
    if hand:
        assert 'id="session-discards"' not in page


def test_ouvert_defender_can_offer_before_declarer_hand_is_known(localized_server):
    browser = Browser(localized_server)
    page = defender_game(browser, "session", contract="null", ouvert="true", hand_game="true")
    page = follow(browser, post(browser, observation(page, "propose")))
    follow(browser, post(browser, observation(page, "accept")))
    active = localized_server.app_context.managed_stateful.active_session
    facts = replay_session_state_v1(active.state)
    assert not facts.exact_public_hands and not facts.plays
    assert [event.action for event in facts.observations] == ["propose", "accept"]
    assert build_recording_facts_v1(active.document).outcomes[0].settlement_score == 59


def test_observed_null_win_and_pending_overbid_settlement_from_defender_seat(localized_server):
    browser = Browser(localized_server)
    page = defender_game(browser, "session", contract="null", hand_game="true", bid="36")
    page = follow(browser, post(browser, observation(page, "propose")))
    page = follow(browser, post(browser, observation(page, "accept")))
    outcome, = [n for n in Hierarchy(page).nodes if n["attrs"].get("class") == "completion-outcome"]
    assert "Declarer wins" in outcome["text"]
    assert "Overbid: scored as a declarer loss" in outcome["text"]
    assert "Settlement pending: overbid Null settlement value" in outcome["text"]
    assert "Game value" not in outcome["text"]


def test_cent_already_won_then_supplement_hand_skat(localized_server):
    browser = Browser(localized_server)
    page = cent_winning_prefix(browser)
    page = follow(browser, post(browser, observation(page, "give")))
    assert "Declarer wins" in page and "Playable cards awarded: 6." in page
    tree = Hierarchy(page)
    assert tree.by_id("observed-completion")["text"] == "Declarer wins"
    assert "2 tricks gifted to the defenders" in page
    assert "Recorded: 24 cards · 8 tricks" in page and "in the unfinished trick" not in page
    assert [(a["text"], a["attrs"]["href"], a["attrs"]["class"])
            for a in tree.within("session-recording", "a")] == [
        ("Go to Cent round", "#accounting", "button-link"),
        ("Open analysis", "#recorded-decisions", "button-link secondary")]
    active = localized_server.app_context.managed_stateful.active_session
    before = active.path.read_bytes()
    pair = observation(page, "original_skat")
    assert post(browser, pair, cards=["CA", "D7"])[0] == 400
    assert active.path.read_bytes() == before
    page = follow(browser, post(browser, pair, cards=["D8", "D7"]))
    assert "66" in page and 'value="final_discards"' not in page
    (fact,) = build_recording_facts_v1(active.document).outcomes
    assert fact.status == "settled" and fact.settlement_score == 72
    app = localized_server.app_context
    saved = active.path.read_bytes()
    follow(browser, native_submit(browser, open_form(page, 2)))
    row, = load_accounting(app.managed_home.root).round_heads
    assert row.game(1)[0::2] == ("settled", "derived")
    assert len(row.context.bindings) == 2 and row.game(2)[0] == "unfinished"
    assert active.path.read_bytes() == saved and app.managed_stateful.active_session is not active


def test_match_exposure_then_gift_and_late_overlapping_pairs(localized_server):
    browser = Browser(localized_server)
    page = match_exposure_prefix(browser)
    page = follow(browser, browser.submit(operation_form(page, "update_match_metadata"),
        player_1_label="Alex", player_2_label="Alex", player_3_label="Clara Winterfeld-Sommer"))
    active = localized_server.app_context.managed_stateful.active_match
    before = active.path.read_bytes()
    tree = Hierarchy(page)
    groups, = [n for n in tree.nodes if n["attrs"].get("class") == "completion-rows"]
    rows = [n for n in tree.nodes if n["parents"] and n["parents"][-1] is groups]
    exposure, proposals, gift = rows
    assert "Alex — Rearhand exposes their hand" in exposure["text"]
    assert "Alex — Forehand proposes a gift" in proposals["text"]
    assert "Clara Winterfeld-Sommer proposes a gift" in proposals["text"]
    assert "Alex — Rearhand gives away the remainder" in gift["text"]
    assert "Select both cards." not in page
    assert 'class="observed-cards"' not in page
    assert page.index('class="direct-cards"') < page.index('class="completion-rows"')
    assert page.index('class="completion-rows"') < page.index('class="capture-links"')
    expose = observation(page, "expose")
    status, _, error = post(browser, expose, cards=MATCH_EXPOSED[:3])
    assert status == 400 and active.path.read_bytes() == before
    restored = observation(error.decode(), "expose")
    assert set(restored[1]["cards"]) == set(MATCH_EXPOSED[:3])
    tree = Hierarchy(error.decode())
    checked = [n for n in tree.nodes
               if n["attrs"].get("name") == "cards" and "checked" in n["attrs"]]
    assert checked and all(tree.visible(n) for n in checked)
    page = follow(browser, post(browser, expose, cards=MATCH_EXPOSED))
    page = follow(browser, post(browser, submissions(page)["CA"]))
    page = follow(browser, post(browser, observation(page, "propose")))
    assert "Gift proposed by Alex — Forehand" in page
    assert "Clara Winterfeld-Sommer accepts · End game" in page
    assert "Clara Winterfeld-Sommer declines" in page
    assert "No response recorded from" not in page
    tree = Hierarchy(page)
    exposed, = [n for n in tree.nodes if n["attrs"].get("class") == "observed-cards"]
    symbols = [n for n in tree.nodes if any(p is exposed for p in n["parents"])]
    labels = [n["attrs"]["aria-label"] for n in symbols if n["attrs"].get("role") == "img"]
    assert set(labels) == {card_name("en", c) for c in set(MATCH_EXPOSED) - {"CA"}}
    assert all(n["tag"] == "span" and "tabindex" not in n["attrs"] for n in symbols)
    assert all(n["tag"] != "form" or not any(p["tag"] == "form" for p in n["parents"])
               for n in tree.nodes)
    page = follow(browser, post(browser, observation(page, "accept")))
    assert 'href="/matches/position/2#match-recording"' in page
    tree = Hierarchy(page)
    assert [p["text"] for p in tree.within("match-evidence", "p")
            if p["attrs"].get("class") == "compact-guidance"] == [
        "Select both cards.", "Select both cards."]

    def snapshots():
        return build_match_decision_review_preparation_v1(
            active.workspace, match_position=1
        ).to_dict()

    old = snapshots()
    for name, pair in (("original_skat", ["DJ", "D7"]), ("discarded_cards", ["D7", "C7"])):
        native = NativePage(page)
        native.choose(name, pair)
        page = follow(browser, native.submit(browser, name + "_selected"))
    game = load_match_workspace_file_v1(active.path).document.workspace.slots[0].observed_game
    assert set(game.original_skat) == {"DJ", "D7"}
    assert set(game.discarded_cards) == {"D7", "C7"}
    assert [e.action for e in game.observations] == [
        "expose",
        "propose",
        "accept",
        "original_skat",
        "final_discards",
    ]
    # A reordered repeat is still the same evidence, including its original cutoff.
    saved = active.path.read_bytes()
    repeat = NativePage(page).submission("original_skat_selected")
    page = follow(browser, post(browser, repeat, evidence_original_skat=["D7", "DJ"]))
    assert active.path.read_bytes() == saved
    assert game.exposed_hand_at(2) is None
    assert set(game.exposed_hand_at(4)) == set(MATCH_EXPOSED) - {"CA"}
    assert snapshots() == old
    document = load_match_workspace_file_v1(active.path).document
    (outcome,) = build_recording_facts_v1(document, through_position=1).outcomes
    assert outcome.status == "settled" and outcome.settlement_score == 90
    # The perspective defender has no points or losses in this declarer win.
    assert recorded_table_score(active.workspace, 2) == (0, 0, 35)
    saved = active.path.read_bytes()
    assert browser.page("/matches/position/2") and active.selected_position == 2
    assert active.path.read_bytes() == saved
    page = browser.page("/matches/position/1")
    native = NativePage(page)
    native.choose("discarded_cards", [])
    page = follow(browser, native.submit(browser, "discarded_cards_selected"))
    changed = active.workspace.slots[0].observed_game
    assert changed.discarded_cards is None and changed.original_skat == game.original_skat
    assert changed.observations == game.observations[:-1] and snapshots() == old
    before_rewind = active.path.read_bytes()
    page = follow(browser, browser.submit(entry_action(page, 4, rewind=True)))
    assert active.path.read_bytes() == before_rewind
    follow(browser, browser.submit(Forms(page).find("/matches/recovery/apply"), confirm_apply="on"))
    shortened = active.workspace.slots[0].observed_game
    assert shortened.plays == game.plays[:3] and shortened.observations == game.observations[:1]
    assert shortened.original_skat is None and shortened.gift_ending is None


def test_individual_defender_late_pairs_do_not_change_checkpoints(localized_server):
    browser = Browser(localized_server)
    page = defender_game(browser, "session")
    for c in ("CA", "HA"):
        page = follow(browser, post(browser, submissions(page)[c]))
    page = follow(browser, post(browser, observation(page, "give")))
    active = localized_server.app_context.managed_stateful.active_session
    tree = Hierarchy(page)
    missing = next(n for n in tree.nodes if n["tag"] == "p"
                   and n["text"].startswith("Settlement pending:"))
    assert tree.visible(missing) and "final discards" in missing["text"].lower()
    assert tree.visible(tree.by_id("session-discards"))
    assert not any(n["attrs"].get("class") == "completion-score" for n in tree.nodes)
    before = active.decision_checkpoints
    page = follow(browser, post(browser, observation(page, "original_skat"), cards=["HA", "D7"]))
    discards = observation(page, "final_discards")
    assert post(browser, discards, cards=["HA", "D7"])[0] == 400
    page = follow(browser, post(browser, discards, cards=["D8", "D7"]))
    assert active.decision_checkpoints == before and before
    projection = replay_session_state_v1(active.state)
    assert set(projection.known_skat) & set(projection.discarded_cards) == {"D7"}
    assert projection.played_card_count == 2 and projection.observations[-1].play_count == 2


def test_normal_hand_finish_then_late_skat_and_reopen(localized_server):
    browser = Browser(localized_server)
    _, plays = record_live_game(browser, play_count=27)
    page = follow(browser, post(browser, observation(browser.page(), "expose")))
    for play in plays[27:]:
        page = follow(browser, post(browser, submissions(page)[play["card"]]))
    assert 'name="observation_form" value="original_skat"' not in page
    finish = Forms(page).find("/sessions/command", kind="set_game_end")
    page = follow(browser, browser.submit(finish))
    page = follow(browser, post(browser, observation(page, "original_skat"), cards=["D7", "D8"]))
    page = follow(browser, browser.submit(Forms(browser.page("/sessions")).find("/sessions/open")))
    source = replay_session_state_v1(
        localized_server.app_context.managed_stateful.active_session.state
    )
    assert source.game_end_reason == "normal_completion" and source.played_card_count == 30
    assert set(source.known_skat) == {"D7", "D8"} and not source.discarded_cards
    assert [e.action for e in source.observations] == ["expose", "original_skat"]
    assert "Normal completion" in page and 'value="final_discards"' not in page


def test_even_a_fresh_binding_cannot_rewrite_terminal_null(localized_server):
    browser = Browser(localized_server)
    page = record_null_prefix(browser)
    page = follow(browser, post(browser, observation(page, "propose")))
    old = observation(page, "accept")
    page = follow(browser, post(browser, submissions(page)["HK"]))
    active = localized_server.app_context.managed_stateful.active_session
    terminal = active.path.read_bytes()
    assert 'name="observation_form" value="accept"' not in page
    binding = observation(page, "original_skat")[1]["selection"]
    assert post(browser, old, selection=binding, play_count="9")[0] == 400
    assert active.path.read_bytes() == terminal
