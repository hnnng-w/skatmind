"""Explicit pickup review: frozen original, common decisions and guarded archive delivery."""

import re
import secrets
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from hmac import compare_digest
from html import escape
from threading import Event, Thread

from skatmind.auction_comparison import compare_auction
from skatmind.auction_decision import (
    AuctionDecision,
    match_auction_decision,
    match_auction_observations,
    session_auction_decision,
    session_auction_observations,
)
from skatmind.automatic_auction_evidence import auction_request, build_auction_candidate
from skatmind.automatic_learning_codec import fingerprint
from skatmind.automatic_learning_compatibility import (
    COMPATIBILITY_STATUSES,
    UnsupportedWriter,
    require_execution_writer,
    resolve_execution_source,
)
from skatmind.automatic_learning_store import StoreConflictError
from skatmind.automatic_match_evidence import build_managed_match_source
from skatmind.automatic_pickup_evidence import build_pickup_candidate, pickup_request
from skatmind.automatic_session_evidence import build_managed_session_source
from skatmind.match_workspace_persistence_codec import build_match_workspace_persistence_document_v1
from skatmind.pickup_comparison import compare_pickup
from skatmind.pickup_decision import match_pickup_decision, session_pickup_decision

from .analysis_controls import effort_select, pickup_settings
from .analysis_download_rendering import analysis_downloads
from .compact_declaration_http import declaration_binding
from .recorded_review_opening import RecordingOpenConflict, require_recording_fresh_v1
from .saved_match_analyses import (
    SAVED_MATCH_ROUTE,
    SAVED_SESSION_ROUTE,
    archive_store,
    project_saved_evidence,
    validate_saved_delivery,
)
from .session_live_cent import capture_cent_authority
from .stateful_localization import managed_name, text, translated
from .task_first_rendering import form, hidden
from .whole_match_progress import file_identity

ROUTES = ("/sessions/compare-pickup", "/matches/compare-pickup")


def match_batch_inputs(workspace, state):
    from skatmind.whole_game_rollout_workflow import parse_rollout_settings

    if state.get("player_id", workspace.match_definition.perspective_player_id) != (
            workspace.match_definition.perspective_player_id):
        return {}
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
        observations = match_auction_observations(workspace, state["source"], position, settings)
        for i, decision in observations:
            decisions[f"{position}:auction{i}"] = (
                decision if isinstance(decision, AuctionDecision) else None)
    return decisions


def batch_link(path, manifest, value, locale):
    from .saved_match_analyses import selection_status
    from .stateful_localization import translated
    from .task_first_rendering import paragraph

    return (
        f'<p><a class="button-link" href="{path}">'
        + translated(locale, value.entry.evidence_class + ".compare")
        + "</a></p>"
        + paragraph(locale, selection_status(manifest, value.entry, locale))
    )


def review_input(app, active, settings, *, session, position, index=None):
    if session:
        document = active.document
        if index is not None:
            authority = capture_cent_authority(app.managed_home.root, document)
            decision = session_auction_decision(document, settings, binding=authority.binding,
                                                revision=index)
            return decision if isinstance(decision, AuctionDecision) else None, document, authority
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
        if index is not None:
            decision = match_auction_decision(active.workspace, active.capture.content_fingerprint,
                                              position, settings, index=index)
            if not isinstance(decision, AuctionDecision):
                decision = None
        else:
            decision = match_pickup_decision(
                active.workspace, active.capture.content_fingerprint, position,
                settings, recorded=True
            )
        document = (
            build_match_workspace_persistence_document_v1(active.workspace) if decision else None
        )
    return decision, document, authority


def _binding(active, session, stamp, authority, index=None):
    domain = "" if index is None else f"a{index}."
    return domain + declaration_binding(
        active,
        "session-compare" if session else "match-compare",
        (stamp, authority.binding if authority else None, domain),
    )


def review_form(app, active, locale, effort, *, session):
    from .auction_rendering import action_name
    from .task_first_rendering import paragraph

    position = None if session else active.selected_position
    settings = pickup_settings(effort)
    if session:
        rows = session_auction_observations(active.document, settings)
    else:
        rows = match_auction_observations(active.workspace, active.capture.content_fingerprint,
                                          position, settings)
    body = ""
    cent = None
    for i, d in rows:
        if not isinstance(d, AuctionDecision):
            body += paragraph(locale, "auction.review_gap", number=i+int(not session))
            continue
        if session and cent is None:
            cent = capture_cent_authority(app.managed_home.root, active.document)
        label = paragraph(locale, "auction.observed", action=action_name(locale, d.actual))
        body += _form(app, active, locale, effort, session, cent, i, label)
    decision, _, authority = review_input(
        app, active, settings, session=session, position=position
    )
    if decision is None:
        return body
    return body + _form(app, active, locale, effort, session, authority, None, "")


def _form(app, active, locale, effort, session, authority, index, label):
    binding = _binding(active, session, active.saved_file_identity, authority, index)
    route = ROUTES[0 if session else 1]
    operation = app.pickup_reviews.get(route.split("/")[1])
    current = operation and operation.binding == binding and not operation.superseded()
    fields = hidden("selection", binding)
    start = form(
        locale,
        route,
        fields + effort_select(locale, "analysis_effort", "analysis.effort",
                               operation.effort if current else effort),
        "pickup.compare" if index is None else "auction.compare",
    )
    resume = (f'<a data-pickup-status href="{operation.path}">'
              + translated(locale, "whole_review.refresh") + '</a>' if current else "")
    return ('<section data-pickup-review data-unavailable="' + translated(locale, "pickup.retry")
            + '" data-starting="' + translated(locale, "pickup.running")
            + '">' + label + start + '<div data-pickup-output tabindex="-1" aria-live="polite">'
            + resume + '</div></section>')


def comparison_identity(decision):
    if isinstance(decision, AuctionDecision):
        return fingerprint(decision.method, auction_request(decision))
    return fingerprint("joint_pickup_request_v1", pickup_request(decision))


def run_saved_pickup(app, decision, document, *, session, guard, cancelled, publication,
                     published=None, preferred=None):
    """Reuse only an admitted exact original. Never retain Live or cancelled work."""
    guard()
    store = archive_store(app, initialize=True)
    auction = isinstance(decision, AuctionDecision)
    family = "auction" if auction else "pickup"
    identity = comparison_identity(decision)
    snapshot, originals = project_saved_evidence(store, lambda _manifest, entry:
        entry.evidence_class == family and entry.semantic_fingerprint == identity)
    before = snapshot.manifest
    builder = build_managed_session_source if session else build_managed_match_source
    source_object, record, _ = resolve_execution_source(builder(document), store, before)
    if store._manifest() != before:
        raise RecordingOpenConflict()
    for original in sorted(originals, key=lambda v: v.entry.identity != preferred):
        if (original.source.record == record and original.comparison.decision == decision
                and original.comparison.status == "complete"):
            with publication():
                guard()
                if (cancelled() or store._manifest() != before
                        or store.read_object(record.object_ref) != source_object
                        or store.read_object(original.entry.envelope).reference
                        != original.entry.envelope):
                    raise RecordingOpenConflict()
                if published:
                    published(original.entry)
                return original.entry, "reused"
    require_execution_writer(source_object)
    result = (compare_auction if auction else compare_pickup)(decision, cancelled=cancelled)
    if result.status == "cancelled" or cancelled():
        raise RecordingOpenConflict()
    build = build_auction_candidate if auction else build_pickup_candidate
    candidate = build(source_object, record, result)
    requested, reservation = store.begin_evidence(candidate, before)
    try:
        for obj in candidate.objects:
            if obj.area == "sources" and record in before.sources:
                continue
            if store.publish_object(obj, candidate=reservation) == "conflict":
                raise RecordingOpenConflict()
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
            if (store._manifest().fingerprint != updated.manifest_fingerprint
                    or store.read_evidence(candidate.evidence.identity).entry != candidate.evidence
                    or not current()):
                raise RecordingOpenConflict()
            if published:
                published(candidate.evidence)
        return candidate.evidence, "computed"
    finally:
        try:
            store.release_candidate(reservation)
        except StoreConflictError:
            pass  # Successful publication consumes the reservation.


class RecordedPickupOperation:
    """One bounded attempt per family. Cancellation and publication use the same Product lock."""

    def __init__(self, app, active, route, decision, document, authority, binding, effort):
        from .session_evidence_retention import session_source_epoch

        self.app, self.active, self.route = app, active, route
        self.family = route.split("/")[1]
        self.session = route == ROUTES[0]
        self.lock = active.lock if self.session else active.capture.lock
        self.decision, self.document, self.authority = decision, document, authority
        self.binding, self.effort = binding, effort
        self.stamp = active.saved_file_identity
        self.source, self.epoch = session_source_epoch(active)
        self.owner = app.saved_match_analyses
        self.selection = active.generation if self.session else active.position_generation
        self.review = "/sessions/decisions" if self.session else (
            f"/matches/review/{active.selected_position}")
        self.token = secrets.token_hex(16)
        self.path = route + "/" + self.token
        self.stop = Event()
        self.state = "running"
        self.entry = None
        self.feedback = active.operation_feedback.begin()
        self.thread = Thread(target=self.run, daemon=True, name="recorded-pickup")

    def superseded(self):
        managed = self.app.managed_stateful
        selected = managed.active_session if self.session else managed.active_match
        return (self.active is not selected or self.active.retired
                or self.app.pickup_reviews.get(self.family) is not self
                or self.app.saved_match_analyses is not self.owner
                or self.source.generation != self.epoch
                or self.feedback is not self.active.operation_feedback.attempt
                or self.selection != (self.active.generation if self.session
                                      else self.active.position_generation)
                or self.authority and not self.authority.unchanged)

    def guard(self):
        if (self.superseded() or file_identity(self.active.path) != self.stamp
                or self.authority and not self.authority.current(
                    self.app.managed_home.root, self.document)):
            raise RecordingOpenConflict()
        require_recording_fresh_v1(self.active, self.family)

    @contextmanager
    def publication(self):
        with self.lock, self.app.lock, self.source.lock, (
            self.authority.source.lock if self.authority else nullcontext()
        ):
            yield

    def published(self, entry):
        self.entry = entry
        self.state = "ready"

    def run(self):
        try:
            run_saved_pickup(self.app, self.decision, self.document, session=self.session,
                guard=self.guard, cancelled=lambda: self.stop.is_set() or self.superseded(),
                publication=self.publication, published=self.published)
        except Exception as error:
            # Only terminal state crosses the worker boundary, never a partial original.
            with self.lock:
                if self.state == "running":
                    self.state = (error.status if isinstance(error, UnsupportedWriter)
                                  else "unavailable")


def submit(handler, route, values):
    session = route == ROUTES[0]
    app = handler.server.app_context
    active = handler._active_session() if session else handler._active_match()
    lock = active.lock if session else active.capture.lock
    family = "sessions" if session else "matches"
    with lock, app.lock:
        active.require_attached()
        require_recording_fresh_v1(active, family)
        previous = app.pickup_reviews.get(family)
        if set(values) == {"cancel_pickup"}:
            if (not previous or previous.active is not active
                    or previous.token != values["cancel_pickup"]):
                raise RecordingOpenConflict()
            previous.guard()
            if previous.state == "running":
                previous.stop.set()
                previous.state = "stopped"
            # If publication won the race, return the completed original, never a false stop.
            handler._retained_delivery_guard = previous.guard
            handler._redirect(previous.path, clear_feedback=False)
            return
        position = None if session else active.selected_position
        stamp = active.saved_file_identity
        selection = values.get("selection", "")
        selected = re.fullmatch(r"a(0|[1-9][0-9]{0,5})\.[0-9a-f]{64}", selection)
        index = int(selected[1]) if selected else None
        decision, document, authority = review_input(
            app,
            active,
            pickup_settings(values.get("analysis_effort")),
            session=session,
            position=position,
            index=index,
        )
        if (
            set(values) != {"selection", "analysis_effort"}
            or not decision
            or not values["selection"].isascii()
            or not compare_digest(values["selection"],
                                  _binding(active, session, stamp, authority, index))
        ):
            raise RecordingOpenConflict()
        if previous and previous.thread.is_alive():
            if previous.state != "running" or previous.decision != decision:
                raise RecordingOpenConflict()
            operation = previous
        else:
            operation = RecordedPickupOperation(app, active, route, decision, document, authority,
                                               values["selection"], values["analysis_effort"])
            app.pickup_reviews[family] = operation
            operation.thread.start()
    handler._retained_delivery_guard = operation.guard
    handler._redirect(operation.path)


def status_page(handler, match):
    from .pickup_rendering import pickup_caption, render_comparison
    from .task_first_rendering import paragraph

    app = handler.server.app_context
    locale = handler._frontend_state().locale
    op = app.pickup_reviews.get(match[1])
    if not op or op.token != match[2]:
        raise RecordingOpenConflict()
    with op.lock:
        op.guard()
        state, entry = op.state, op.entry
    manifest = None
    if entry:
        store = op.owner.store
        manifest = store.snapshot().manifest
        value = store.read_evidence(entry.identity)
        base = SAVED_SESSION_ROUTE if op.session else SAVED_MATCH_ROUTE
        path = base + "/" + op.owner.token(manifest.space_id, entry)
        if isinstance(op.decision, AuctionDecision):
            from .auction_rendering import render_auction
            from .saved_match_analyses import _caption
            rendered = render_auction(locale, value.comparison,
                _caption(value, locale, root=app.managed_home.root))
        else:
            rendered = render_comparison(locale, value.comparison, compact=True)
        body = (rendered
                + analysis_downloads(request_href=path + "/request.json",
                                     result_href=path + "/result.json", locale=locale)
                + f'<a class="button-link" href="{path}">'
                + translated(locale, "pickup.original") + '</a>')
    elif state == "running":
        body = (paragraph(locale, "pickup.running") + '<progress aria-label="'
                + translated(locale, "pickup.running") + '"></progress>'
                + paragraph(locale, "pickup.operation_effort",
                            effort=text(locale, "analysis.effort." + op.effort),
                            count=op.decision.settings.requested_worlds)
                + form(locale, op.route, hidden("cancel_pickup", op.token), "pickup.cancel")
                + f'<a data-native-refresh href="{op.path}">'
                + translated(locale, "whole_review.refresh") + '</a>')
    elif state in COMPATIBILITY_STATUSES:
        body = paragraph(locale, "automatic.state." + state)
    else:
        body = paragraph(locale, "pickup.stopped" if state == "stopped" else "pickup.retry")

    def final():
        if manifest is not None:
            validate_saved_delivery(app, op.owner, store, manifest, value)
        with op.lock:
            op.guard()
            if op.state != state and not (state == "running" and op.state == "ready"):
                raise RecordingOpenConflict()

    handler._retained_delivery_guard = final
    decision = op.decision
    name = managed_name(locale, app.frontend_profile.document, op.family, decision.source_id,
                        None if op.session else op.document.workspace.match_definition.title)
    if isinstance(decision, AuctionDecision):
        context = escape(name)
    else:
        caption = pickup_caption(locale, decision, op.document, session=op.session,
                                 source_name=name, root=app.managed_home.root)
        seat = ("forehand", "middlehand", "rearhand")[decision.seats.index(decision.actor)]
        context = (escape(caption) + '<br>' + translated(locale, "creation.seat." + seat)
                   + " · " + translated(locale, "task.field.bid_value") + f": {decision.bid}")
    header = "" if entry and isinstance(decision, AuctionDecision) else f'<p>{context}</p>'
    markup = (f'<div class="pickup" data-pickup-operation="{op.path}" data-state="{state}">'
              + header + body + '</div>')
    if handler.headers.get("X-Pickup-View") == "inline":
        handler._send_bytes(200, markup.encode(), content_type="text/html; charset=utf-8")
    else:
        from .language_context import capture_language_source_v1

        handler._rendered_language_source = capture_language_source_v1(app, op.path)
        handler._content_page("/" + op.family, return_to=op.path,
            title=text(locale, "auction.compare" if isinstance(decision, AuctionDecision)
                       else "pickup.compare"), analysis=True, untranslated_workflow_body=False,
            content=markup + f'<p><a class="button-link" href="{op.review}">'
                    + translated(locale, "pickup.back") + '</a></p>')
