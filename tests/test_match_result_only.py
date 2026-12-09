import re
from dataclasses import replace

import pytest
from event_context_fixtures import synthetic_context
from test_automatic_match_learning import save, setup_service
from test_frontend_language_switching import localized_server as _localized_server
from test_learning_corpus_catalog import _catalog
from test_learning_corpus_match_snapshot import _snapshot_for_workspace
from test_match_recording_recovery_web import follow, operation_form
from test_match_rollout_review import alex_workspace
from test_match_rollout_web import open_alex
from test_match_workspace_contracts import _definition, _seat_order
from test_session_recorded_review_web import Forms
from test_whole_match_web import labelled_path

from skatmind.app_web.automatic_match_learning import AutomaticMatchLearningServiceV1
from skatmind.app_web.stateful_localization import text
from skatmind.app_web.whole_match_plan import own_plays
from skatmind.app_web.whole_match_routes import OVERVIEW, PAGE
from skatmind.auction_money import recorded_table_score
from skatmind.capture_web.rendering import render_match_capture_web_page_v1
from skatmind.capture_web.state import build_match_capture_web_state_v1
from skatmind.event_context_contracts import CheckpointV1
from skatmind.event_context_projection import preparation_is_current_v1, prepare_event_context_v1
from skatmind.event_context_sources import build_recording_facts_v1
from skatmind.learning_corpus_persistence_codec import (
    build_learning_corpus_catalog_persistence_document_v1,
    resume_learning_corpus_catalog_document_v1,
)
from skatmind.match_workspace_contracts import create_match_workspace_v1
from skatmind.match_workspace_materialization import build_match_workspace_materialization_v1
from skatmind.match_workspace_operations import (
    mark_match_workspace_passed_deal_v1,
    set_match_workspace_result_only_v1,
)
from skatmind.match_workspace_persistence import load_match_workspace_file_v1
from skatmind.match_workspace_persistence_codec import (
    build_match_workspace_persistence_document_v1,
    resume_match_workspace_document_v1,
)


def enter(workspace, position, player, result, score, *, revision=None):
    return set_match_workspace_result_only_v1(workspace, match_position=position,
        expected_revision=workspace.revision if revision is None else revision,
        declarer_player_id=player, result=result, settled_game_value=score)


@pytest.mark.parametrize("player,result,score", [
    ("absent", "lost", -96), ("player-a", "won", -96), ("player-a", "lost", 96),
    ("player-a", "lost", 0), ("player-a", "passed", 48), ("player-a", "won", True),
    ("player-a", "won", 1.5), ("player-a", "lost", -50001), ("player-a", "won", 50001),
])
def test_invalid_result_is_atomic(player, result, score):
    workspace = create_match_workspace_v1(_definition())
    with pytest.raises(ValueError):
        enter(workspace, 1, player, result, score)
    assert workspace.revision == 0


@pytest.mark.parametrize("declarer", ["player-a", "player-b", "player-c"])
@pytest.mark.parametrize("score,result", [(48, "won"), (-96, "lost")])
def test_all_seats_and_chronological_result_only_prefix(declarer, score, result):
    workspace = create_match_workspace_v1(_definition())
    selected = workspace.match_definition.perspective_player_id
    own = selected == declarer
    points = (98 if own else 0) if score > 0 else (-146 if own else 40)
    for position in range(1, 4):
        workspace = enter(workspace, position, declarer, result, score).workspace
        assert recorded_table_score(workspace, position + 1) == (
            points * position, position if own and score < 0 else 0, 36 - position)
    doc = build_match_workspace_persistence_document_v1(workspace)
    facts = build_recording_facts_v1(doc, through_position=3, decision_position=3)
    assert not facts.decisions
    rows = zip(facts.outcomes, facts.signatures, strict=True)
    for index, (fact, signature) in enumerate(rows, 1):
        seat = _seat_order(workspace.match_definition, index).index(declarer)
        assert fact.settlement_score == score
        assert signature.trace_prefixes == ()
        only, = signature.declaration
        assert only.name == "declarer_seat"
        assert only.value == ("forehand", "middlehand", "rearhand")[seat]
    assert recorded_table_score(workspace, 1) == (0, 0, 36)
    assert recorded_table_score(workspace, 5) is None


def test_checkpoint_coverage_correction_and_frozen_prefix():
    workspace = create_match_workspace_v1(_definition())
    workspace = enter(workspace, 2, "player-b", "lost", -48).workspace
    doc = build_match_workspace_persistence_document_v1(workspace)
    context = replace(synthetic_context(doc, checkpoint=False), checkpoints=(CheckpointV1(
        through_position=2, personal_points=-106, own_losses=1, provenance="Synthetic list"),))

    def prefix(source, target=3):
        facts = build_recording_facts_v1(build_match_workspace_persistence_document_v1(source))
        return prepare_event_context_v1(context, (facts,), target=facts.source.source,
                                        game_position=target)

    partial = prefix(workspace)
    assert (partial.status, partial.personal_points, partial.own_losses) == ("ready", -106, 1)
    workspace = enter(workspace, 1, "player-a", "lost", -96).workspace
    agreed = prefix(workspace)
    assert (agreed.personal_points, agreed.own_losses, agreed.disagreements) == (-106, 1, ())
    workspace = enter(workspace, 3, "player-a", "won", 48).workspace
    assert prefix(workspace, 4).personal_points == -8
    assert enter(workspace, 1, "player-a", "lost", -96).status == "unchanged"
    assert enter(workspace, 1, "player-a", "won", 48, revision=1).status == "revision_conflict"
    workspace = enter(workspace, 1, "player-a", "won", 48).workspace
    conflict = prefix(workspace)
    disagreement, = conflict.disagreements
    assert (conflict.status, disagreement.derived_points, disagreement.derived_losses) == (
        "conflict", 138, 0)
    facts = build_recording_facts_v1(build_match_workspace_persistence_document_v1(workspace))
    assert not preparation_is_current_v1(agreed, context, (facts,))
    assert agreed.basis[0].fact.settlement_score == -96


def test_mixed_materialization_and_learning_restart(tmp_path):
    original = alex_workspace(count=3)
    for occupied in (1, 2):
        with pytest.raises(ValueError, match="position"):
            enter(original, occupied, "alex", "won", 50)
    workspace = enter(original, 3, "alex", "won", 50).workspace
    for position in range(4, 37):
        workspace = mark_match_workspace_passed_deal_v1(workspace, match_position=position,
            expected_revision=workspace.revision, game_timecode=None).workspace
    material = build_match_workspace_materialization_v1(workspace)
    slot = material.slot_materializations[2]
    assert slot.historical_materialization.unavailable_reason == "result_only"
    assert slot.training_source_materialization.unavailable_reason == "result_only"
    assert slot.decision_review_preparation is None
    assert material.historical_list_materialization.status == "unavailable"
    assert own_plays(workspace) == own_plays(original)
    doc, snapshot = _snapshot_for_workspace(workspace)
    assert len(snapshot.decision_references) == 3 and len(snapshot.game_references) == 1
    catalog = _catalog(snapshot, current=(snapshot,))
    entry, = catalog.match_snapshots
    assert (entry.empty_slot_count, entry.observed_game_count, entry.result_only_count,
            entry.passed_deal_count) == (0, 1, 1, 34)
    catalog_doc = build_learning_corpus_catalog_persistence_document_v1(catalog)
    assert resume_learning_corpus_catalog_document_v1(catalog_doc.to_dict()) == catalog_doc
    app, service = setup_service(tmp_path)
    path, saved = save(app, workspace=workspace)
    original_bytes = path.read_bytes()
    resumed = load_match_workspace_file_v1(path)
    assert resumed.document == saved and resumed.progress.complete_play_trace_count == 0
    assert resumed.progress.occupied_slot_count == 36 and resumed.progress.result_only_count == 1
    standalone = render_match_capture_web_page_v1(build_match_capture_web_state_v1(
        workspace, workspace_filename="synthetic.json", selected_position=3))
    assert "Alex · Won · +50" in standalone and "1 result only" in standalone
    assert "Replace with Passed Deal" not in standalone
    assert service.update().status == "prepared"
    assert type(service).open(app).update().status == "rebuilt"
    assert path.read_bytes() == original_bytes
    raw = doc.to_dict()
    raw["workspace"]["slots"][2]["match_workspace_slot_version"] = 1
    with pytest.raises(ValueError):
        resume_match_workspace_document_v1(raw)


@pytest.fixture
def localized_server(tmp_path):
    yield from _localized_server.__wrapped__(tmp_path)


def result_form(page):
    form, = (f for f in Forms(page).forms if f["values"].get("operation") == "set_result_only")
    return form


def test_native_entry_rejection_correction_and_mixed_review(localized_server):
    browser, path, _ = open_alex(localized_server)
    original = path.read_bytes()
    assert b'"result_only"' not in original
    form = result_form(browser.page("/matches/position/3"))
    assert path.read_bytes() == original
    status, _, raw = browser.submit(form, declarer_player_id="alex", result="lost",
                                    settled_game_value="+96")
    assert status == 400
    rejected = result_form(raw.decode())
    assert (rejected["values"]["settled_game_value"], rejected["values"]["result"],
            rejected["values"]["declarer_player_id"]) == ("+96", "lost", "alex")
    assert path.read_bytes() == original
    page = follow(browser, browser.submit(rejected, settled_game_value="-96"))
    assert "Result only" in page and "Lost · -96" in page
    saved = path.read_bytes()
    stale = browser.submit(form, declarer_player_id="alex", result="won", settled_game_value="48")
    assert stale[0] == 409
    assert path.read_bytes() == saved
    app = localized_server.app_context
    start = Forms(browser.page(PAGE)).find(PAGE + "/start")
    assert browser.submit(start, analysis_effort="quick", objective="played_game_goal")[0] == 303
    if worker := app.whole_match.worker:
        worker.thread.join(60)
    overview = browser.page(OVERVIEW)
    result_section = overview.partition('id="game-3"')[2].partition('</section>')[0]
    assert "Result only" in result_section and "<table" not in result_section
    original = labelled_path(overview, text("en", "saved_analysis.open")).split("/from-review/")[0]
    downloads = {route: browser.request("GET", route)[2] for route in re.findall(
        r'href="([^"]+/(?:request|result)\.json)"', browser.page(original))}
    assert len(downloads) == 2
    recorded = browser.page("/matches/review/2")
    response = browser.submit(operation_form(recorded, "analyze_decision"),
                              immediate_sample_count="1")
    assert response[0] == 303
    service = AutomaticMatchLearningServiceV1.open(app)
    updated = service.update()
    assert updated.status == "prepared"
    assert len(updated.generation.recipe.evidence_ids) == 2
    correction = result_form(browser.page("/matches/position/3"))
    follow(browser, browser.submit(correction, result="won", settled_game_value="48"))
    reopened = load_match_workspace_file_v1(path).document.workspace
    assert reopened.slots[2].result_only.settled_game_value == 48
    assert not service.update().generation.recipe.evidence_ids
    for route, expected in downloads.items():
        status, _, raw = browser.request("GET", route)
        assert status == 200 and raw == expected
    assert "No card decisions recorded." in browser.page("/matches/review/3")
    assert 'value="analyze_decision"' in browser.page("/matches/review/2")
