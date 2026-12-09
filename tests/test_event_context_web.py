from dataclasses import replace

import pytest
from event_context_fixtures import changed_document, synthetic_context, synthetic_match
from test_frontend_language_switching import localized_server as _localized_server
from test_historical_game import build_historical_input
from test_language_switch_context import switch
from test_match_recording_recovery_web import follow
from test_recording_task_focus import Hierarchy
from test_session_recorded_review_web import Browser, Forms
from test_session_transitions import _complete_retrospective_session

from skatmind.app_web.context import AppWebContextV1
from skatmind.app_web.event_context_rendering import render_event_context
from skatmind.app_web.match_frontend import (
    import_unified_match_v1,
    select_unified_match_position_v1,
)
from skatmind.app_web.session_frontend import import_guided_session_v1
from skatmind.app_web.translation_catalog import translate_frontend_message_v1 as text
from skatmind.event_context_contracts import AmountV1, FinancialFactsV1, PoolFactV1
from skatmind.event_context_recording_files import load_event_recording_v1
from skatmind.event_context_store import (
    EVENT_CONTEXT_FILENAME,
    append_event_revision_v1,
    load_event_context_v1,
    save_event_context_v1,
)
from skatmind.match_workspace_persistence import save_match_workspace_file_v1
from skatmind.session_persistence_codec import build_session_persistence_document_v1


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def activate_match(app, *, position=25):
    document = synthetic_match(settled_position=position)
    active = import_unified_match_v1(app.managed_stateful.root("matches"),
                                     handle="a" * 64, document=document.to_dict())
    app.managed_stateful.activate_match(active)
    select_unified_match_position_v1(active, position)
    return active


def create_context(browser, *, family="matches", **overrides):
    page = browser.page("/matches/current" if family == "matches" else "/sessions/current")
    form = Forms(page).find(f"/{family}/event-context/create")
    page = follow(browser, native_submit(browser, form, title="Synthetic event", **overrides))
    return follow(browser, native_submit(browser, Forms(page).find(
        f"/{family}/event-context/checkpoint"), through_position="24",
        personal_points="780", own_losses="3"))


def native_submit(browser, form, **overrides):
    """Ordinary tests can change emitted inputs, never add hidden questionnaire answers."""
    assert set(overrides) <= set(form["values"]), set(overrides) - set(form["values"])
    return browser.submit(form, **overrides)


def score_panel(page):
    return page.split('id="event-context"', 1)[1].split('</section>', 1)[0]


@pytest.mark.parametrize("locale", ["en", "de"])
def test_native_forms_checkpoint_continuation_freeze_restart_and_passive_isolation(
        localized_server, locale, monkeypatch):
    app = localized_server.app_context
    active = activate_match(app)
    original = active.path.read_bytes()
    def forbidden(*_args, **_kwargs):
        pytest.fail("Passive context operations must not execute analysis or update Learning")
    monkeypatch.setattr("skatmind.app_web.execution.execute_guided_frontend_analysis_v1", forbidden)
    monkeypatch.setattr("skatmind.app_web.match_frontend.execute_match_capture_web_analysis_v1",
                        forbidden)
    browser = Browser(localized_server)
    page = switch(browser, browser.page("/matches/current"), locale)
    assert text(locale, "event.title") in page
    assert "selected_player" not in Forms(page).find("/matches/event-context/create")["values"]
    assert not (app.managed_home.root / EVENT_CONTEXT_FILENAME).exists()
    page = create_context(browser)
    path = app.managed_home.root / EVENT_CONTEXT_FILENAME
    first = path.read_bytes()
    panel = score_panel(page)
    assert "<dd>+780</dd>" in panel and "<dd>12</dd>" in panel
    assert text(locale, "event.before_game", game=25) in panel
    assert "Synthetic event" not in panel and "/freeze" not in panel and "/terms" not in panel
    assert '<details><summary>' + text(locale, "event.correct_score") in panel
    page = browser.page("/matches/position/26")
    assert "<dd>+820</dd>" in score_panel(page)
    checkpoint = Forms(page).find("/matches/event-context/checkpoint")
    page = follow(browser, browser.submit(checkpoint))
    assert path.read_bytes() == first  # Equal update is a durable no-op.
    page = browser.page("/matches/position/25")
    response = browser.submit(Forms(page).find("/matches/event-context/freeze"), decision_index="1")
    assert response[1]["location"].endswith("/25#event-archive")
    page = follow(browser, response)
    journal = load_event_context_v1(app.managed_home.root)
    assert len(journal.preparations) == 1
    prepared = journal.preparations[0]
    assert prepared.personal_points == 780 and prepared.actor_id == "player-b"
    assert prepared.selected_participant_id == "player-a"
    saved = path.read_bytes()
    page = switch(browser, page, "de" if locale == "en" else "en")
    browser.page("/matches/current")
    restarted = AppWebContextV1.create(app.managed_home)
    reopened = load_event_context_v1(restarted.managed_home.root)
    assert reopened == journal and path.read_bytes() == saved
    assert active.path.read_bytes() == original
    assert not (app.managed_home.root / "automatic-learning").exists()
    assert list(app.managed_stateful.root("corpora").iterdir()) == []


def test_safe_validation_values_stale_form_and_failed_write(localized_server, monkeypatch):
    app = localized_server.app_context
    active = activate_match(app)
    browser = Browser(localized_server)
    page = create_context(browser)
    path = app.managed_home.root / EVENT_CONTEXT_FILENAME
    before = path.read_bytes()
    form = Forms(page).find("/matches/event-context/checkpoint")
    response = browser.submit(form, own_losses="25", personal_points="-80")
    assert response[0] == 400
    page = response[2].decode()
    retained = Forms(page).find("/matches/event-context/checkpoint")
    assert retained["values"]["personal_points"] == "-80"
    assert retained["values"]["own_losses"] == "25"
    assert path.read_bytes() == before and 'role="alert"' in page
    page = follow(browser, browser.submit(retained, own_losses="3"))
    status, _, raw = browser.submit(form, personal_points="990")
    assert status == 409
    assert Forms(raw.decode()).find("/matches/event-context/checkpoint")["values"][
        "personal_points"] == "-80"  # No stale values rebound to the fresh form.
    before = path.read_bytes()
    def fail(*_args):
        raise OSError("Synthetic storage failure")
    monkeypatch.setattr("skatmind.event_context_store.os.replace", fail)
    response = browser.submit(Forms(page).find("/matches/event-context/checkpoint"),
                              personal_points="-70")
    assert response[0] == 409 and text("en", "validation.event.save") in response[2].decode()
    assert path.read_bytes() == before
    assert active.path.read_bytes() == synthetic_match_file_bytes(active)


def synthetic_match_file_bytes(active):
    from skatmind.match_workspace_persistence import _build_match_workspace_file_bytes_v1
    from skatmind.match_workspace_persistence_codec import (
        build_match_workspace_persistence_document_v1,
    )
    return _build_match_workspace_file_bytes_v1(
        build_match_workspace_persistence_document_v1(active.workspace))


def test_source_correction_requires_reload_preserves_frozen_context(localized_server):
    app = localized_server.app_context
    active = activate_match(app)
    browser = Browser(localized_server)
    page = create_context(browser)
    form = Forms(page).find("/matches/event-context/checkpoint")
    document = synthetic_match()
    corrected = changed_document(document)
    save_match_workspace_file_v1(active.path, corrected,
        expected_content_fingerprint=document.content_fingerprint)
    path = app.managed_home.root / EVENT_CONTEXT_FILENAME
    before = path.read_bytes()
    response = browser.submit(form, personal_points="500")
    assert response[0] == 409
    assert path.read_bytes() == before


def test_session_explicit_attachment_native_mapping_and_same_position_dedup(localized_server):
    app = localized_server.app_context
    match = activate_match(app, position=27)
    browser = Browser(localized_server)
    create_context(browser)
    session_document = build_session_persistence_document_v1(_complete_retrospective_session(
        build_historical_input(game_type="grand", hand_game=False)))
    active = import_guided_session_v1(app.managed_stateful.root("sessions"),
        handle="b" * 64, document=session_document.to_dict())
    app.managed_stateful.activate_session(active)
    before = active.path.read_bytes(), match.path.read_bytes()
    page = browser.page("/sessions/current")
    form = Forms(page).find("/sessions/event-context/attach")
    assert not any(key.startswith("map_") for key in form["values"])
    bad = native_submit(browser, form, game_position="26", selected_player="1")
    assert bad[0] == 400  # Fixed seat rotation is checked, not just similar names.
    page = follow(browser, native_submit(browser, form, game_position="27", selected_player="1"))
    journal = load_event_context_v1(app.managed_home.root)
    assert len(journal.heads) == 1 and len(journal.heads[0].bindings) == 2
    assert text("en", "event.title") in page
    page = browser.page("/matches/position/28")
    assert text("en", "event.partial_score", through=24) in score_panel(page)
    assert "Game 25: not recorded" in score_panel(page) and "Game 26:" not in score_panel(page)
    assert before == (active.path.read_bytes(), match.path.read_bytes())


def test_generated_edited_title_and_platform_follow_the_recording(localized_server):
    app = localized_server.app_context
    active = activate_match(app)
    browser = Browser(localized_server)
    form = Forms(browser.page("/matches/current")).find("/matches/event-context/create")
    assert form["values"]["title"] == active.workspace.match_definition.title
    assert "platform" not in form["values"]
    page = follow(browser, native_submit(browser, form))
    form = Forms(page).find("/matches/event-context/terms")
    response = native_submit(browser, form, title="Edited event", event_mode="tournament_cent")
    assert response[1]["location"].endswith("/25#tournament-details")
    page = follow(browser, response)
    event = load_event_context_v1(app.managed_home.root).heads[0]
    assert event.event_name == "Edited event"
    assert event.terms[0].platform == "euroskat" and event.terms[0].version == 2
    assert event.terms[0].financial.cent_tariff == "1/4"
    assert active.workspace.match_definition.title != event.event_name
    assert Forms(page).find("/matches/event-context/terms")["values"]["title"] == "Edited event"


@pytest.mark.parametrize(("version", "family"), [(1, "matches"), (1, "sessions"), (2, "matches")])
def test_native_tournament_rename_preserves_stored_terms(localized_server, version, family):
    app = localized_server.app_context
    root = app.managed_home.root
    match = activate_match(app)
    context = synthetic_context(load_event_recording_v1(match.path, "match"))
    first, = context.terms
    receipt = FinancialFactsV1(currency="EUR", entry_paid=AmountV1.parse("5"),
        table_paid=AmountV1.parse("0.75"), pools=(PoolFactV1(pool_id="base", participation="yes"),),
        provenance="Recorded entry and table receipt")
    applicable = replace(first, from_position=25, financial=receipt, version=version,
                         platform=None if version == 1 else "euroskat")
    context = replace(context, terms=(first, applicable))
    empty = load_event_context_v1(root)
    save_event_context_v1(root, append_event_revision_v1(empty, context),
                          expected_fingerprint=empty.fingerprint)

    session_doc = build_session_persistence_document_v1(_complete_retrospective_session(
        build_historical_input(game_type="grand", hand_game=False)))
    session = import_guided_session_v1(app.managed_stateful.root("sessions"),
        handle="b" * 64, document=session_doc.to_dict())
    app.managed_stateful.activate_session(session)
    recordings = match.path.read_bytes(), session.path.read_bytes()
    match_title = match.workspace.match_definition.title
    browser = Browser(localized_server)
    attach = Forms(browser.page("/sessions/current")).find("/sessions/event-context/attach")
    follow(browser, native_submit(browser, attach, game_position="27", selected_player="1"))
    page = browser.page("/matches/position/25")
    page = follow(browser, native_submit(browser, Forms(page).find("/matches/event-context/freeze"),
                                         decision_index="1"))
    page = follow(browser, native_submit(browser, Forms(page).find(
        "/matches/event-context/checkpoint"), through_position="25", personal_points="999",
        own_losses="3"))
    follow(browser, native_submit(browser, Forms(page).find("/matches/event-context/reconfirm")))
    before = load_event_context_v1(root)
    old, = before.heads
    assert old.checkpoints[-1].acknowledged_disagreement is not None
    frozen, comparison = before.preparations
    assert frozen.decision_index == 1 and frozen.terms == applicable and comparison.disagreements

    form = Forms(browser.page(f"/{family}/current")).find(f"/{family}/event-context/terms")
    assert form["values"]["title"] == old.event_name
    assert form["values"]["event_mode"] == applicable.mode
    assert "platform" not in form["values"]  # Both pages display the attached Match's platform.
    assert browser.submit(form, platform="in_person")[0] == 400
    assert load_event_context_v1(root) == before
    page = follow(browser, native_submit(browser, form, title="Autumn tournament"))
    assert native_submit(browser, form, title="Stale title")[0] == 409
    after = load_event_context_v1(root)
    renamed, = after.heads
    assert renamed.event_name == "Autumn tournament"
    assert renamed.terms == (first, applicable)
    assert renamed == replace(old, event_name="Autumn tournament", revision=old.revision + 1,
        change="terms_correction", provenance="Explicit native context correction.")
    assert after.revisions == (*before.revisions, renamed)
    assert after.preparations == before.preparations
    assert text("en", "event.acknowledged") in page
    assert match.workspace.match_definition.title == match_title
    assert (match.path.read_bytes(), session.path.read_bytes()) == recordings


def test_native_reconciliation_requires_the_displayed_exact_disagreement(localized_server):
    app = localized_server.app_context
    activate_match(app)
    browser = Browser(localized_server)
    page = create_context(browser)
    page = follow(browser, browser.submit(Forms(page).find("/matches/event-context/checkpoint"),
        through_position="25", personal_points="999", own_losses="3"))
    page = browser.page("/matches/position/26")
    panel = score_panel(page)
    assert text("en", "event.conflict", through=25) in panel
    assert "<td>+999</td>" in panel and "<td>+820</td>" in panel and "<dd>+999</dd>" not in panel
    earlier = score_panel(browser.page("/matches/position/25"))
    assert "<dd>+780</dd>" in earlier and "<td>+999</td>" in earlier
    assert not Forms(earlier).find("/matches/event-context/checkpoint")["values"]["personal_points"]
    page = browser.page("/matches/position/26")
    form = Forms(page).find("/matches/event-context/reconfirm")
    response = native_submit(browser, form, disagreement="a" * 64)
    assert response[0] == 409
    page = follow(browser, native_submit(browser, form))
    assert text("en", "event.acknowledged") in score_panel(page)
    assert "/reconfirm" not in score_panel(page) and "<dd>+999</dd>" in score_panel(page)
    journal = load_event_context_v1(app.managed_home.root)
    assert journal.heads[0].checkpoints[-1].acknowledged_disagreement is not None
    assert journal.preparations[-1].disagreements[0].checkpoint.personal_points == 999
    # Explicit acknowledgement retained its actual arithmetic and source basis.
    assert journal.preparations[-1].disagreements[0].basis[0].sources
    edit = Forms(page).find("/matches/event-context/checkpoint", index=2)
    assert edit["values"]["through_position"] == "25"
    page = follow(browser, native_submit(browser, edit))
    assert journal == load_event_context_v1(app.managed_home.root)
    removal = Forms(page).find("/matches/event-context/remove", index=1)
    assert removal["values"]["through_position"] == "25"
    assert not {"own_losses", "personal_points"} & removal["values"].keys()
    page = follow(browser, native_submit(browser, removal))
    assert "<dd>+820</dd>" in score_panel(page) and "<table" not in score_panel(page)
    assert load_event_context_v1(app.managed_home.root).preparations == journal.preparations


def test_final_score_and_later_checkpoint_editor(localized_server):
    app = localized_server.app_context
    activate_match(app)
    browser = Browser(localized_server)
    page = create_context(browser)
    page = follow(browser, browser.submit(Forms(page).find("/matches/event-context/checkpoint"),
        through_position="36", personal_points="-150", own_losses="5"))
    panel = score_panel(page)
    assert "After game 36" in panel and "<dd>−150</dd>" in panel and "<dd>0</dd>" in panel
    panel = score_panel(browser.page("/matches/position/1"))
    assert "<dd>36</dd>" in panel and "<dd>−150</dd>" not in panel
    new = Forms(panel).find("/matches/event-context/checkpoint")
    assert new["values"]["through_position"] == "0" and not new["values"]["personal_points"]


def test_actual_cent_round_excludes_all_event_forms_and_rejects_old_selection(localized_server):
    from test_accounting_web import activate_session, historical_round

    app = localized_server.app_context
    activate_session(app)
    browser = Browser(localized_server)
    form = Forms(browser.page()).find("/sessions/event-context/create")
    historical_round(app)
    page = browser.page()
    assert all(f'id="{target}"' not in page for target in (
        "event-context", "tournament-details", "event-archive"))
    assert "/sessions/event-context/" not in page
    assert native_submit(browser, form, platform="in_person")[0] == 409
    assert not load_event_context_v1(app.managed_home.root).heads


def test_context_free_rendering_preserves_existing_source_and_uses_no_json_editor(localized_server):
    app = localized_server.app_context
    active = activate_match(app)
    before = active.path.read_bytes()
    panels = render_event_context(app, active, "matches", "en")
    html = panels.tournament_details
    assert '<form method="post"' in html and '<details ' in html
    assert "#tournament-details" in panels.score and not panels.archive
    assert '<script' not in html and 'type="file"' not in html and '<textarea' not in html
    assert active.path.read_bytes() == before
    assert not (app.managed_home.root / EVENT_CONTEXT_FILENAME).exists()


def test_context_does_not_retrofit_native_results_or_independent_collections(localized_server):
    from skatmind.app_web.cross_area_transfer import transfer_active_match_workspace_to_corpus_v1
    from skatmind.app_web.learning_frontend import create_unified_learning_corpus_v1
    from skatmind.app_web.match_frontend import (
        build_unified_match_report_download_v1,
        execute_unified_match_analysis_v1,
    )

    app = localized_server.app_context
    active = activate_match(app)
    corpus = create_unified_learning_corpus_v1(app.managed_stateful.root("corpora"),
        handle="c" * 64, corpus_id="independent-synthetic-collection")
    transfer_active_match_workspace_to_corpus_v1(active, corpus, selection_mode="select_imported",
        same_revision_resolution="reject", expected_catalog_revision=0)
    root = app.managed_stateful.root("corpora")
    independent = {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}
    analyzed = execute_unified_match_analysis_v1(active, {
        "operation": "analyze_decision", "match_position": "25",
        "expected_revision": str(active.workspace.revision), "decision_index": "28",
        "immediate_sample_count": "1"})
    report_id = analyzed.state["selected_report_id"]
    retained = tuple(build_unified_match_report_download_v1(active, report_id,
                     strategy_source=source) for source in (False, True))
    browser = Browser(localized_server)
    page = create_context(browser)
    follow(browser, native_submit(browser, Forms(page).find("/matches/event-context/terms"),
                                  title="Renamed after analysis"))
    assert retained == tuple(build_unified_match_report_download_v1(active, report_id,
                             strategy_source=source) for source in (False, True))
    assert independent == {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_session_context_platform_once_retry_language_and_old_form_recovery(
        localized_server):
    app = localized_server.app_context
    document = build_session_persistence_document_v1(_complete_retrospective_session(
        build_historical_input()))
    active = import_guided_session_v1(app.managed_stateful.root("sessions"),
        handle="b" * 64, document=document.to_dict())
    app.managed_stateful.activate_session(active)
    original = active.path.read_bytes()
    browser = Browser(localized_server)
    form = Forms(browser.page()).find("/sessions/event-context/create")
    response = native_submit(browser, form, title="Edited before retry", selected_player="1")
    assert response[0] == 400
    page = switch(browser, response[2].decode(), "de")
    returned = Forms(page).find("/sessions/event-context/create")
    assert returned["values"]["title"] == "Edited before retry"
    page = follow(browser, native_submit(browser, returned, platform="in_person"))
    context = load_event_context_v1(app.managed_home.root).heads[0]
    assert context.terms[0].platform == "in_person"
    assert "platform" not in Forms(page).find("/sessions/event-context/terms")["values"]
    terms = Forms(page).find("/sessions/event-context/terms")
    assert browser.submit(terms, event_mode="cent")[0] == 400
    assert "scoring_source" not in returned["values"]
    bad = browser.submit(Forms(page).find("/sessions/event-context/terms"), event_name="Old form",
                         scoring_source="Obsolete technical entry")
    assert bad[0] == 400
    assert load_event_context_v1(app.managed_home.root).heads[0] == context
    assert active.path.read_bytes() == original


@pytest.mark.parametrize("family", ["matches", "sessions"])
def test_relocated_forms_reopen_their_actual_location_and_retain_frozen_values(
        localized_server, family):
    app = localized_server.app_context
    browser = Browser(localized_server)
    if family == "matches":
        activate_match(app)
        page = create_context(browser)
    else:
        state = _complete_retrospective_session(build_historical_input())
        document = build_session_persistence_document_v1(state)
        active = import_guided_session_v1(app.managed_stateful.root("sessions"),
            handle="b" * 64, document=document.to_dict())
        app.managed_stateful.activate_session(active)
        page = follow(browser, native_submit(browser,
            Forms(browser.page()).find("/sessions/event-context/create"),
            selected_player="1", platform="in_person"))

    def form(page, action):
        return Forms(page).find(f"/{family}/event-context/{action}")

    token = form(page, "checkpoint")["values"]["event_selection"]
    assert all(form(page, action)["values"]["event_selection"] == token
               for action in ("terms", "freeze"))
    status, _, raw = native_submit(browser, form(page, "freeze"), decision_index="31")
    assert status == 400
    tree = Hierarchy(raw.decode())
    target, = tree.within("event-archive", "a")
    assert tree.visible(tree.by_id(target["attrs"]["href"][1:])) and tree.visible(target)
    if family == "sessions":
        assert target in tree.within("session-history", "a")
    page = switch(browser, raw.decode(), "de")
    assert form(page, "freeze")["values"]["decision_index"] == "31"
    page = follow(browser, native_submit(browser, form(page, "freeze"), decision_index="1"))
    original, = load_event_context_v1(app.managed_home.root).preparations
    status, _, raw = native_submit(browser, form(page, "terms"), title="   ")
    assert status == 400
    tree = Hierarchy(raw.decode())
    link, = [node for node in tree.within("tournament-details", "a")
             if node["attrs"]["href"].startswith("#validation-field")]
    assert tree.visible(tree.by_id(link["attrs"]["href"][1:]))
    page = follow(browser, native_submit(browser, form(raw.decode(), "terms"), title="Autumn Cup"))
    assert text("de", "event.frozen_stale") in page
    assert load_event_context_v1(app.managed_home.root).preparations == (original,)
