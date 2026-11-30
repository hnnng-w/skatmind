"""Explicit pickup review: frozen original, common decisions and guarded archive delivery."""

from contextlib import contextmanager, nullcontext
from dataclasses import replace
from hmac import compare_digest

from skatmind.automatic_learning_codec import fingerprint
from skatmind.automatic_learning_store import StoreConflictError
from skatmind.automatic_match_evidence import build_managed_match_source
from skatmind.automatic_pickup_evidence import build_pickup_candidate, pickup_request
from skatmind.automatic_session_evidence import build_managed_session_source
from skatmind.match_workspace_persistence_codec import build_match_workspace_persistence_document_v1
from skatmind.pickup_comparison import compare_pickup
from skatmind.pickup_decision import match_pickup_decision, session_pickup_decision

from .analysis_controls import effort_select, pickup_settings
from .compact_declaration_http import declaration_binding
from .recorded_review_opening import RecordingOpenConflict, require_recording_fresh_v1
from .saved_match_analyses import (
    SAVED_MATCH_ROUTE,
    SAVED_SESSION_ROUTE,
    archive_store,
    validate_saved_delivery,
)
from .session_live_cent import capture_cent_authority
from .task_first_rendering import form, hidden
from .whole_match_progress import file_identity

ROUTES = ("/sessions/compare-pickup", "/matches/compare-pickup")


def match_batch_inputs(workspace, state):
    from skatmind.whole_game_rollout_workflow import parse_rollout_settings

    settings = replace(parse_rollout_settings(state["settings"]), objective="complete_settlement")
    decisions = {}
    for slot in workspace.slots:
        position = slot.match_position
        if state.get("game", position) != position:
            continue
        decision = match_pickup_decision(
            workspace, state["source"], position, settings, recorded=True
        )
        if decision is not None:
            decisions[f"{position}:pickup"] = decision
    return decisions


def batch_link(path, manifest, value, locale):
    from .saved_match_analyses import selection_status
    from .stateful_localization import translated
    from .task_first_rendering import paragraph

    return (
        f'<p><a href="{path}">'
        + translated(locale, "pickup.compare")
        + "</a></p>"
        + paragraph(locale, selection_status(manifest, value.entry, locale))
    )


def review_input(app, active, settings, *, session, position):
    if session:
        document = active.document
        decision = session_pickup_decision(document, settings, recorded=True)
        authority = None
        if decision is not None:
            authority = capture_cent_authority(app.managed_home.root, document)
            if authority.binding:
                decision = session_pickup_decision(
                    document, settings, binding=authority.binding, recorded=True
                )
    else:
        authority = None
        decision = match_pickup_decision(
            active.workspace, active.capture.content_fingerprint, position, settings, recorded=True
        )
        document = (
            build_match_workspace_persistence_document_v1(active.workspace) if decision else None
        )
    return decision, document, authority


def _binding(active, session, stamp, authority):
    return declaration_binding(
        active,
        "session-compare" if session else "match-compare",
        (stamp, authority.binding if authority else None),
    )


def review_form(app, active, locale, effort, *, session):
    position = None if session else active.selected_position
    decision, _, authority = review_input(
        app, active, pickup_settings(effort), session=session, position=position
    )
    if decision is None:
        return ""
    fields = hidden("selection", _binding(active, session, active.saved_file_identity, authority))
    return form(
        locale,
        ROUTES[0 if session else 1],
        fields + effort_select(locale, "analysis_effort", "analysis.effort", effort),
        "pickup.compare",
    )


def run_saved_pickup(app, decision, document, *, session, guard, cancelled, publication):
    """Reuse only an admitted exact original. Never retain Live or cancelled work."""
    guard()
    store = archive_store(app, initialize=True)
    snapshot = store.snapshot()
    identity = fingerprint("joint_pickup_request_v1", pickup_request(decision))
    matches = tuple(
        entry.identity
        for entry in snapshot.manifest.evidence
        if entry.evidence_class == "pickup"
        and entry.semantic_fingerprint == identity
        and entry.identity in snapshot.available_evidence_ids
    )
    for original in store.read_evidence_many(
        matches, expected_manifest=snapshot.manifest.fingerprint
    ):
        if original.comparison.decision == decision and original.comparison.status == "complete":
            with publication():
                guard()
                if cancelled():
                    raise RecordingOpenConflict()
                return original.entry, "reused"
    result = compare_pickup(decision, cancelled=cancelled)
    if result.status == "cancelled" or cancelled():
        raise RecordingOpenConflict()
    builder = build_managed_session_source if session else build_managed_match_source
    source_object, record, _ = builder(document)
    candidate = build_pickup_candidate(source_object, record, result)
    reservation = store.begin_candidate(candidate.objects)
    try:
        for obj in candidate.objects:
            if store.publish_object(obj, candidate=reservation) == "conflict":
                raise RecordingOpenConflict()
        before = store.snapshot().manifest
        requested = replace(
            before,
            revision=before.revision + 1,
            objects=before.objects
            + tuple(obj.entry for obj in candidate.objects if obj.entry not in before.objects),
            sources=before.sources + (() if record in before.sources else (record,)),
            evidence=before.evidence
            + (() if candidate.evidence in before.evidence else (candidate.evidence,)),
        )
        with publication():

            def current():
                guard()
                return not cancelled()

            updated = store.update_manifest(
                requested,
                expected_manifest=before.fingerprint,
                candidate=reservation,
                commit_guard=current,
            )
            if updated.status not in ("saved", "unchanged"):
                raise RecordingOpenConflict()
        return candidate.evidence, "computed"
    finally:
        try:
            store.release_candidate(reservation)
        except StoreConflictError:
            pass  # Successful publication consumes the reservation.


def submit(handler, route, values):
    from .session_evidence_retention import session_source_epoch

    session = route == ROUTES[0]
    app = handler.server.app_context
    active = handler._active_session() if session else handler._active_match()
    lock = active.lock if session else active.capture.lock
    family = "sessions" if session else "matches"
    with lock:
        active.require_attached()
        require_recording_fresh_v1(active, family)
        position = None if session else active.selected_position
        stamp = active.saved_file_identity
        decision, document, authority = review_input(
            app,
            active,
            pickup_settings(values.get("analysis_effort")),
            session=session,
            position=position,
        )
        if (
            set(values) != {"selection", "analysis_effort"}
            or not decision
            or not values["selection"].isascii()
            or not compare_digest(values["selection"], _binding(active, session, stamp, authority))
        ):
            raise RecordingOpenConflict()
        source, epoch = session_source_epoch(active)
        owner = app.saved_match_analyses
        active.operation_feedback.begin()
        feedback = active.operation_feedback.attempt
        selection = active.generation if session else active.position_generation

    def cancelled():
        return (
            active.retired
            or app.saved_match_analyses is not owner
            or source.generation != epoch
            or feedback is not active.operation_feedback.attempt
            or selection != (active.generation if session else active.position_generation)
            or authority
            and not authority.unchanged
        )

    def guard():
        if (
            cancelled()
            or file_identity(active.path) != stamp
            or authority
            and not authority.current(app.managed_home.root, document)
        ):
            raise RecordingOpenConflict()
        require_recording_fresh_v1(active, family)

    @contextmanager
    def publication():
        with lock, app.lock, source.lock, authority.source.lock if authority else nullcontext():
            yield

    entry, _ = run_saved_pickup(
        app,
        decision,
        document,
        session=session,
        guard=guard,
        cancelled=cancelled,
        publication=publication,
    )
    store = archive_store(app)
    manifest = store.snapshot().manifest

    def final():
        validate_saved_delivery(app, owner, store, manifest, evidence_ids=(entry.identity,))
        guard()

    handler._retained_delivery_guard = final
    base = SAVED_SESSION_ROUTE if session else SAVED_MATCH_ROUTE
    handler._redirect(base + "/" + owner.token(manifest.space_id, entry))
