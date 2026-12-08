"""Verify ordinary Live card capture in a development-source Chromium browser."""

import argparse
import base64
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from _workflow_visual_browser import LocalBrowser
from verify_analysis_controls import wait
from verify_recording_deletion import keyboard

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

from test_cent_live_web import declare, prepare_opening  # noqa: E402
from test_direct_live_card_capture_web import (  # noqa: E402
    NULL_HAND,
    OPENING,
    hand_opening,
    opening,
)
from test_euroskat_completion_web import (  # noqa: E402
    MATCH_EXPOSED,
    cent_winning_prefix,
    match_exposure_prefix,
)
from test_frontend_language_switching import localized_server  # noqa: E402
from test_match_completion_navigation_web import completion_workspace, open_workspace  # noqa: E402
from test_match_recording_recovery_web import follow  # noqa: E402
from test_null_recording_end_web import record_null_prefix  # noqa: E402
from test_session_recorded_review_web import Browser, Forms, record_live_game  # noqa: E402

from skatmind.app_web.stateful_localization import text  # noqa: E402


def observe(cdp, directory, stage, *, locale, width):
    cdp.evaluate("document.querySelector('.direct-capture').scrollIntoView({block:'start'})")
    # Photograph the settled panel after any scripted receipt has withdrawn naturally.
    wait(cdp, "!document.querySelector("
         "'.operation-overlays [data-operation-feedback]:not([hidden])')")
    metrics = cdp.evaluate("""(() => {
      const buttons = [...document.querySelectorAll('.direct-cards button')];
      const panel = document.querySelector('.direct-capture');
      const best = panel.querySelector('[data-best]');
      const size = selector => parseFloat(getComputedStyle(best.querySelector(selector)).fontSize);
      return {cards: buttons.map(b => b.value),
        panelWidth: panel.getBoundingClientRect().width,
        portrait: buttons.every(b => b.offsetHeight > b.offsetWidth),
        biddingClosed: !document.querySelector('#bidding').closest('details').open,
        best: best && {card: best.dataset.card,
          result: best.querySelector('.live-result').innerText,
          faceSize: size('.card-face'), nameSize: size('.live-identity > :last-child'),
          resultSize: size('.live-frequency b'),
          objectiveSize: parseFloat(getComputedStyle(panel.querySelector('.live-objective'))
            .fontSize)},
        actor: document.querySelector('.direct-capture h3[id]').innerText,
        minWidth: Math.min(...buttons.map(b => b.getBoundingClientRect().width)),
        minHeight: Math.min(...buttons.map(b => b.getBoundingClientRect().height)),
        width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
        trick: document.querySelector('.capture-trick').innerText,
        focus: document.activeElement.id, lang: document.documentElement.lang};
    })()""")
    assert metrics["minWidth"] >= 44 and metrics["minHeight"] >= 44, metrics
    assert metrics["portrait"] and metrics["biddingClosed"], metrics
    assert metrics["width"] == width and metrics["scrollWidth"] <= width, metrics
    assert metrics["lang"] == locale
    if stage == "opening":
        assert metrics["cards"] == OPENING
        best = metrics["best"]
        assert best["card"] == "D8" and "23/25" in best["result"] and "92" in best["result"]
        assert min(best["faceSize"], best["nameSize"], best["resultSize"]) > best["objectiveSize"]
    else:
        assert metrics["focus"].startswith("next-card-")
    cdp.screenshot(directory / f"{stage}.png")
    if stage == "opening":
        # Also keep the entire recorder at its actual viewport width, without zoom or stitching.
        clip = cdp.evaluate("""(() => {
          const r = document.querySelector('.direct-capture').getBoundingClientRect();
          return {x: 0, y: scrollY + r.top - 8, width: innerWidth,
                  height: Math.ceil(r.height) + 16, scale: 1};
        })()""")
        shot = cdp.call("Page.captureScreenshot", format="png", clip=clip,
                        captureBeyondViewport=True)
        (directory / "opening-full.png").write_bytes(base64.b64decode(shot["data"]))
    return metrics


def play(cdp, card, action):
    selector = json.dumps(f'.direct-cards button[value="{card}"]')
    previous = cdp.evaluate("location.hash")
    cdp.evaluate(f"document.querySelector({selector}).focus()")
    if action == "click":
        x, y = cdp.evaluate(f"""(() => {{
            const r=document.querySelector({selector}).getBoundingClientRect();
            return [r.x+r.width/2,r.y+r.height/2]}})()""")
        for event in ("mousePressed", "mouseReleased"):
            cdp.call("Input.dispatchMouseEvent", type=event, x=x, y=y, button="left", clickCount=1)
    elif action == "space":
        keyboard(cdp, " ", "Space", 32, " ")
    else:
        keyboard(cdp, "Enter", "Enter", 13, "\r")
    wait(cdp, f"location.hash !== {json.dumps(previous)} && location.hash.startsWith('#next-card-')"
         " && document.activeElement?.id === location.hash.slice(1)")


def order_scenario(cdp, directory, *, contract, locale, width, script):
    """Compare rendered rows and the native Tab sequence, then activate the focused card."""
    directory.mkdir()
    fixture = localized_server.__wrapped__(directory)
    server = next(fixture)
    try:
        http = Browser(server)
        if contract == "grand":
            page = opening(http)
            expected = OPENING
        elif contract == "hearts":
            expected = "CJ SJ HJ DJ HA H10 CA S10 SK D7".split()
            page = hand_opening(http, list(reversed(expected)), contract)
        elif contract == "null":
            page = hand_opening(http, list(reversed(NULL_HAND)), "null")
            expected = NULL_HAND
        else:
            raise ValueError(f"Unknown order scenario: {contract}")
        follow(http, http.submit(Forms(page).find("/actions/profile/language"), language=locale))
        active = server.app_context.managed_stateful.active_session
        revision = active.state.revision
        name, value = http.cookie.split("=", 1)
        cdp.call("Network.setCookie", name=name, value=value, url=server.origin)
        cdp.call("Emulation.setScriptExecutionDisabled", value=not script)
        cdp.call("Emulation.setDeviceMetricsOverride", width=width, height=920,
                 deviceScaleFactor=1, mobile=False)
        cdp.navigate(server.origin + "/sessions/current")
        cdp.evaluate("document.querySelector('.direct-cards').scrollIntoView({block:'center'})")
        assert cdp.evaluate("[innerWidth, document.documentElement.lang]") == [width, locale]
        boxes = cdp.evaluate("""[...document.querySelectorAll('.direct-cards button')].map(b => {
            const r = b.getBoundingClientRect();
            return {card:b.value, top:r.top, left:r.left, visible:b.checkVisibility()
                && r.width>0 && r.height>0 && r.left>=0 && r.right<=innerWidth
                && r.top>=0 && r.bottom<=innerHeight};
        })""")
        assert all(b["visible"] for b in boxes)
        assert [b["card"] for b in boxes] == expected
        visual = sorted(boxes, key=lambda b: (b["top"], b["left"]))
        assert [b["card"] for b in visual] == expected
        cdp.events.clear()
        cdp.evaluate("document.querySelector('.direct-capture h3[id]').focus()")
        tab_order = []
        for _ in boxes:
            keyboard(cdp, "Tab", "Tab", 9)
            tab_order.append(cdp.evaluate("document.activeElement.value"))
        assert tab_order == expected and active.state.revision == revision
        assert cdp.evaluate("getComputedStyle(document.activeElement).outlineStyle !== 'none'")
        cdp.screenshot(directory / "order.png")
        keyboard(cdp, "Enter", "Enter", 13, "\r")
        wait(cdp, "location.hash.startsWith('#next-card-') && "
             "document.activeElement?.id === location.hash.slice(1)")
        post, = [e["params"]["request"] for e in cdp.events
                 if e["params"]["request"]["method"] == "POST"]
        assert post["url"] == server.origin + "/sessions/play"
        assert parse_qs(post["postData"])["cards"] == [expected[-1]]
        assert active.state.revision == revision + 1
        assert active.state.command_log[-1].command.card == expected[-1]
        completion = verify_observed_actions(cdp, directory, active, locale)
        if contract == "hearts":
            verify_match_and_cent(cdp, http, directory, locale)
        return {"boxes": boxes, "tab_order": tab_order, "accepted": expected[-1],
                "completion": completion}
    finally:
        fixture.close()


def verify_observed_actions(cdp, directory, active, locale):
    """Activate the actual independent buttons after one card, without enabling help."""
    selector = '.completion-panel form:has(input[name="observation_form"][value="%s"]) button'
    assert cdp.evaluate("""(() => {
      const panel = document.querySelector('.completion-panel');
      return panel.previousElementSibling.matches('form.direct-cards')
        && panel.nextElementSibling.matches('.capture-links')
        && panel.querySelectorAll('.completion-rows > div').length === 3;
    })()""")
    metrics = cdp.evaluate("""[...document.querySelectorAll('.completion-panel button')]
        .map(b => ({name:b.textContent.trim(), w:b.offsetWidth, h:b.offsetHeight}))""")
    assert all(b["w"] >= 44 and b["h"] >= 44 for b in metrics)
    overflow = cdp.evaluate("""[...document.body.querySelectorAll('*')].filter(e => {
      const r=e.getBoundingClientRect();return r.width && r.right>innerWidth;
    }).slice(0,12).map(e => [e.tagName,e.className,e.textContent.trim().slice(0,65)])""")
    assert cdp.evaluate("document.documentElement.scrollWidth <= innerWidth"), overflow
    cdp.activate(selector % "expose")
    wait(cdp, "!document.querySelector('.completion-panel [value=expose]')")
    assert active.state.command_log[-1].command.observation.action == "expose"
    x, y = cdp.evaluate(f"""(() => {{
        const b=document.querySelector({json.dumps(selector % "propose")});
        b.scrollIntoView({{block:"center"}}); const r=b.getBoundingClientRect();
        return [r.left+r.width/2,r.top+r.height/2]; }})()""")
    for event in ("mousePressed", "mouseReleased"):
        cdp.call("Input.dispatchMouseEvent", type=event, x=x, y=y, button="left", clickCount=1)
    wait(cdp, "!!document.querySelector('.completion-panel [value=accept]')")
    assert cdp.evaluate("""[...document.querySelectorAll('.observed-cards [role=img]')]
        .every(e => e.getAttribute('aria-label') && e.tabIndex < 0)
        && document.querySelectorAll('.observed-cards [role=img]').length > 0""")
    cdp.screenshot(directory / "pending.png")
    cdp.activate(selector % "accept")
    wait(cdp, "document.querySelector('#observed-completion') && "
         "!document.querySelector('.direct-cards')")
    assert cdp.evaluate("document.activeElement?.id") == "observed-completion"
    assert active.state.phase == "ended" and cdp.evaluate(
        "document.documentElement.scrollWidth <= innerWidth")
    cdp.screenshot(directory / "completed.png")
    editor = '.completion-panel details:has(input[value="original_skat"])'
    if cdp.evaluate(f"!!document.querySelector({json.dumps(editor)})"):
        revision = active.state.revision
        cdp.activate(editor + " summary")
        wait(cdp, f"document.querySelector({json.dumps(editor)}).open")
        labels = cdp.evaluate(f"""[...document.querySelectorAll(
          {json.dumps(editor + ' .compact-card')})].map(e=>[e.offsetWidth,e.offsetHeight])""")
        assert labels and all(w >= 44 and h >= 44 for w, h in labels)
        assert cdp.evaluate("document.documentElement.scrollWidth <= innerWidth")
        checkbox = json.dumps(editor + " input[type=checkbox]")
        cdp.evaluate(f"document.querySelector({checkbox}).focus()")
        keyboard(cdp, " ", "Space", 32, " ")
        assert active.state.revision == revision
    return metrics


def verify_match_and_cent(cdp, http, directory, locale):
    page = match_exposure_prefix(http)
    follow(http, http.submit(Forms(page).find("/actions/profile/language"), language=locale))
    cdp.navigate(http.server.origin + "/matches/position/1")
    editor = '.completion-panel details:has(input[value="expose"])'
    cdp.activate(editor + " summary")
    wait(cdp, f"document.querySelector({json.dumps(editor)}).open")
    assert cdp.evaluate("document.documentElement.scrollWidth <= innerWidth")
    game = http.server.app_context.managed_stateful.active_match
    revision = game.workspace.revision
    for card in MATCH_EXPOSED:
        selector = json.dumps(editor + f' input[name="cards"][value="{card}"]')
        cdp.evaluate(f"document.querySelector({selector}).focus()")
        keyboard(cdp, " ", "Space", 32, " ")
    assert game.workspace.revision == revision
    checked = json.dumps(editor + " :checked")
    assert cdp.evaluate(f"document.querySelectorAll({checked}).length") == len(MATCH_EXPOSED)
    cdp.activate(editor + " button")
    wait(cdp, "!document.querySelector('.completion-panel [value=expose]')")
    assert game.workspace.revision == revision + 1
    assert cdp.evaluate("document.activeElement?.id") == "observed-completion"
    cdp.screenshot(directory / "match-exposed.png")
    page = cent_winning_prefix(http)
    follow(http, http.submit(Forms(page).find("/actions/profile/language"), language=locale))
    cdp.navigate(http.server.origin + "/sessions/current")
    cdp.activate('.completion-panel form:has(input[value="give"]) button')
    wait(cdp, "!!document.querySelector('.completion-panel [value=original_skat]')")
    assert text(locale, "completion.wins.declarer") == cdp.evaluate(
        "document.querySelector('#observed-completion').innerText")
    assert cdp.evaluate("document.documentElement.scrollWidth <= innerWidth")
    cdp.screenshot(directory / "cent-won.png")


def scenario(cdp, directory, *, locale, width, script):
    directory.mkdir()
    fixture = localized_server.__wrapped__(directory)
    server = next(fixture)
    try:
        http = Browser(server)
        page = opening(http)
        follow(http, http.submit(Forms(page).find("/sessions/live-start")))
        active = server.app_context.managed_stateful.active_session
        start = active.state.revision
        name, value = http.cookie.split("=", 1)
        cdp.call("Network.setCookie", name=name, value=value, url=server.origin)
        cdp.call("Emulation.setScriptExecutionDisabled", value=not script)
        cdp.call("Emulation.setDeviceMetricsOverride", width=width, height=920,
                 deviceScaleFactor=1, mobile=False)
        cdp.navigate(server.origin + "/sessions/current")
        cdp.activate(f'form.language-selector button[value="{locale}"]')
        wait(cdp, f'document.documentElement.lang === "{locale}"')
        cdp.activate(".card-advice details > summary")
        for card in ("CJ", "SJ"):
            row = cdp.evaluate(f"""(() => {{
              const e=document.querySelector('[data-card="{card}"]');
              return e.offsetHeight ? e.innerText : '';
            }})()""")
            assert "21/25" in row and "84" in row
        assert active.state.revision == start
        cdp.evaluate("document.querySelector('.direct-cards button').focus()")
        keyboard(cdp, "Tab", "Tab", 9)
        assert cdp.evaluate("document.activeElement.value === 'SJ' && "
                            "getComputedStyle(document.activeElement).outlineStyle !== 'none'")
        original = active.path.read_bytes()
        cdp.call("Page.reload")
        wait(cdp, "document.readyState === 'complete' && "
             "!document.querySelector('.card-advice details')?.open")
        rows = [observe(cdp, directory, "opening", locale=locale, width=width)]
        assert original == active.path.read_bytes()
        for index, (card, action) in enumerate(zip(("D8", "D9", "DK"),
                                                    ("enter", "space", "click"), strict=True), 1):
            play(cdp, card, action)
            assert active.state.revision == start + index
            assert active.state.command_log[-1].command.card == card
            if index != 2:
                rows.append(observe(cdp, directory, "opponent" if index == 1 else "next-trick",
                                    locale=locale, width=width))
        assert text(locale, "recovery.trick", number=2) in cdp.evaluate(
            "document.querySelector('.direct-capture h2').innerText")
        requests = [e["params"]["request"] for e in cdp.events
                    if urlsplit(e["params"]["request"]["url"]).path == "/sessions/play"
                    and e["params"]["request"]["url"].startswith(server.origin + "/")
                    and e["params"]["request"]["method"] == "POST"]
        assert [parse_qs(r["postData"])["cards"] for r in requests] == [["D8"], ["D9"], ["DK"]]
        # A native fragment must reveal both a play and the actual correction controls.
        for anchor in ("session-play-3", "session-history"):
            cdp.activate(f'.capture-links a[href="#{anchor}"]')
            assert cdp.evaluate(f"""(() => {{const e=document.getElementById('{anchor}');
              return document.activeElement===e && e.closest('details').open
                && e.getBoundingClientRect().height>0}})()""")
        # Return through real browser history, not a second form submission.
        history = cdp.call("Page.getNavigationHistory")
        back = history["entries"][history["currentIndex"] - 1]
        cdp.call("Page.navigateToHistoryEntry", entryId=back["id"])
        wait(cdp, f"location.href === {json.dumps(back['url'])}")
        assert active.state.revision == start + 3
        # A redirect/bookmark to the original bidding target must open its new disclosure.
        cdp.navigate(server.origin + "/sessions/current#bidding")
        wait(cdp, "document.activeElement?.id === 'bidding' && "
             "document.activeElement.closest('details').open")
        cdp.activate("#bidding li details > summary")
        assert cdp.evaluate("""(() => {
          const consent = document.querySelector('#bidding [name="confirm_suffix"]');
          return consent.offsetHeight > 0 && !consent.checked;
        })()""")
        assert active.state.revision == start + 3
        if script:
            family = "cent" if width == 1280 else "match"
            page = opening(http, family)
            route = "/sessions/current" if family == "cent" else "/matches/current"
            card_route = "/sessions/play" if family == "cent" else "/matches/cards"
            # The other recording families use their actual emitted route, seats and form owner.
            card = "CK"  # Forehand opens a club from the bounded opponent candidates.
            assert card in Forms(page).find(card_route)["card_buttons"]
            managed = server.app_context.managed_stateful
            recording = managed.active_match if family == "match" else managed.active_session
            before = recording.workspace.revision if family == "match" else recording.state.revision
            cdp.navigate(server.origin + route)
            cdp.events.clear()
            play(cdp, card, "space")
            posts = [e["params"]["request"] for e in cdp.events
                     if e["params"]["request"]["method"] == "POST"]
            assert len(posts) == 1 and posts[0]["url"] == server.origin + card_route
            assert parse_qs(posts[0]["postData"])["cards"] == [card]
            if family == "match":
                assert recording.workspace.revision == before + 1
                assert recording.workspace.slots[0].observed_game.plays[-1].card == card
                cdp.activate('.capture-links a[href="#match-play-1"]')
                assert cdp.evaluate("document.activeElement.id === 'match-play-1' && "
                                    "document.activeElement.closest('details').open")
            else:
                assert recording.state.revision == before + 1
                assert recording.state.command_log[-1].command.card == card
        else:
            if width == 390:
                record_null_prefix(http)
                route, card = "/sessions/current", "HK"
            else:
                open_workspace(server, completion_workspace(), locale=locale)
                route, card = "/matches/position/1", "D9"
            cdp.navigate(server.origin + route)
            play(cdp, card, "enter")
            assert cdp.evaluate("document.activeElement.matches('h2,h3') && "
                                "!document.querySelector('.direct-cards')")
        if width == 390 and not script:
            record_live_game(http, play_count=0)
            cdp.navigate(server.origin + "/sessions/current")
            assert "Alexandra Long-Synthetic-Player-Name" in cdp.evaluate(
                "document.querySelector('.direct-capture').innerText")
            assert cdp.evaluate("document.documentElement.scrollWidth <= innerWidth")
            cent, _ = prepare_opening(server)
            follow(cent, declare(cent))
            cdp.navigate(server.origin + "/sessions/current")
            assert cdp.evaluate("""(() => {
              const best = document.querySelector('[data-best]');
              const money = best.querySelector('.live-return b');
              const wins = best.querySelector('.live-frequency b');
              return best.dataset.card === 'HQ' && money.innerText.includes('€')
                && wins.innerText.includes('8%') && parseFloat(getComputedStyle(money).fontSize)
                  > parseFloat(getComputedStyle(wins).fontSize)
                && document.documentElement.scrollWidth <= innerWidth;
            })()""")
        return rows
    finally:
        fixture.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--order-only", action="store_true",
                         help="Check Suit, Grand and Null order and observed completion controls.")
    args = parser.parse_args()
    args.output.mkdir()
    browser = LocalBrowser(args.browser, args.output / "profile")
    try:
        report = {"browser": browser.version, "scenarios": {}}
        cases = (("grand", 1280, "de", True), ("grand", 390, "en", False),
                 ("null", 1280, "en", False), ("null", 390, "de", True))
        if args.order_only:
            cases += (("hearts", 1280, "de", False), ("hearts", 390, "en", True))
        for contract, width, locale, script in cases:
            name = f"{width}-{locale}-{'script' if script else 'native'}"
            if args.order_only:
                name = f"{contract}-{name}"
                report["scenarios"][name] = order_scenario(browser.cdp, args.output / name,
                    contract=contract, locale=locale, width=width, script=script)
            else:
                report["scenarios"][name] = scenario(browser.cdp, args.output / name,
                                                     locale=locale, width=width, script=script)
        (args.output / "observations.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8")
    finally:
        browser.close()


if __name__ == "__main__":
    main()
