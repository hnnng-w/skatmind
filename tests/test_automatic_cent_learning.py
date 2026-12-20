"""Current Cent applicability, immutable originals and operation-scoped Learning authority."""

import os
from dataclasses import replace

import pytest
from test_accounting_web import game_form, native_submit, open_form, start
from test_auction_review_web import HAND as AUCTION_HAND
from test_automatic_session_web import install_session
from test_bidding_capture_web import bid_form, direct_choices
from test_frontend_language_switching import localized_server
from test_match_recording_recovery_web import follow
from test_pickup_review_web import HAND, pickup_form
from test_recorded_cent_review import SETTINGS, change_tariff, prepare_declarer
from test_session_recorded_review import selection
from test_session_recorded_review_web import Browser, Forms

from skatmind import automatic_learning_store as storage
from skatmind.accounting_store import (
    ACCOUNTING_FILENAME,
    append_accounting,
    load_accounting,
    save_accounting,
)
from skatmind.app_web.automatic_learning_controller import automatic_controller
from skatmind.app_web.context import AppWebContextV1
from skatmind.app_web.event_context_forms import supported_terms
from skatmind.app_web.saved_match_analyses import SELECTION_ROUTE
from skatmind.app_web.session_recorded_review import execute_recorded_session_decision_v1
from skatmind.mode_accounting import CENT_PAIRWISE_RULE
from skatmind.recorded_cent import CENT_OBJECTIVE

__all__ = ["localized_server"]


def confirm(browser, position=1, value="48"):
    form = game_form(browser.page(), position)
    fields = {"declarer": "1"} if "declarer" in form["values"] else {}
    follow(browser, native_submit(browser, form, game_status="won", game_value=value, **fields))


def compare(server, family):
    browser = Browser(server)
    form = Forms(start(browser)).find("/sessions/cards")
    auction = family == "auction"
    page = follow(browser, browser.submit(form, cards=AUCTION_HAND if auction else HAND))
    if auction:
        page = follow(browser, browser.submit(bid_form(page, 0), choice="40"))
        follow(browser, browser.submit(direct_choices(page)["hold"]))
    else:
        page = follow(browser, browser.submit(pickup_form(page, "pickup"),
                      card_one="DJ", card_two="D8", pickup_bid="18"))
        follow(browser, browser.submit(pickup_form(page, "discards"),
                                       contract="grand", cards=["C9", "CJ"]))
    form = Forms(browser.page("/sessions/decisions")).find("/sessions/compare-pickup")
    response = browser.submit(form, analysis_effort="quick")
    server.app_context.pickup_reviews["sessions"].thread.join(60)
    assert "/sessions/saved-analyses/" in follow(browser, response)
    return browser


def monetary(server, *, pairwise=False):
    browser, active = prepare_declarer(server)
    if pairwise:
        root = server.app_context.managed_home.root
        journal = load_accounting(root)
        row, = journal.round_heads
        updated = append_accounting(journal, replace(row, rule=CENT_PAIRWISE_RULE))
        assert save_accounting(root, updated, expected_fingerprint=journal.fingerprint,
                               source_guard=lambda: True) == "saved"
    form = Forms(browser.page("/sessions/decisions")).find("/sessions/review-whole-game")
    follow(browser, browser.submit(form, objective=CENT_OBJECTIVE, analysis_effort="quick",
                                    settings_mode="ordinary", random_seed="0"))
    assert active.evidence_notice[1] == "saved"
    return browser, active


def members(service):
    result = service.update()
    assert result.status in ("prepared", "rebuilt", "reused")
    assert service.inspect().status == "current"
    return result.generation.recipe.evidence_ids


@pytest.mark.parametrize("family", ("auction", "pickup"))
def test_native_round_progress_preserves_exact_comparison(localized_server, family):
    app = localized_server.app_context
    browser = compare(localized_server, family)
    active = app.managed_stateful.active_session
    raw = active.path.read_bytes()
    controller = automatic_controller(app)
    service = controller.service
    original, = members(service)
    view = controller.capture()
    evidence = service.store.read_evidence(original)
    confirm(browser)
    assert browser.request("GET", view.base + "/all")[0] == 409
    assert service.inspect().status == "current"
    assert members(service) == (original,)
    for position in (2, 3):
        follow(browser, native_submit(browser, open_form(browser.page(), position)))
        assert members(service) == (original,)
        confirm(browser, position)
        assert members(service) == (original,)
        confirm(browser, position, "72")
        assert members(service) == (original,)
    for action in ("lifecycle", "next"):
        form = Forms(browser.page()).find("/sessions/accounting/" + action)
        follow(browser, native_submit(browser, form))
        assert members(service) == (original,)
    assert active.path.read_bytes() == raw
    route = controller.capture().base + "/" + family + "/evidence/0/"
    for name in ("request", "result"):
        assert browser.request("GET", route + name + ".json")[2] == evidence.download(name)[1]


@pytest.mark.parametrize("change", ("tariff", "rule", "replacement", "malformed", "missing"))
def test_money_requires_current_authority_even_without_preplay(localized_server, change):
    app = localized_server.app_context
    browser, active = monetary(localized_server, pairwise=change == "rule")
    root = app.managed_home.root
    controller = automatic_controller(app)
    service = controller.service
    identity, = members(service)
    view = controller.capture()
    raw = active.path.read_bytes()
    journal = root / ACCOUNTING_FILENAME
    backup = journal.read_bytes()
    if change == "tariff":
        change_tariff(root, "5")
    elif change == "rule":
        confirm(browser)
    elif change == "replacement":
        copy = active.path.with_suffix(".copy")
        copy.write_bytes(raw)
        os.replace(copy, active.path)
    elif change == "missing":
        journal.rename(root / "detached")
    else:
        journal.write_bytes(b"{}\n")
    assert active.path.read_bytes() == raw
    assert service.inspect().status == "excluded"
    with pytest.raises(storage.StoreConflictError):
        service.consume(lambda b: b, allow_outdated=True)
    assert browser.request("GET", view.base + "/session/evidence/0/result.json")[0] == 409
    assert members(service) == ()
    bundle = service._installed.bundle
    assert dict((v.name, v.value) for v in bundle.session_coverage)["covered_decisions"] == "0"
    assert not controller.preview_cleanup(controller.capture(), old_evidence=True
                                          ).cleanup.removed_evidence_ids
    manifest = service.store._manifest()
    original = service.store.read_evidence(identity)
    route = "/sessions/saved-analyses/" + app.saved_match_analyses.token(
        manifest.space_id, original.entry)
    for name in ("request", "result"):
        assert browser.request("GET", route + "/" + name + ".json")[2] == original.download(name)[1]
    if change in ("missing", "malformed"):
        journal.write_bytes(backup)
        assert members(service) == (identity,)
    if change == "tariff":
        for expected in (True, False, True):
            form = Forms(browser.page(route)).find(SELECTION_ROUTE)
            assert browser.submit(form)[0] == 303
            assert members(service) == ()
            assert (identity in service.store._manifest().excluded_analysis_ids) is expected
        change_tariff(root, "1/2")
        assert members(service) == ()
        form = Forms(browser.page(route)).find(SELECTION_ROUTE)
        assert browser.submit(form)[0] == 303
        assert members(service) == (identity,)
        cold = AppWebContextV1.create(app.managed_home)
        restarted = automatic_controller(cold).service
        assert restarted.inspect().status == "reconstruction_needed"
        assert restarted.update().status == "rebuilt"
        assert members(restarted) == (identity,)
        assert cold.managed_stateful.active_session is None


def test_identical_outstanding_view_survives_unrelated_confirmation(localized_server, monkeypatch):
    browser = compare(localized_server, "pickup")
    controller = automatic_controller(localized_server.app_context)
    start(browser, forehand_name="Dora", middlehand_name="Erin", rearhand_name="Finn")
    original, = members(controller.service)
    view = controller.capture()
    confirm(browser)
    for strict in (False, True):
        if strict:
            monkeypatch.setattr(storage, "_DELIVERY_RECEIPT_MAX_OBJECTS", 0)
        assert browser.request("GET", view.base + "/all")[0] == 200
        assert (controller.service._delivery_snapshot_receipt is None) is strict
        assert browser.request("GET", controller.capture().base + "/all")[0] == 200
    assert members(controller.service) == (original,)


@pytest.mark.parametrize("boundary", ("consume", "update"))
def test_confirmation_between_reuse_and_redirect_cannot_authorize_success(
    localized_server, monkeypatch, boundary,
):
    browser = compare(localized_server, "auction")
    controller = automatic_controller(localized_server.app_context)
    service = controller.service
    identity, = members(service)
    form = Forms(browser.page("/learning/automatic")).find("/learning/automatic/update")
    original = getattr(service, boundary)
    returned = []

    def intervene(*args, **kwargs):
        result = original(*args, **kwargs)
        confirm(browser)
        returned.append(result)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(service, boundary, intervene)
        status, headers, _ = browser.submit(form)
    assert len(returned) == 1
    assert status == 409 and "location" not in headers
    assert controller.operation_feedback.pending is None
    assert members(service) == (identity,)


@pytest.mark.parametrize("strict", (False, True))
def test_money_epoch_fences_publication_install_and_projection(
    localized_server, monkeypatch, strict,
):
    app = localized_server.app_context
    _, active = prepare_declarer(localized_server)
    root = app.managed_home.root
    for seed in (0, 1):
        execute_recorded_session_decision_v1(app, active, selection=selection(active),
            rollout_settings=replace(SETTINGS, random_seed=seed, requested_worlds=1))
        assert active.evidence_notice[1] == "saved"
    if strict:
        monkeypatch.setattr(storage, "_DELIVERY_RECEIPT_MAX_OBJECTS", 0)
    service = automatic_controller(app).service
    view = service.capture_delivery()
    assert (service._delivery_snapshot_receipt is None) is strict
    assert len(view.inventory.cent.watches) == 1
    original = service.store.update_manifest

    def restore():
        change_tariff(root, "5")
        change_tariff(root, "1/2")

    def before(*args, **kwargs):
        restore()
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "update_manifest", before)
        assert service.update(expected=view).status == "conflict"
    assert not service.store._manifest().generations

    def after(*args, **kwargs):
        result = original(*args, **kwargs)
        restore()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "update_manifest", after)
        result = service.update()
    assert result.status == "reconstruction_needed" and result.committed
    assert service.store._manifest().current_generation and service._installed is None
    assert service.update().status == "rebuilt"
    bundle = service._installed.bundle
    counts = {row.name: row.value for row in bundle.session_coverage}
    assert (counts["retained_executions"], counts["covered_decisions"]) == ("2", "1")
    with pytest.raises(storage.StoreConflictError):
        service.consume(lambda _: restore())
    assert not service.store._coordinator.pins


def test_legacy_proof_and_platform_are_independent_of_equal_fee_flags(localized_server):
    app = localized_server.app_context
    browser = compare(localized_server, "auction")
    root = app.managed_home.root
    service = automatic_controller(app).service
    original, = members(service)
    row, = load_accounting(root).round_heads

    def append(candidate):
        journal = load_accounting(root)
        assert save_accounting(root, append_accounting(journal, candidate),
                               expected_fingerprint=journal.fingerprint,
                               source_guard=lambda: True) == "saved"

    def platform(name):
        terms = supported_terms("cent", name, tariff="1/2")
        return replace(row, rule=CENT_PAIRWISE_RULE, rule_source=terms.scoring_source,
                       context=replace(row.context, terms=(terms,)))

    # Existing attachment and recording fingerprints prove a legacy accepted prefix.
    receipt, = root.glob(".cent-member-*.receipt")
    receipt.rename(root / "parked")
    assert members(service) == (original,)
    fact, = row.recordings
    changed = replace(fact, source=replace(fact.source, content_fingerprint="0" * 64))
    append(replace(row, recordings=(changed,)))
    assert service.inspect().status == "excluded"
    append(row)
    assert service.inspect().status == "excluded"
    assert members(service) == (original,)

    append(platform("in_person"))
    form = Forms(browser.page("/sessions/decisions")).find("/sessions/compare-pickup")
    response = browser.submit(form, analysis_effort="quick")
    app.pickup_reviews["sessions"].thread.join(60)
    assert "/sessions/saved-analyses/" in follow(browser, response)
    gross, = members(service)
    assert gross != original
    append(platform("unknown"))
    assert members(service) == ()
    append(platform("in_person"))
    assert members(service) == (gross,)
    append(row)
    assert members(service) == (original,)


def test_previous_generation_requires_compatible_money_even_with_ordinary_evidence(
    localized_server,
):
    browser, active = prepare_declarer(localized_server)
    app = localized_server.app_context
    controller = automatic_controller(app)
    service = controller.service
    execute_recorded_session_decision_v1(app, active, selection=selection(active),
        rollout_settings=replace(SETTINGS, requested_worlds=1))
    money = active.evidence_notice[2]
    follow(browser, browser.submit(Forms(browser.page("/sessions/decisions")).find(
        "/sessions/review-decision")))
    ordinary = active.evidence_notice[2]
    assert set(members(service)) == {money, ordinary}
    installed = service._installed
    writer = AppWebContextV1.create(app.managed_home)
    install_session(writer, missing=True)
    successor = automatic_controller(writer).service
    assert set(members(successor)) == {money, ordinary}
    previous = controller.capture()
    assert previous.binding.resumed.manifest.previous_generation == installed.reference
    assert previous.binding.result.status == "outdated"
    assert service.consume(lambda b: b, allow_outdated=True) is installed.bundle
    url = previous.base + "/all"
    assert browser.request("GET", url)[0] == 200
    change_tariff(app.managed_home.root, "5")
    assert browser.request("GET", url)[0] == 409
    for owner in (service, successor):
        assert owner.inspect().status == "excluded"
        with pytest.raises(storage.StoreConflictError):
            owner.consume(lambda b: b, allow_outdated=True)
    assert members(successor) == (ordinary,)
    counts = {row.name: row.value for row in successor._installed.bundle.session_coverage}
    assert counts["covered_decisions"] == counts["retained_executions"] == "1"


def test_late_cent_write_blocks_html_json_redirect_and_language_return(
    localized_server, monkeypatch,
):
    browser, active = prepare_declarer(localized_server)
    app = localized_server.app_context
    root = app.managed_home.root
    execute_recorded_session_decision_v1(app, active, selection=selection(active),
        rollout_settings=replace(SETTINGS, requested_worlds=1))
    controller = automatic_controller(app)
    service = controller.service
    identity, = members(service)
    validate = service.validate_final_delivery
    intervened = []

    def restore_after_validation(binding):
        validate(binding)
        change_tariff(root, "5")
        change_tariff(root, "1/2")
        intervened.append(binding)

    for suffix in ("/all", "/session/evidence/0/result.json", None):
        page = browser.page("/learning/automatic")
        form = Forms(page).find("/learning/automatic/update")
        language = Forms(page).find("/actions/profile/language")
        profile = app.frontend_profile
        view = controller.capture()
        with monkeypatch.context() as patch:
            patch.setattr(service, "validate_final_delivery", restore_after_validation)
            status, headers, raw = (browser.request("GET", view.base + suffix) if suffix
                                    else browser.submit(form))
        assert status == 409 and "location" not in headers and b"</html>" in raw
        assert b'id="learning-result"' not in raw and controller.operation_feedback.pending is None
        assert browser.submit(language, language="de")[0] == 409
        assert app.frontend_profile is profile
        assert members(service) == (identity,)
    assert len(intervened) == 3
