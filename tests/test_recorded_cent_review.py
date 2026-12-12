import re
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction

import pytest
from test_accounting_web import game_form, historical_round, open_form
from test_cent_live_web import declare, prepare_opening
from test_event_context_web import native_submit
from test_frontend_language_switching import localized_server
from test_match_recording_recovery_web import follow
from test_session_recorded_review_web import Browser, Forms
from test_whole_game_rollout_workflow import without_time
from whole_game_review_fixtures import activate_saved_defender_decision, saved_opening
from whole_game_rollout_oracle import synthetic_view

from skatmind.accounting_store import (
    ACCOUNTING_FILENAME,
    append_accounting,
    load_accounting,
    save_accounting,
)
from skatmind.api.v1 import ExecutionOptionsV1, execute
from skatmind.api.v1.schema_validation import validate_input_document, validate_output_document
from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.cent_continuity import entries_for
from skatmind.app_web.session_batch import progress_file
from skatmind.app_web.session_recorded_cent import recorded_cent_authority
from skatmind.app_web.session_recorded_review import (
    RecordedDecisionReviewConflictError,
    execute_recorded_session_decision_v1,
    project_recorded_session_decisions_v1,
)
from skatmind.app_web.stateful_localization import card_name
from skatmind.automatic_session_rollout_validation import validate_native_rollout
from skatmind.game_declaration import GameDeclaration
from skatmind.live_cent import LiveCentTerms
from skatmind.recorded_cent import CENT_OBJECTIVE, RecordedCentContext
from skatmind.session_rollout_review import derive_session_rollout_review_request_v1
from skatmind.whole_game_rollout import cent_rollout_candidates, evaluate_whole_game_rollout_v1
from skatmind.whole_game_rollout_contracts import (
    WholeGameRolloutCandidateV1,
    WholeGameRolloutSettingsV1,
)
from skatmind.whole_game_rollout_workflow import compare_rollout_actual

__all__ = ["localized_server"]
SETTINGS = WholeGameRolloutSettingsV1(objective=CENT_OBJECTIVE, random_seed=0,
                                      requested_worlds=25, wall_clock_timeout_ms=5000)
TERMS = LiveCentTerms(("alice", "bob", "carol"), "1/2", True)


def fraction(row):
    amount = row["expected_personal_eur"]
    return Fraction(amount["numerator"], amount["denominator"])


def prepare_declarer(server):
    browser, active = prepare_opening(server, enable=False)
    assert declare(browser)[0] == 303
    browser.command("record_play", card="HJ")
    return browser, active


def comparison_table(page, basis, best, best_amount, played, played_amount):
    table, = re.findall(r'<table class="cent-comparison">(.*?)</table>', page)
    assert table.count(basis) == 1 and " · " not in table
    assert "Comparison objective" not in table
    assert not re.search(r'<(?:a|button|input)\b|tabindex=', table)
    recommended_row, played_row = re.findall(r'<tr>(.*?)</tr>', table)
    for row, role, cards, amount in ((recommended_row, "Recommended", best, best_amount),
                                     (played_row, "Played", (played,), played_amount)):
        assert f'<th scope="row">{role}</th>' in row
        assert re.findall('role="img" aria-label="([^"]+)"', row) == [
            card_name("en", card) for card in cards]
        assert re.findall(r'<td class="cent-amount">([^<]+)</td>', row) == [amount]
    return table


def test_native_declarer_comparison_original_batch_reuse_and_learning(
        localized_server, capsys, monkeypatch):
    browser, active = prepare_declarer(localized_server)
    app = localized_server.app_context
    accounting = app.managed_home.root / ACCOUNTING_FILENAME
    before = active.path.read_bytes(), accounting.read_bytes()
    form = Forms(browser.page("/sessions/decisions")).find("/sessions/review-whole-game")
    assert form["values"]["objective"] == CENT_OBJECTIVE
    bad = browser.submit(form, settings_mode="custom", random_seed="bad",
                         objective="played_game_goal")
    assert bad[0] == 400
    assert Forms(bad[2].decode()).find(form["action"])["values"]["objective"] == "played_game_goal"
    form = Forms(browser.page("/sessions/decisions")).find(form["action"])
    page = follow(browser, browser.submit(form, objective=CENT_OBJECTIVE, analysis_effort="quick",
                                          settings_mode="ordinary", random_seed="0"))
    direct = comparison_table(page, "Expected net return", ("HQ",), "€-1.7212", "HJ", "€-1.79")
    assert active.evidence_notice[1] == "saved"
    original = active.evidence_notice[2]
    request = active.rollout_execution.request.to_dict()["document"]
    result = active.rollout_execution.result.result.to_dict()["document"]
    validate_input_document(request)
    validate_output_document(result)
    from skatmind.cli.presentation.position import _print_whole_game_rollout
    _print_whole_game_rollout(result)
    console = capsys.readouterr().out
    assert "Expected personal EUR: net" in console and "point margin" not in console
    rows = result["whole_game_rollout_result"]
    assert rows["money_basis"] == "net" and rows["tied_best_cards"] == ["HQ"]
    actual = result["whole_game_rollout_comparison"]
    assert (actual["actual_card"], actual["status"]) == ("HJ", "lower_personal_return")
    assert actual["primary_success_count_gap"] is None
    assert actual["total_local_card_point_margin_gap"] is None
    candidates = {c["card"]: c for c in rows["candidates"]}
    assert candidates["HJ"]["local_success_count"] == 3 > candidates["HQ"]["local_success_count"]
    assert fraction(candidates["HQ"]) == Fraction("-1.7212")
    assert fraction(candidates["HJ"]) == Fraction("-1.79")
    for field in ("money_basis", "tariff", "settlement_counts", "expected_personal_eur"):
        changed = deepcopy(result)
        raw = changed["whole_game_rollout_result"]
        if field == "money_basis":
            raw[field] = "gross"
        elif field == "tariff":
            changed["whole_game_rollout_derivation"]["cent_context"][field] = "5"
        else:
            row = raw["candidates"][0]
            if field == "settlement_counts":
                row[field][0][1] += 1
            else:
                row[field]["numerator"] += 1
        with pytest.raises(ValueError):
            validate_native_rollout(request, changed)
    batch = "/sessions/game-review"
    form = Forms(browser.page(batch)).find(batch + "/start")
    assert form["values"]["objective"] == CENT_OBJECTIVE
    assert browser.submit(form, analysis_effort="quick")[0] == 303
    if worker := app.session_batch.worker:
        worker.thread.join(120)
    state = progress_file(app, active).read()
    assert state["phase"] == "finished" and state["refs"]["1:1"] == ["reused", original]
    overview = browser.page(batch + "/overview")
    table, = re.findall(r'<table class="cent-overview">(.*?)</table>', overview)
    assert "Expected net return" in table and " · " not in table
    assert re.findall('role="img" aria-label="([^"]+)"', table) == [
        card_name("en", card) for card in ("HJ", "HQ")]
    assert re.findall(r'<td class="cent-amount">([^<]+)</td>', table) == ["€-1.79", "€-1.7212"]
    generation = AutomaticMatchLearningServiceV1.open(app).update().generation
    assert original in generation.recipe.evidence_ids
    assert (active.path.read_bytes(), accounting.read_bytes()) == before
    originals = re.findall(r'href="(/sessions/saved-analyses/[0-9a-f]+)"',
                           browser.page("/sessions/saved-analyses"))
    assert len(originals) == 1
    with monkeypatch.context() as patch:
        patch.setattr("skatmind.app_web.execution.execute",
                      lambda *a, **kw: pytest.fail("Viewing an original executed analysis"))
        retained = browser.page(originals[0])
        assert comparison_table(retained, "Expected net return", ("HQ",), "€-1.7212",
                                "HJ", "€-1.79") == direct
        downloads = [browser.request("GET", originals[0] + "/" + k + ".json")[2]
                     for k in ("request", "result")]
        assert downloads == [active.rollout_execution.request_json_bytes,
                             active.rollout_execution.result_json_bytes]
    change_tariff(app.managed_home.root, "5")
    form = Forms(browser.page(batch)).find(batch + "/start")
    assert browser.submit(form, analysis_effort="quick")[0] == 303
    if worker := app.session_batch.worker:
        worker.thread.join(120)
    state = progress_file(app, active).read()
    assert state["phase"] == "finished" and state["cent_context"]["tariff"] == "5"
    assert state["refs"]["1:1"][0] == "computed" and state["refs"]["1:1"][1] != original
    assert downloads == [browser.request("GET", originals[0] + "/" + k + ".json")[2]
                         for k in ("request", "result")]


def test_previous_game_uses_original_rotation_and_individual_defender(localized_server):
    app = localized_server.app_context
    active, forced = activate_saved_defender_decision(localized_server, bid_value=18)
    historical_round(app, platform="in_person")
    browser = Browser(localized_server)
    form = Forms(browser.page("/sessions/decisions")).find("/sessions/review-whole-game")
    assert browser.submit(form, objective=CENT_OBJECTIVE)[0] == 200
    assert active.rollout_execution is active.evidence_notice is None
    browser.command("record_play", card="HJ")
    browser.command("record_play", card="SK")
    checkpoint = next(c for c in active.decision_checkpoints if c.decision_index == 4)
    assert checkpoint.source_revision > forced.source_revision
    page = follow(browser, native_submit(browser, game_form(browser.page(), 1),
                                        game_status="won", game_value="48"))
    follow(browser, native_submit(browser, open_form(page, 2)))
    second = app.managed_stateful.active_session
    assert recorded_cent_authority(second).context.game_position == 2
    owner = recorded_cent_authority(active)
    assert owner.context.game_position == 1
    assert owner.context.session_players == ("player-b", "player-c", "player-a")
    handle = next(e.summary.handle for e in entries_for(active.category_root)
                  if e.path == active.path)
    reopen = next(f for f in Forms(browser.page("/review/recorded")).forms
                  if f["action"] == "/review/open-recording" and f["values"]["handle"] == handle)
    follow(browser, browser.submit(reopen))
    active = app.managed_stateful.active_session
    view = project_recorded_session_decisions_v1(active)
    row = next(r for r in view.decisions if r.checkpoint == checkpoint)
    form = Forms(browser.page("/sessions/decisions/" + row.selection)).find(
        "/sessions/review-whole-game")
    assert form["values"]["objective"] == CENT_OBJECTIVE
    page = follow(browser, browser.submit(form, analysis_effort="quick"))
    comparison_table(page, "Expected return before fees", ("S9", "S8", "S7"),
                     "€0.1776", "SK", "€0.1584")
    assert active.evidence_notice[1] == "saved"
    document = active.rollout_execution.result.result.to_dict()["document"]
    result = document["whole_game_rollout_result"]
    assert len(result["ranked_cards"]) == 9
    assert result["tied_best_cards"] == ["S9", "S8", "S7"]
    assert view.decisions and result["status"] == "complete" and result["money_basis"] == "gross"
    assert all(fraction(c) == Fraction(c["total_local_game_score"], 200 * c["completed_samples"])
               for c in result["candidates"])


def change_tariff(root, tariff):
    journal = load_accounting(root)
    row, = journal.round_heads
    term, = row.context.terms
    term = replace(term, financial=replace(term.financial, cent_tariff=tariff))
    row = replace(row, context=replace(row.context, terms=(term,)))
    save_accounting(root, append_accounting(journal, row),
                    expected_fingerprint=journal.fingerprint, source_guard=lambda: True)


@pytest.mark.parametrize("stage", ["execution", "retention"])
def test_correction_during_execution_cannot_publish(localized_server, monkeypatch, stage):
    from skatmind.app_web import session_evidence_retention as retention
    from skatmind.app_web import session_recorded_review as review

    _, active = prepare_declarer(localized_server)
    app = localized_server.app_context
    root = app.managed_home.root
    owner, name = ((review, "execute_guided_frontend_review_v1") if stage == "execution"
                   else (retention, "build_session_capture_candidate"))
    operation = getattr(owner, name)
    def correct(*args, **kwargs):
        run = operation(*args, **kwargs)
        change_tariff(root, "5")
        change_tariff(root, "1/2")
        return run
    monkeypatch.setattr(owner, name, correct)
    row, = project_recorded_session_decisions_v1(active).decisions
    with pytest.raises(RecordedDecisionReviewConflictError):
        execute_recorded_session_decision_v1(app, active, selection=row.selection,
            rollout_settings=replace(SETTINGS, requested_worlds=1))
    assert active.evidence_notice is active.pending_evidence is None
    if stage == "execution":
        assert active.rollout_execution is None


def test_money_preserves_card_cutoff_when_suffix_hidden_deal_or_actual_changes():
    outputs = []
    for reverse, actual in ((False, "CJ"), (True, "C8")):
        state, checkpoint = saved_opening(complete=True, reverse_hidden=reverse, actual=actual)
        context = RecordedCentContext(
            round_id="round", session_id=state.session_id, game_position=1,
            binding_fingerprint="e" * 64, session_players=("player-a", "player-b", "player-c"),
            participants=TERMS.players, platform="in_person", tariff="1/2",
            accounting_rule="cent_pairwise_unverified_fees_v1")
        request = derive_session_rollout_review_request_v1(state=state, checkpoint=checkpoint,
            settings=replace(SETTINGS, requested_worlds=2), cent_context=context,
            supplements={"bid_value": 18})
        run = execute(request, options=ExecutionOptionsV1(include_provenance=True))
        ledger = run.field_provenance.result.to_dict()["ledger"]["entries"]
        path = "/whole_game_rollout_derivation/cent_context/tariff"
        entry = next(e for e in ledger if e["field_path"] == path)
        assert entry["available_from"] == "request_start"
        assert entry["source_references"][0]["field_path"] == path
        root = request.to_dict()["document"]
        derivation = root["whole_game_rollout_derivation"]
        assert derivation["original_request"] == checkpoint.request.to_dict()
        assert derivation["supplement_origin"] == "manual_analysis_input"
        assert run.result.document["whole_game_rollout_comparison"]["actual_card"] == actual
        outputs.append(without_time(run.result.to_dict()["document"]["whole_game_rollout_result"]))
    assert outputs[0] == outputs[1]


def test_money_ties_ignore_win_counts_and_round_fees_per_outcome():
    cards = ("CA", "C7")
    totals = {c: WholeGameRolloutCandidateV1(c, 2, wins, 0, 60, 120, 120, 10, 10)
              for c, wins in zip(cards, (2, 1), strict=True)}
    hist = {"CA": {24: 1, 36: 1}, "C7": {-36: 1, 96: 1}}
    gross = cent_rollout_candidates(totals, hist, replace(TERMS, provider_fees=False), "me")
    assert gross[0].comparison_key() == gross[1].comparison_key() == (Fraction("0.30"),)
    net = cent_rollout_candidates(totals, hist, TERMS, "me")
    # Fees: ceil(.72) + ceil(1.08) vs zero + ceil(2.88) cents.
    assert {row.expected_personal_eur.value for row in net} == {Fraction("0.285")}
    assert net[0].local_success_count != net[1].local_success_count


def test_bid_beyond_cent_accounting_limit_is_unavailable_without_sampling():
    view, _, _ = synthetic_view(seed=17, remaining=2, partial=0, declarer="right",
        public_players=("left", "right"), declaration=GameDeclaration("grand", bid_value=50000))
    result = evaluate_whole_game_rollout_v1(view, SETTINGS, cent=TERMS)
    assert (result.status, result.stop_reason) == ("unavailable", "unsupported_cent_settlement")
    assert result.work.sampled_worlds == 0 and not result.ranked_cards


def test_unbound_or_duplicate_recording_cannot_prepare_monetary_analysis(localized_server):
    from whole_game_review_fixtures import activate_saved_opening

    active, _ = activate_saved_opening(localized_server, bid_value=18)
    browser = Browser(localized_server)
    page = browser.page("/sessions/decisions")
    form = Forms(page).find("/sessions/review-whole-game")
    assert form["values"]["objective"] == "complete_settlement" and CENT_OBJECTIVE not in page
    status, _, error = browser.submit(form, objective=CENT_OBJECTIVE)
    assert status == 400 and b"Cent round binding" in error
    historical_round(localized_server.app_context, title="Cent Skat")
    active.path.with_name("duplicate.json").write_bytes(active.path.read_bytes())
    with pytest.raises(ValueError):
        recorded_cent_authority(active)
    assert active.rollout_execution is active.evidence_notice is None


@pytest.mark.parametrize("bid,reason", [
    (18, "completed"), (None, "missing_terminal_utility_inputs"), (60, "unsupported_null_overbid")])
def test_null_common_settlement_and_unavailable_boundaries(bid, reason):
    view, _, _ = synthetic_view(seed=17, remaining=2, partial=0, declarer="right",
        public_players=("left", "right"), declaration=GameDeclaration("null", bid_value=bid))
    view = replace(view, source="historical_decision_snapshot")
    result = evaluate_whole_game_rollout_v1(view, SETTINGS, cent=TERMS)
    assert result.stop_reason == reason
    if reason != "completed":
        assert not result.ranked_cards and "money_basis" not in result.to_dict()
        return
    assert result.to_dict()["money_basis"] == "gross"
    assert {c.expected_personal_eur.value for c in result.candidates} == {
        Fraction("-0.115"), Fraction("0.23")}
    comparison = compare_rollout_actual(result, result.ranked_cards[-1])
    assert comparison["status"] == "lower_personal_return"
    stopped = evaluate_whole_game_rollout_v1(view, replace(SETTINGS, max_card_transitions=1),
                                             cent=TERMS)
    assert stopped.status == "partial" and "money_basis" not in stopped.to_dict()
