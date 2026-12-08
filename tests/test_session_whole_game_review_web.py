import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from test_frontend_language_switching import localized_server as _localized_server
from test_recording_task_focus import Hierarchy
from test_rollout_result_presentation import primary_summary
from test_session_recorded_review_web import Browser, Forms
from test_whole_game_rollout_workflow import without_time
from whole_game_review_fixtures import (
    activate_saved_defender_decision,
    activate_saved_opening,
    synthetic_tied_rollout,
)

import skatmind.app_web.execution as execution_module
from skatmind.api.v1 import execute, parse_request, serialize_result
from skatmind.app_web.stateful_localization import card_name
from skatmind.app_web.translation_catalog import translate_frontend_message_v1 as text
from skatmind.whole_game_rollout_workflow import rollout_declaration


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def rollout_form(browser):
    return Forms(browser.page()).find("/sessions/review-whole-game")


@pytest.mark.parametrize("bid,matadors,missing", [
    (None, 1, ("bid_value",)),
    (18, None, ("matadors",)),
    (None, None, ("bid_value", "matadors")),
])
def test_native_missing_inputs_recovery_preserves_source_and_exports(
    localized_server, monkeypatch, bid, matadors, missing,
):
    import skatmind.api.v1.session.files as files
    import skatmind.recommendation_workflow as workflow
    import skatmind.whole_game_rollout as core

    if matadors is not None:
        context, checkpoint = activate_saved_opening(
            localized_server, decision_trick=2, actual="C7", complete=True,
            bid_value=bid, matadors=matadors)
        assert checkpoint.trick_number == 2
    else:
        context, checkpoint = activate_saved_defender_decision(localized_server, bid_value=bid)
    declaration = rollout_declaration(checkpoint.request.to_dict()["document"])
    assert (declaration.bid_value, declaration.matadors) == (bid, matadors)
    saved, frozen = context.path.read_bytes(), checkpoint.to_dict()
    browser = Browser(localized_server)
    assert browser.submit(rollout_form(browser), objective="played_game_goal",
                          settings_mode="custom", requested_worlds="1", random_seed="7")[0] == 303
    retained, source = context.rollout_execution, context.rollout_review_source
    request_bytes, result_bytes = retained.request_json_bytes, retained.result_json_bytes
    real_execute = execution_module.execute
    real_space = core.build_compatible_search_world_space
    outcomes = []
    real = workflow.evaluate_whole_game_rollout_v1
    def observe(view, settings):
        result = real(view, settings)
        outcomes.append(result)
        return result
    def forbidden(*args, **kwargs):
        raise AssertionError("No sampling, fallback, passive execution or recording save")
    monkeypatch.setattr(workflow, "evaluate_whole_game_rollout_v1", observe)
    monkeypatch.setattr(core, "build_compatible_search_world_space", forbidden)
    monkeypatch.setattr(workflow, "recommend_card_by_expected_value", forbidden)
    monkeypatch.setattr(files, "save_session_file", forbidden)
    form = rollout_form(browser)
    assert set(form["values"]) & {"analysis_bid_value", "analysis_matadors"} == {
        "analysis_" + name for name in missing}
    assert all(form["values"]["analysis_" + name] == "" for name in missing)
    status, _, content = browser.submit(form, objective="complete_settlement")
    assert status == 400
    assert outcomes == [] and context.rollout_notice is None
    monkeypatch.setattr(execution_module, "execute", forbidden)
    page = content.decode()
    for index, locale in enumerate(("en", "de", "en")):
        if index:
            from test_match_recording_recovery_web import follow
            from test_task_first_language_preservation import enhanced_switch, envelope
            response = (browser.submit(Forms(page).find("/actions/profile/language"),
                                       language=locale)
                        if index == 1 else enhanced_switch(browser, page, envelope(
                            page, "/sessions/review-whole-game", {
                                "objective": ["complete_settlement"],
                                "requested_worlds": ["1"], "random_seed": ["7"],
                            }), locale))
            assert response[0] == 303
            page = follow(browser, response)
        message = text(locale, "validation.rollout.required_" + missing[0])
        assert page.count(message) == 1
        assert 'class="error-summary"' not in page
        assert text(locale, "validation.summary.heading") not in page
        assert text(locale, "validation.recorded_review.invalid_fields") not in page
        assert page.count(text(locale, "rollout.retained")) == 1
        assert text(locale, "rollout.objective.played_game_goal") in page
        values = Forms(page).find("/sessions/review-whole-game")["values"]
        assert values == {**form["values"], "objective": "complete_settlement"}
        tree = Hierarchy(page)
        target = next(node for node in tree.nodes
                      if node["attrs"].get("name") == "analysis_" + missing[0])
        assert target["tag"] == "input" and "autofocus" in target["attrs"]
        assert not any(node["tag"] == "details" for node in target["parents"])
        assert any(message in tree.by_id(identity)["text"]
                   for identity in target["attrs"]["aria-describedby"].split())
        assert context.rollout_execution is retained and context.rollout_review_source is source
        for name, expected in (("request", request_bytes), ("result", result_bytes)):
            assert browser.request("GET", f"/sessions/downloads/rollout-{name}.json")[2] == expected
        assert context.path.read_bytes() == saved and checkpoint.to_dict() == frozen
    assert outcomes == []
    if len(missing) == 2:
        response = browser.submit(Forms(page).find("/sessions/review-whole-game"),
                                  analysis_bid_value="18")
        assert response[0] == 400
        page = response[2].decode()
        assert page.count(text("en", "validation.rollout.required_matadors")) == 1
        response = enhanced_switch(browser, page, envelope(
            page, "/sessions/review-whole-game", {"analysis_bid_value": ["18"]}), "de")
        assert response[0] == 303
        page = follow(browser, response)
        values = Forms(page).find("/sessions/review-whole-game")["values"]
        assert values["analysis_bid_value"] == "18" and values["analysis_matadors"] == ""
        assert outcomes == [] and context.rollout_execution is retained
    monkeypatch.setattr(execution_module, "execute", real_execute)
    monkeypatch.setattr(core, "build_compatible_search_world_space", real_space)
    supplements = {name: 18 if name == "bid_value" else 1 for name in missing}
    response = browser.submit(Forms(page).find("/sessions/review-whole-game"), **{
        "analysis_" + name: str(value) for name, value in supplements.items()})
    assert response[0] == 303, response[2].decode()
    new = context.rollout_execution
    assert new is not retained and len(outcomes) == 1
    root = json.loads(new.request_json_bytes)
    derivation = root["whole_game_rollout_derivation"]
    assert derivation["supplements"] == supplements
    assert derivation["original_request"] == checkpoint.request.to_dict()
    assert derivation["effective_declaration"] == root["game_declaration"]
    result = json.loads(new.result_json_bytes)["document"]
    assert result["whole_game_rollout_result"]["objective"] == "complete_settlement"
    assert result["whole_game_rollout_result"]["status"] == "complete"
    replayed = execute(parse_request(root)).result.to_dict()["document"]
    assert without_time(replayed["whole_game_rollout_result"]) == without_time(
        result["whole_game_rollout_result"])
    assert replayed["whole_game_rollout_derivation"] == result["whole_game_rollout_derivation"]
    for name, expected in (("request", new.request_json_bytes), ("result", new.result_json_bytes)):
        assert browser.request("GET", f"/sessions/downloads/rollout-{name}.json")[2] == expected
    monkeypatch.setattr(execution_module, "execute", forbidden)
    for locale in ("de", "en"):
        assert browser.submit(Forms(browser.page()).find("/actions/profile/language"),
                              language=locale)[0] == 303
        page = browser.page()
        caption = text(locale, "rollout.manual_inputs", values="; ".join(
            text(locale, "rollout.analysis_" + name) + ": " + str(value)
            for name, value in supplements.items()))
        assert page.count(caption) == 1
        assert text(locale, "rollout.source") not in page
        assert context.rollout_execution is new
        assert context.path.read_bytes() == saved and checkpoint.to_dict() == frozen
    assert retained.request_json_bytes == request_bytes
    assert retained.result_json_bytes == result_bytes


def test_supported_second_trick_settlement_uses_legitimate_frozen_inputs(localized_server):
    context, checkpoint = activate_saved_opening(
        localized_server, decision_trick=2, actual="C7", bid_value=18, matadors=1)
    saved, frozen = context.path.read_bytes(), checkpoint.to_dict()
    browser = Browser(localized_server)
    response = browser.submit(rollout_form(browser), settings_mode="custom", requested_worlds="1",
                              random_seed="7")
    assert response[0] == 303, response[2].decode()
    execution = context.rollout_execution
    root = execution.request.to_dict()["document"]
    assert rollout_declaration(root) == rollout_declaration(
        checkpoint.request.to_dict()["document"])
    result = execution.result.result.document["whole_game_rollout_result"]
    assert result["status"] == "complete" and result["objective"] == "complete_settlement"
    assert result["completed_common_worlds"] == 1 and result["ranked_cards"]
    assert all(row["total_local_game_score"] is not None for row in result["candidates"])
    assert context.rollout_notice is None
    assert context.path.read_bytes() == saved and checkpoint.to_dict() == frozen


def test_supplement_field_errors_are_inline_and_safe_values_survive_language(localized_server,
                                                                          monkeypatch):
    context, checkpoint = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    assert browser.submit(rollout_form(browser), objective="played_game_goal",
                          settings_mode="custom", requested_worlds="1")[0] == 303
    prior = context.rollout_execution
    saved, frozen = context.path.read_bytes(), checkpoint.to_dict()
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid manual inputs must not evaluate")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    for value in ("", "0", "-18", "18.5", "true", "9" * 22):
        response = browser.submit(rollout_form(browser), objective="complete_settlement",
                                  analysis_bid_value=value)
        assert response[0] == 400
        page = response[2].decode()
        for locale in ("en", "de", "en"):
            response = browser.submit(Forms(page).find("/actions/profile/language"),
                                      language=locale)
            assert response[0] == 303
            page = browser.page()
            reason = "required_bid_value" if not value else "invalid_bid"
            assert page.count(text(locale, "validation.rollout." + reason)) == 1
            assert 'class="error-summary"' not in page
            assert Forms(page).find("/sessions/review-whole-game")["values"][
                "analysis_bid_value"] == value
            assert context.rollout_execution is prior
            assert context.path.read_bytes() == saved and checkpoint.to_dict() == frozen


@pytest.mark.parametrize("game_type,invalid", [("clubs", "12"), ("grand", "5")])
def test_matador_supplement_uses_existing_count_convention(localized_server, monkeypatch,
                                                        game_type, invalid):
    activate_saved_defender_decision(localized_server, bid_value=18, game_type=game_type)
    browser = Browser(localized_server)
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid matadors must not evaluate")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    for value in (invalid, "-2", "0", "without 2"):
        response = browser.submit(rollout_form(browser), objective="complete_settlement",
                                  analysis_matadors=value)
        assert response[0] == 400
        reason = "invalid_matadors_grand" if game_type == "grand" else "invalid_matadors_suit"
        assert text("en", "validation.rollout." + reason) in response[2].decode()


def test_known_values_and_unrelated_facts_cannot_be_submitted(localized_server, monkeypatch):
    context, _ = activate_saved_opening(localized_server, bid_value=18)
    browser = Browser(localized_server)
    form = rollout_form(browser)
    assert not {"analysis_bid_value", "analysis_matadors"} & form["values"].keys()
    saved = context.path.read_bytes()
    def forbidden(*args, **kwargs):
        raise AssertionError("Overwrites and factual edits must not execute")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    for field in ("analysis_bid_value", "analysis_matadors", "bid_value", "game_declaration",
                  "hand", "declarer_points", "original_request", "whole_game_rollout_derivation"):
        response = browser.submit(form, objective="complete_settlement", **{field: "18"})
        assert response[0] == 400
        key = "known_input" if field.startswith("analysis_") else "invalid_fields"
        assert text("en", "validation.rollout." + key) in response[2].decode()
        assert context.path.read_bytes() == saved


def test_switch_back_to_played_goal_drops_manual_facts(localized_server):
    context, checkpoint = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    assert browser.submit(rollout_form(browser), settings_mode="custom", requested_worlds="1",
                          objective="complete_settlement", analysis_bid_value="18")[0] == 303
    supplemented = context.rollout_execution
    form = rollout_form(browser)
    assert form["values"]["analysis_bid_value"] == "18"
    assert browser.submit(form, objective="played_game_goal")[0] == 303
    root = context.rollout_execution.request.to_dict()["document"]
    assert root["whole_game_rollout_derivation"]["version"] == 1
    assert "supplements" not in root["whole_game_rollout_derivation"]
    assert root["game_declaration"] == checkpoint.request.to_dict()["document"]["game_declaration"]
    assert supplemented.request.document["game_declaration"]["bid_value"] == 18
    assert text("en", "rollout.supplemented_source") not in browser.page()


def test_manual_values_are_bound_to_one_decision_form(localized_server):
    from whole_game_review_fixtures import saved_opening

    import skatmind.api.v1.session as session_api
    from skatmind.app_web.session_frontend import import_guided_session_v1

    _, first = saved_opening()
    state, second = saved_opening(decision_trick=2, actual="C7")
    app = localized_server.app_context
    document = session_api.build_session_persistence_document(
        state, decision_checkpoints=(first, second)).value
    context = import_guided_session_v1(app.managed_stateful.root("sessions"),
                                       handle="b" * 64, document=document.to_dict())
    app.managed_stateful.activate_session(context)
    browser = Browser(localized_server)
    form = Forms(browser.page()).find("/sessions/review-whole-game", index=1)
    response = browser.submit(form, settings_mode="custom", objective="complete_settlement",
                              requested_worlds="1",
                              analysis_bid_value="18")
    assert response[0] == 303, response[2].decode()
    forms = Forms(browser.page())
    assert forms.find("/sessions/review-whole-game", index=0)["values"]["analysis_bid_value"] == ""
    second_values = forms.find("/sessions/review-whole-game", index=1)["values"]
    assert second_values["analysis_bid_value"] == "18"


def test_null_settlement_requests_only_missing_bid(localized_server):
    from skatmind.app_web.session_batch import plan
    from skatmind.whole_game_rollout_contracts import WholeGameRolloutSettingsV1

    active, _ = activate_saved_defender_decision(localized_server, bid_value=None, game_type="null")
    settings = WholeGameRolloutSettingsV1(random_seed=0, objective="complete_settlement",
                                          requested_worlds=1, wall_clock_timeout_ms=30000)
    _, (blocked,) = plan(active, settings, {})
    assert blocked[2] == "validation.rollout.missing_bid" and blocked[-1] is None
    _, (available,) = plan(active, settings, {"bid_value": 18})
    assert available[2] is None
    assert dict(available[-1].document["whole_game_rollout_derivation"]["supplements"]) == {
        "bid_value": 18}
    browser = Browser(localized_server)
    form = rollout_form(browser)
    assert "analysis_bid_value" in form["values"] and "analysis_matadors" not in form["values"]
    response = browser.submit(form, settings_mode="custom", objective="complete_settlement",
                              requested_worlds="1")
    assert response[0] == 400
    assert text("en", "validation.rollout.required_bid_value") in response[2].decode()
    form = Forms(response[2].decode()).find("/sessions/review-whole-game")
    assert browser.submit(form, settings_mode="custom", analysis_bid_value="18",
                          requested_worlds="1")[0] == 303


def test_reloaded_whole_game_selection_is_stale_without_execution(localized_server, monkeypatch):
    from skatmind.app_web.session_frontend import reload_guided_session_v1
    context, _ = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    form = rollout_form(browser)
    reload_guided_session_v1(context)
    def forbidden(*args, **kwargs):
        raise AssertionError("A stale form must not execute")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    response = browser.submit(form, objective="complete_settlement")
    assert response[0] == 409
    page = response[2].decode()
    assert text("en", "validation.recorded_review.selection") in page
    assert text("en", "validation.rollout.missing_bid") not in page
    fresh = Forms(page).find("/sessions/review-whole-game")["values"]
    assert fresh["decision_selection"] != form["values"]["decision_selection"]
    assert fresh["objective"] == "complete_settlement"
    assert context.rollout_execution is None


def test_tied_primary_summary_http_languages_and_retained_download_identity(
    localized_server, monkeypatch,
):
    import skatmind.api.v1.session.files as files
    import skatmind.recommendation_workflow as workflow
    from skatmind.api.v1.schema_validation import validate_output_document

    context, checkpoint = activate_saved_opening(localized_server, complete=True, actual="C7")
    browser = Browser(localized_server)
    saved, frozen = context.path.read_bytes(), checkpoint.to_dict()
    # Only the candidate fixture is synthetic; POST, source binding, public output
    # validation, retained execution, rendering and downloads use the real path.
    monkeypatch.setattr(workflow, "evaluate_whole_game_rollout_v1", synthetic_tied_rollout)
    assert browser.submit(rollout_form(browser), objective="played_game_goal",
                          settings_mode="custom", requested_worlds="100")[0] == 303
    retained, source = context.rollout_execution, context.rollout_review_source
    document = retained.result.result.to_dict()["document"]
    validate_output_document(document)
    result = document["whole_game_rollout_result"]
    assert result["recommended_card"] == document["recommendation"]["card"] == "C9"
    assert result["tied_best_cards"] == ["C9", "C8", "C7"]
    assert document["whole_game_rollout_comparison"]["actual_card"] == "C7"
    request_bytes, result_bytes = retained.request_json_bytes, retained.result_json_bytes

    def forbidden(*args, **kwargs):
        raise AssertionError("Passive rendering must not execute or save")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    monkeypatch.setattr(workflow, "evaluate_whole_game_rollout_v1", forbidden)
    monkeypatch.setattr(files, "save_session_file", forbidden)
    for locale in ("de", "en"):
        assert browser.submit(Forms(browser.page()).find("/actions/profile/language"),
                              language=locale)[0] == 303
        page = browser.page()
        summary = primary_summary(page, prefix="rollout-result")
        cards = ", ".join(card_name(locale, card) + f" ({card})" for card in ["C9", "C8", "C7"])
        assert f'<dt>{text(locale, "rollout.recommended_plural")}</dt><dd>{cards}</dd>' in summary
        played = text(locale, "rollout.played_tied", card=card_name(locale, "C7") + " (C7)")
        assert f'<dt>{text(locale, "rollout.played")}</dt><dd>{played}</dd>' in summary
        assert page.index(summary) < page.index('class="result-table-wrap candidate-comparison"')
        assert text(locale, "rollout.recommended") not in page
        assert text(locale, "rollout.comparison.equal_complete_objective") in page
        assert '<details class="technical-details">' in page
        assert browser.request("GET", "/sessions/downloads/rollout-request.json")[2] == (
            request_bytes)
        assert browser.request("GET", "/sessions/downloads/rollout-result.json")[2] == result_bytes
        assert context.rollout_execution is retained and context.rollout_review_source is source
        assert retained.result.result.to_dict()["document"] == document
        assert context.path.read_bytes() == saved and checkpoint.to_dict() == frozen


def test_real_post_derived_root_dual_downloads_and_passive_languages(localized_server, monkeypatch):
    context, checkpoint = activate_saved_opening(localized_server, complete=True)
    browser = Browser(localized_server)
    saved, frozen = context.path.read_bytes(), checkpoint.request.to_dict()
    legacy_form = Forms(browser.page()).find("/sessions/review-decision")
    assert browser.submit(legacy_form)[0] == 303
    legacy = context.execution
    form = rollout_form(browser)
    status, headers, body = browser.submit(form, objective="played_game_goal",
                                           settings_mode="custom", requested_worlds="2",
                                           random_seed="7")
    assert status == 303, body.decode()
    assert headers["location"] == "/sessions/current#session-rollout-result"
    retained = context.rollout_execution
    assert context.execution is legacy
    root = json.loads(retained.request_json_bytes)
    unchanged = {k: v for k, v in root.items() if k not in {
        "recommendation_method", "whole_game_rollout_settings", "whole_game_rollout_derivation",
        "analysis_mode", "actual_card_played"}}
    assert unchanged == {k: v for k, v in frozen["document"].items() if k != "analysis_mode"}
    assert root["actual_card_played"] == "CJ"
    assert root["whole_game_rollout_derivation"]["source_revision"] == checkpoint.source_revision
    assert root["whole_game_rollout_settings"]["random_seed"] == 7
    public = retained.result.result.document["whole_game_rollout_result"]
    assert public["status"] == "complete" and public["completed_common_worlds"] == 2
    # Exported bytes are genuine public Requests, not a browser-only envelope.
    repeated = execute(parse_request(root)).result.to_dict()["document"][
        "whole_game_rollout_result"]
    assert without_time(json.loads(retained.result_json_bytes)["document"][
        "whole_game_rollout_result"]) == without_time(repeated)
    def forbidden(*args, **kwargs):
        raise AssertionError("Passive action must not execute or save")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    import skatmind.api.v1.session.files as files
    monkeypatch.setattr(files, "save_session_file", forbidden)
    for language in ("de", "en"):
        form = Forms(browser.page()).find("/actions/profile/language")
        assert browser.submit(form, language=language)[0] == 303
        page = browser.page()
        assert text(language, "rollout.heading") in page
        assert text(language, "rollout.all_succeeded", candidates=10, samples=2,
                    goal=text(language, "rollout.goal.played_game_goal")) in page
        assert 'value="7"' in page
        assert 'class="result-table-wrap candidate-comparison"' in page
        for name, expected in (("request", legacy.request_json_bytes),
                               ("result", legacy.result_json_bytes),
                               ("rollout-request", retained.request_json_bytes),
                               ("rollout-result", retained.result_json_bytes)):
            assert browser.request("GET", f"/sessions/downloads/{name}.json")[2] == expected
    assert json.loads(retained.result_json_bytes) == serialize_result(retained.result)
    assert context.path.read_bytes() == saved and checkpoint.request.to_dict() == frozen


def test_missing_settlement_and_rejected_attempt_retain_completed_output(localized_server):
    context, _ = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    assert browser.submit(rollout_form(browser), objective="played_game_goal",
                          settings_mode="custom", requested_worlds="1")[0] == 303
    retained, source = context.rollout_execution, context.rollout_review_source
    form = rollout_form(browser)
    status, _, content = browser.submit(form, objective="complete_settlement")
    assert status == 400
    page = content.decode()
    assert text("en", "validation.rollout.required_bid_value") in page
    assert text("en", "rollout.retained") in page
    assert context.rollout_execution is retained and context.rollout_review_source is source
    for extra, reason in (({"actual_card_played": "SA"}, "invalid_fields"),
                          ({"request": "{}"}, "invalid_fields"),
                          ({"objective": "win"}, "invalid_objective"),
                          ({"objective": ["played_game_goal", "complete_settlement"]},
                           "invalid_fields"),
                          ({"requested_worlds": "1001"}, "invalid_requested_worlds"),
                          ({"random_seed": "-1"}, "invalid_random_seed"),
                          ({"max_card_transitions": "999999"}, "invalid_fields")):
        response = browser.submit(form, **extra)
        assert response[0] == 400
        assert text("en", "validation.rollout." + reason) in response[2].decode()
        assert text("en", "validation.recorded_review.invalid_fields") not in response[2].decode()
        assert context.rollout_execution is retained
    response = browser.submit(form, decision_selection="f" * 64)
    assert response[0] == 409
    assert text("en", "validation.recorded_review.selection") in response[2].decode()
    response = browser.submit(form, decision_selection="invalid")
    assert response[0] == 400
    assert text("en", "validation.rollout.invalid_selection") in response[2].decode()
    legacy = Forms(browser.page()).find("/sessions/review-decision")
    response = browser.submit(legacy, objective="played_game_goal")
    assert response[0] == 400
    assert text("en", "validation.recorded_review.invalid_fields") in response[2].decode()
    context.path.write_bytes(b"{}\n")
    assert browser.request("GET", "/sessions/downloads/rollout-result.json")[0] == 409
    assert context.rollout_execution is context.execution is None


@pytest.mark.parametrize("objective,status", [
    ("played_game_goal", 303), ("complete_settlement", 400), ("complete_settlement", 303)])
def test_out_of_order_rollout_publication_is_source_and_attempt_owned(
    localized_server, monkeypatch, objective, status,
):
    context, _ = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    form = rollout_form(browser)
    entered, release = Event(), Event()
    real = execution_module.execute
    calls = 0
    def blocked(request, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            assert release.wait(30)
        return real(request, **kwargs)
    monkeypatch.setattr(execution_module, "execute", blocked)
    with ThreadPoolExecutor(max_workers=2) as pool:
        prior = pool.submit(browser.submit, form, objective="played_game_goal",
                            settings_mode="custom", requested_worlds="1", random_seed="1")
        assert entered.wait(30)
        # This would deadlock if the global or Session lock covered evaluation.
        extra = {"analysis_bid_value": "18"} if objective == "complete_settlement" and (
            status == 303) else {}
        response = browser.submit(form, settings_mode="custom", requested_worlds="1",
            random_seed="2",
            objective=objective,
                                  **extra)
        assert response[0] == status
        latest = context.rollout_execution
        release.set()
        assert prior.result(timeout=30)[0] == 409
    assert context.rollout_execution is latest
    if status == 303:
        assert latest.request.document["whole_game_rollout_settings"]["random_seed"] == 2
    else:
        assert latest is None


@pytest.mark.parametrize("change", ["reload", "retire", "file"])
@pytest.mark.parametrize("supplemented", [False, True])
def test_inflight_context_or_file_change_cannot_publish(localized_server, monkeypatch, change,
                                                      supplemented):
    from skatmind.app_web.managed_item_discovery import discover_managed_items_v1
    from skatmind.app_web.session_frontend import open_guided_session_v1, reload_guided_session_v1
    context, _ = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    form = rollout_form(browser)
    entered, release = Event(), Event()
    real = execution_module.execute
    def blocked(request, **kwargs):
        entered.set()
        assert release.wait(30)
        return real(request, **kwargs)
    monkeypatch.setattr(execution_module, "execute", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        extra = {"objective": "complete_settlement", "analysis_bid_value": "18"} if (
            supplemented) else {"objective": "played_game_goal"}
        future = pool.submit(browser.submit, form, settings_mode="custom", requested_worlds="1",
                             **extra)
        assert entered.wait(30)
        if change == "reload":
            reload_guided_session_v1(context)
        elif change == "retire":
            discovery = discover_managed_items_v1(
                context.category_root, family="sessions", generation=1)
            replacement = open_guided_session_v1(context.category_root, discovery.entries[0])
            localized_server.app_context.managed_stateful.activate_session(replacement)
        else:
            context.path.write_bytes(b"{}\n")
        release.set()
        assert future.result(timeout=30)[0] == 409
    assert context.rollout_execution is None
    assert localized_server.app_context.managed_stateful.active_session.rollout_execution is None


def test_interrupted_real_core_and_executor_failure_keep_previous_bytes(
    localized_server, monkeypatch,
):
    import skatmind.recommendation_workflow as workflow
    from skatmind.errors import SkatMindValidationError
    context, _ = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    assert browser.submit(rollout_form(browser), objective="played_game_goal",
                          settings_mode="custom", requested_worlds="1")[0] == 303
    retained = context.rollout_execution
    real = workflow.evaluate_whole_game_rollout_v1
    def timed_out(view, settings):
        ticks = iter(range(0, 100000, 31))
        return real(view, settings, clock=lambda: next(ticks))
    monkeypatch.setattr(workflow, "evaluate_whole_game_rollout_v1", timed_out)
    response = browser.submit(rollout_form(browser), settings_mode="custom", requested_worlds="1")
    assert response[0] == 400
    assert text("en", "validation.rollout.incomplete_attempt") in response[2].decode()
    assert text("en", "validation.recorded_review.invalid_fields") not in response[2].decode()
    assert context.rollout_notice.reason == "wall_clock_timeout"
    assert context.rollout_execution is retained
    def failed(*args, **kwargs):
        raise SkatMindValidationError("Synthetic rejected execution")
    monkeypatch.setattr(execution_module, "execute", failed)
    response = browser.submit(rollout_form(browser), settings_mode="custom", requested_worlds="1",
                              objective="complete_settlement", analysis_bid_value="18")
    assert response[0] == 400
    assert text("en", "validation.rollout.execution_failed") in response[2].decode()
    assert text("en", "validation.recorded_review.invalid_fields") not in response[2].decode()
    assert context.rollout_execution is retained
    assert browser.request("GET", "/sessions/downloads/rollout-result.json")[2] == (
        retained.result_json_bytes)


def test_enhanced_language_return_preserves_rollout_view_and_unsent_settings(
    localized_server, monkeypatch,
):
    from test_language_view_continuity import return_data
    from test_match_recording_recovery_web import follow
    from test_task_first_language_preservation import enhanced_switch, envelope

    context, _ = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    assert browser.submit(rollout_form(browser), objective="played_game_goal",
                          settings_mode="custom", requested_worlds="1")[0] == 303
    retained, document = context.rollout_execution, context.document
    def forbidden(*args, **kwargs):
        raise AssertionError("Language return must not execute")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    page = browser.page()
    for locale in ("de", "en"):
        value = json.loads(envelope(page, "/sessions/review-whole-game", {
            "random_seed": ["99"], "requested_worlds": ["5"],
            "objective": ["complete_settlement"],
        }))
        value["view"] = {"anchor": "id:session-rollout-result", "offset": -120,
                         "x": 0, "focus": locale}
        response = enhanced_switch(browser, page, json.dumps(value), locale)
        assert response[0] == 303
        page = follow(browser, response)
        assert return_data(page)["view"] == value["view"]
        values = Forms(page).find("/sessions/review-whole-game")["values"]
        assert (values["random_seed"], values["requested_worlds"], values["objective"]) == (
            "99", "5", "complete_settlement")
        assert context.rollout_execution is retained and context.document is document


def test_passive_clarity_rendering_preserves_an_old_export_explanation(
    localized_server, monkeypatch,
):
    from dataclasses import replace

    import skatmind.api.v1.session.files as files
    from skatmind.api.v1 import ExecutionResultV1
    from skatmind.api.v1.schema_validation import validate_output_document
    from skatmind.app_web.json_transfer import canonical_frontend_json_bytes_v1

    context, checkpoint = activate_saved_opening(localized_server)
    browser = Browser(localized_server)
    assert browser.submit(rollout_form(browser), objective="played_game_goal",
                          settings_mode="custom", requested_worlds="1")[0] == 303
    executed = context.rollout_execution
    old_document = executed.result.result.to_dict()["document"]
    old_text = ("No post-game review decision quality is available because "
                "immediate analysis is unavailable.")
    old_document["post_game_review_summary"]["decision_explanation"] = old_text
    validate_output_document(old_document)
    old_result = ExecutionResultV1(result=replace(executed.result.result, document=old_document))
    # Simulate a valid previously retained producer Result, never alter a saved file.
    retained = replace(executed, result=old_result,
        result_json_bytes=canonical_frontend_json_bytes_v1(serialize_result(old_result)))
    context.rollout_execution = retained
    source = context.rollout_review_source
    saved, frozen = context.path.read_bytes(), checkpoint.to_dict()
    def forbidden(*args, **kwargs):
        raise AssertionError("Passive rendering must not execute or save")
    monkeypatch.setattr(execution_module, "execute", forbidden)
    monkeypatch.setattr(files, "save_session_file", forbidden)
    for locale in ("de", "en"):
        page = browser.page()
        response = browser.submit(Forms(page).find("/actions/profile/language"), language=locale)
        assert response[0] == 303
        page = browser.page()
        ties = old_document["whole_game_rollout_result"]["tied_best_cards"]
        label = text(locale, "rollout.recommended_plural" if len(ties) > 1
                     else "rollout.recommended")
        cards = ", ".join(card_name(locale, card) + f" ({card})" for card in ties)
        assert f'<dt>{label}</dt><dd>{cards}</dd>' in primary_summary(page, prefix="rollout-result")
        assert text(locale, "rollout.calculation_details") in page
        assert '<details class="technical-details">' in page
        assert 'class="recorded-review-source"' in page and 'href="#recorded-decision-1"' in page
        assert browser.request("GET", "/sessions/downloads/rollout-request.json")[2] == (
            retained.request_json_bytes)
        assert browser.request("GET", "/sessions/downloads/rollout-result.json")[2] == (
            retained.result_json_bytes)
        assert old_text in retained.result_json_bytes.decode()
        assert context.rollout_execution is retained and context.rollout_review_source is source
        assert context.path.read_bytes() == saved and checkpoint.to_dict() == frozen
