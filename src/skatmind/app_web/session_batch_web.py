"""Native saved Session decisions, scope controls and bounded passive run reads."""

import hmac
from dataclasses import dataclass, replace
from html import escape

from skatmind.auction_decision import AuctionDecision, session_auction_observations
from skatmind.automatic_learning_codec import canonical_json
from skatmind.automatic_learning_store import SavedPageRead
from skatmind.errors import SkatMindError
from skatmind.pickup_decision import session_pickup_decision
from skatmind.recorded_cent import CENT_OBJECTIVE, RecordedCentContext
from skatmind.rollout_derivation import missing_rollout_settlement_inputs
from skatmind.session_transitions import replay_session_state_v1
from skatmind.whole_game_rollout_workflow import parse_rollout_settings

from . import session_batch as job
from .analysis_controls import AnalysisControlError, effort_select
from .batch_presentation import (
    BatchAccess,
    batch_access,
    comparison_coverage,
    progress_panel,
    progress_status,
)
from .cent_sources import member_label
from .frontend_profile_contracts import effort_preferences
from .language_context import capture_language_source_v1
from .recorded_review_opening import RecordingOpenConflict, require_recording_fresh_v1
from .saved_match_analyses import (
    SAVED_SESSION_ROUTE,
    archive_store,
    selection_status,
    validate_saved_delivery,
)
from .session_batch_routes import DECISION, DECISIONS, OVERVIEW, PAGE, WATCH
from .session_evidence_retention import session_delivery_guard, session_source_epoch
from .session_learning_rendering import session_receipt
from .session_live_cent import capture_cent_authority
from .session_recorded_cent import recorded_cent_authority
from .session_recorded_review import project_recorded_session_decisions_v1
from .session_recorded_review_form import (
    parse_recorded_rollout_supplements_v1,
    recorded_rollout_feedback_v1,
)
from .session_recorded_review_rendering import _decision_label, render_recorded_session_decisions_v1
from .stateful_localization import card_name, managed_name, player_name, text, translated
from .task_first_projections import project_task_first_session_v1
from .task_first_rendering import disclosure, form, hidden, input_field, paragraph, select_field
from .task_first_session_rendering import _analysis_controls, _analysis_result
from .validation_contracts import FrontendValidationIssueV1
from .whole_match_plan import OwnPlay
from .whole_match_progress import file_identity, result_revision
from .whole_match_web import batch_settings, comparison_document, link


def original(active, state, entry, play, token):
    # Other rows may finish before a refresh. Only the frozen run inputs and
    # this exact row belong to the link; delivery also checks the full revision.
    material = canonical_json([job.proof(active, state), state["settings"], state["supplements"],
                               state.get("cent_context"), str(play), entry.identity, token])
    signature = hmac.digest(active.review_selection_key, material, "sha256").hex()
    return f"{SAVED_SESSION_ROUTE}/{token}/from-game/{play}/{signature}"


@dataclass(frozen=True, slots=True)
class SignedRow:
    """Authority captured for this response only, never for a subsequent refresh."""
    route: object
    active: object
    document: object
    coordinator: object
    epoch: int
    state: dict
    entry: object

    def validate(self, app):
        current = bind_origin(app, self.route, self.entry)
        if (current.active is not self.active or current.document is not self.document
                or current.coordinator is not self.coordinator or current.epoch != self.epoch
                or current.state != self.state):
            raise RecordingOpenConflict()


def bind_origin(app, origin, entry):
    active = app.managed_stateful.active_session
    if active is None:
        raise RecordingOpenConflict()
    with active.lock:
        coordinator, epoch = session_source_epoch(active)
        state = job.progress_file(app, active).read()
        require_recording_fresh_v1(active, "sessions")
        if (active.retired or not state or state["source"] != active.document.content_fingerprint
                or state["file"] != file_identity(active.path)):
            raise RecordingOpenConflict()
        play = origin["play"]
        ref = state["refs"].get("1:" + play)
        kind = ("session_rollout" if play.isdigit() else
                "session_pickup" if play == "pickup" else "session_auction")
        detail = origin[0] if not origin["destination"] else origin[0].rsplit("/", 1)[0]
        expected = original(active, state, entry, play, origin["token"])
        if (not ref or ref[1] != entry.identity or entry.envelope.kind != kind
                or not hmac.compare_digest(detail, expected) or coordinator.generation != epoch
                or app.managed_stateful.active_session is not active):
            raise RecordingOpenConflict()
        return SignedRow(origin, active, active.document, coordinator, epoch, state, entry)


def require_origin(app, origin, *, entry=None):
    """Standalone language checks resolve independently; publication supplies its own entry."""
    if entry is None:
        from .saved_match_analyses import resolve_saved_analysis
        entry = resolve_saved_analysis(app, origin["token"])[3].entry
    return bind_origin(app, origin, entry).active


@dataclass(frozen=True, slots=True)
class SessionReturn:
    row: SignedRow
    scope: object
    store: object
    snapshot: object
    values: dict

    def validate(self, app, evidence_ids=()):
        validate_saved_delivery(app, self.scope, self.store, self.snapshot.manifest,
                                evidence_ids=(self.row.entry.identity, *evidence_ids))
        self.row.validate(app)


def admit_return(app, origin):
    """Project just the requested run's originals from one strict admission."""
    scope, store = app.saved_match_analyses, archive_store(app)
    if store is None:
        raise RecordingOpenConflict()
    admitted = {}
    snapshot = store.snapshot(_admitted=admitted)
    entry = next((e for e in snapshot.manifest.evidence if hmac.compare_digest(
        scope.token(snapshot.manifest.space_id, e), origin["token"])), None)
    if (entry is None or entry.identity not in admitted or app.saved_match_analyses is not scope
            or scope.store is not store):
        raise RecordingOpenConflict()
    row = bind_origin(app, origin, admitted[entry.identity].entry)
    values = {}
    if origin["destination"] == "overview":
        values = {key: admitted[key] for _, key in row.state["refs"].values() if key in admitted}
    return SessionReturn(row, scope, store, snapshot, values)


def roots(active):
    return tuple(row.checkpoint.request.to_dict()["document"]
                 for row in project_recorded_session_decisions_v1(active).decisions)


def start_feedback(app, active, binding):
    row = app.form_feedback.current("sessions", active_identity=active)
    if (row and row.form_key == "session.batch.start"
            and row.safe_visible_values.singular("binding") == binding):
        return row
    return None


def submit(handler, path, values):
    app = handler.server.app_context
    active = handler._active_session()
    binding = values.pop("binding", "")
    config = None
    action = path.rsplit("/", 1)[1]
    try:
        if action == "start":
            with active.lock, app.lock:
                current = job.proof(active, job.progress_file(app, active).read())
                feedback = start_feedback(app, active, current)
                if (not hmac.compare_digest(binding, current)
                        or values.pop("retry_generation", None) != (
                            str(feedback.feedback_generation) if feedback else None)):
                    raise RecordingOpenConflict()
            settings = batch_settings(values, session=True)
            originals = roots(active)
            missing = {k for root in originals for k in missing_rollout_settlement_inputs(root)}
            allowed = {"objective", "analysis_effort", "random_seed",
                       *(f"analysis_{k}" for k in missing)}
            if values.keys() - allowed:
                raise ValueError("Unknown game setting.")
            extras = {}
            for root in originals:
                fields = {k: values.get("analysis_" + k, "")
                          for k in missing_rollout_settlement_inputs(root)}
                extras.update(parse_recorded_rollout_supplements_v1(
                    fields, root, settings.objective, require_missing=False))
            config = settings, extras
        elif values:
            raise ValueError("Unexpected fields.")
        job.control(app, active, action, binding, config)
    except (OSError, RuntimeError, SkatMindError):
        handler._send_common_error(409)
        return
    except ValueError as error:
        if action != "start":
            handler._send_common_error(400)
            return
        with active.lock, app.lock:
            if (app.managed_stateful.active_session is not active or app.session_batch.worker
                    or binding != job.proof(active, job.progress_file(app, active).read())):
                handler._send_common_error(409)
                return
            issue = (FrontendValidationIssueV1(field_key=error.field_key,
                message_key="validation.message.choice") if isinstance(error, AnalysisControlError)
                else recorded_rollout_feedback_v1(error, status=400))
            handler._retain_form_feedback(handler._current_form_definition, issues=(issue,),
                                          status=400)
        render(handler, PAGE, status=400)
        return
    if action == "start":
        handler._clear_redirect_feedback()
    handler._redirect(PAGE, clear_feedback=False)


def comparisons(app, active, state, locale, *, navigation=None):
    from .pickup_review import batch_link, review_input

    coverage, rows = job.plan(active, parse_rollout_settings(state["settings"]),
                              state["supplements"].get("1", {}), _retained_cent(state))
    if navigation:
        scope, store = navigation.scope, navigation.store
        snapshot, values = navigation.snapshot, navigation.values
    else:
        scope = app.saved_match_analyses
        store = archive_store(app) if state["refs"] else None
        values = {}
        snapshot = store.snapshot(_admitted=values) if store else None
    body = paragraph(locale, "recorded_review.coverage", available=len(rows),
                     recorded=coverage.local_play_count)
    if coverage.missing_snapshot_count:
        body += paragraph(locale, "recorded_review.missing", count=coverage.missing_snapshot_count)
    for reason, count in coverage.unavailable_counts:
        if count:
            body += paragraph(locale, "recorded_review." + reason, count=count)
    monetary = "cent_context" in state
    metric = "rollout.amount" if monetary else "rollout.success"
    table = '<table class="cent-overview">' if monetary else '<table>'
    columns = ("whole_review.decision",
               "rollout.role.played" if monetary else "whole_review.actual",
               metric, "rollout.role.recommended" if monetary else "whole_review.best",
               metric, "whole_review.details")
    body += ('<div class="workflow-table-scroll" role="region" tabindex="0" aria-label="'
             + translated(locale, "whole_review.overview") + '">' + table + '<thead><tr>'
             + "".join('<th scope="col">' + translated(locale, k) + '</th>' for k in columns)
             + '</tr></thead><tbody>')
    ids = {}
    complete = 0
    facts = replay_session_state_v1(active.state)
    plays = facts.plays
    if facts.recording_rule_end:
        plays = plays[:facts.recording_rule_end.decisive_play_count]
    available = {row.checkpoint.decision_index: (key, row, reason, request)
                 for key, row, reason, _, request in rows}
    for index, (player, actual) in enumerate(plays, 1):
        if player != active.state.local_player_id:
            continue
        if index not in available:
            body += (f'<tr><th scope="row">{index}</th><td>' + escape(card_name(locale, actual))
                     + '</td><td colspan="4">' + translated(locale, "batch.no_checkpoint")
                     + '</td></tr>')
            continue
        key, row, reason, request = available[index]
        ref = state["refs"].get(key)
        value = values.get(ref[1]) if ref else None
        if (value and value.entry.envelope.kind == "session_rollout"
                and value.source.document == active.document and value.checkpoint == row.checkpoint
                and value.observation == row.observation and value.execution.request == request):
            ids[str(index)] = ref[1]
            result = value.execution.result.result.document["whole_game_rollout_result"]
            complete += result["status"] == "complete"
            body += comparison_document(locale, OwnPlay(1, row.checkpoint.decision_index,
                row.observation.actual_card, "", ()), value.execution.result.result.document,
                link(locale, original(active, state, value.entry, row.checkpoint.decision_index,
                    scope.token(snapshot.manifest.space_id, value.entry)), "saved_analysis.open")
                + paragraph(locale, selection_status(snapshot.manifest, value.entry, locale)))
        else:
            body += (f'<tr><th scope="row">{index}</th><td>'
                     + escape(card_name(locale, actual)) + '</td><td colspan="4">'
                     + translated(locale, reason or ("whole_review.absent" if ref else
                                  "whole_review.pending")) + '</td></tr>')
    body += '</tbody></table></div>'
    cent = None
    settings = replace(parse_rollout_settings(state["settings"]), objective="complete_settlement")
    if ref := state["refs"].get("1:pickup"):
        pickup, _, cent = review_input(app, active, settings, session=True, position=None)
        value = values.get(ref[1])
        if (value and value.entry.evidence_class == "pickup"
                and value.comparison.decision == pickup):
            ids["pickup"] = ref[1]
            complete += value.comparison.status == "complete"
            token = scope.token(snapshot.manifest.space_id, value.entry)
            path = original(active, state, value.entry, "pickup", token)
            body += batch_link(path, snapshot.manifest, value, locale)
        else:
            body += paragraph(locale, "whole_review.absent")
    else:
        pickup = session_pickup_decision(active.document, settings, recorded=True)
        if pickup:
            body += paragraph(locale, "pickup.compare") + paragraph(locale, "whole_review.pending")
    # Short entry still records a decision. Only a recorded auction can need
    # Cent terms to match its retained comparison.
    if any(r.command.kind == "record_bid" for r in active.state.command_log):
        cent = cent or capture_cent_authority(app.managed_home.root, active.document)
    auctions = tuple(session_auction_observations(active.document, settings,
                                                  cent.binding if cent else None))
    for i, decision in auctions:
        ref = state["refs"].get(f"1:auction{i}")
        value = values.get(ref[1]) if ref else None
        if (value and value.entry.evidence_class == "auction"
                and value.comparison.decision == decision):
            ids[f"auction{i}"] = ref[1]
            complete += value.comparison.status == "complete"
            token = scope.token(snapshot.manifest.space_id, value.entry)
            body += batch_link(original(active, state, value.entry, f"auction{i}", token),
                               snapshot.manifest, value, locale)
        else:
            body += paragraph(locale, "auction.review_gap", number=i)
    # A signed reference alone cannot stand in for the exact projected decision.
    if navigation and ids.get(navigation.row.route["play"]) != navigation.row.entry.identity:
        raise RecordingOpenConflict()
    values.clear()
    recorded_count = coverage.local_play_count + bool(pickup) + len(auctions)
    body = comparison_coverage(locale, recorded_count, complete,
        sum(reason == "whole_review.forced" for _, _, reason, _, _ in rows),
        len(ids) - complete) + body
    def guard():
        if navigation:
            navigation.validate(app, ids.values())
        else:
            validate_saved_delivery(app, scope, store, snapshot.manifest, evidence_ids=ids.values())
        if cent and not cent.current(app.managed_home.root, active.document):
            raise RecordingOpenConflict()
    return body, guard if snapshot else None


def _retained_cent(state):
    if "cent_context" in state:
        return RecordedCentContext.from_dict(state["cent_context"])
    return None


def _decision_archive(app, navigation, notice):
    """Capture selection and receipt authority together, outside the Session lock."""
    if navigation:
        scope, snapshot = navigation.scope, navigation.snapshot
        guard = navigation.validate
    elif notice and notice[1] == "saved":
        scope, store = app.saved_match_analyses, archive_store(app)
        if store is None:
            raise RecordingOpenConflict()
        page = SavedPageRead()
        snapshot = store.snapshot(_page=page)
        def guard(context, ids):
            validate_saved_delivery(context, scope, store, snapshot.manifest, evidence_ids=ids,
                                    page=page)
    else:
        return None, None
    if not notice or notice[1] != "saved":
        return None, guard
    if notice[2] not in snapshot.available_evidence_ids:
        raise RecordingOpenConflict()
    entry = next(e for e in snapshot.manifest.evidence if e.identity == notice[2])
    return (scope, snapshot.manifest, entry), guard


def render(handler, path, status=200, *, navigation=None):
    app = handler.server.app_context
    default_effort = effort_preferences(app.frontend_profile.document).analysis_effort
    active = navigation.row.active if navigation else handler._active_session()
    origin = navigation.row.route if navigation else None
    locale = handler._frontend_state().locale
    progress = job.progress_file(app, active)
    watch = WATCH.fullmatch(path)
    try:
        with active.lock:
            state = progress.read()
            if navigation and (state != navigation.row.state
                               or active.document is not navigation.row.document):
                raise RecordingOpenConflict()
            if not watch:
                require_recording_fresh_v1(active, "sessions")
                if active.live.effort is not None:
                    active.live.configure(None)
            document, generation = active.document, active.generation
            coordinator, epoch = session_source_epoch(active)
            worker = app.session_batch.worker
            binding = job.proof(active, state)
            current = state and state["source"] == document.content_fingerprint and (
                state["file"] == file_identity(active.path))
            if navigation and not current:
                raise RecordingOpenConflict()
        guard = None
        def final():
            if guard:
                guard()
            with active.lock, app.lock:
                now = progress.read()
                if (active.document is not document or active.generation != generation
                        or coordinator.generation != epoch
                        or app.managed_stateful.active_session is not active
                        or job.proof(active, now) != binding
                        or path == OVERVIEW and now != state
                        or watch and watch[2] == "results" and now["refs"] != state["refs"]):
                    raise RecordingOpenConflict()
                if not watch or watch[2] == "results":
                    require_recording_fresh_v1(active, "sessions")
        handler._retained_delivery_guard = final
        if watch and (not current or watch[1] != binding):
            raise RecordingOpenConflict()
        title = managed_name(locale, app.frontend_profile.document, "sessions",
                             document.state.session_id)
        player = player_name(locale, document.state.players, document.state.local_player_id)
        if not watch:
            title = member_label(app, active, locale) or title
        body = '<p>' + escape(title + " · " + player) + '</p>'
        detail = origin[0].rsplit("/", 1)[0] if origin else None
        recording = detail + "/recording" if detail else "/sessions/current"
        body += link(locale, recording + "#session-recording", "batch.back")
        if path == DECISIONS or DECISION.fullmatch(path):
            with active.lock:
                notice, attempt = active.evidence_notice, active.execution_attempt
            selection, archive_guard = _decision_archive(app, navigation, notice)
            with active.lock:
                if (active.evidence_notice is not notice or active.execution_attempt is not attempt
                        or active.document is not document or active.generation != generation
                        or active.retired or app.managed_stateful.active_session is not active):
                    raise RecordingOpenConflict()
                view = project_recorded_session_decisions_v1(active)
                body += '<p>' + link(locale, PAGE, "batch.session") + '</p>'
                body += '<h2>' + translated(locale, "match_nav.single") + '</h2>'
                from .pickup_review import review_form
                body += review_form(app, active, locale, default_effort, session=True)
                chosen = next((row for row in view.decisions if path.endswith(row.selection)), None)
                if chosen is None and path != DECISIONS:
                    raise RecordingOpenConflict()
                active.review_page = path
                chosen = chosen or next(iter(view.decisions), None)
                if len(view.decisions) > 1:
                    body += '<ul>' + ''.join(f'<li><a href="{DECISIONS}/{row.selection}">'
                        + _decision_label(locale, document.state.players, row) + '</a></li>'
                        for row in view.decisions) + '</ul>'
                body += render_recorded_session_decisions_v1(active, locale=locale,
                    view=view, selected=chosen, default_effort=default_effort)
                body += disclosure(locale, "analysis.technical", _analysis_controls(active, locale,
                    project_task_first_session_v1(active.state), default_effort))
                body += session_receipt(active, locale) + _analysis_result(
                    active, locale, title, decision_page=True)
                if selection:
                    from .saved_match_analyses import direct_selection, selection_form
                    scope, manifest, entry = selection
                    direct, _ = direct_selection(app, active, entry, "session")
                    body += selection_form(scope, manifest, entry, locale, origin=direct)
                guard = session_delivery_guard(app, active, archive_guard=archive_guard)
        else:
            running = current and worker and worker.active is active and (
                worker.state["run"] == state["run"])
            phase = ("stopping" if worker.stop.is_set() else "working") if running else (
                "paused" if current and state["phase"] == "working" else state and state["phase"])
            access = BatchAccess()
            if not running and (not watch or watch[2] == "status"):
                access = batch_access(app, active, session=True,
                    state=state if current else None, poll=bool(watch))
            restriction = access.restriction
            if current:
                cached = app.session_batch.plan
                if not cached or cached[:2] != (binding, generation):
                    coverage, rows = job.plan(active, parse_rollout_settings(state["settings"]),
                                       state["supplements"].get("1", {}), _retained_cent(state))
                    pickup = session_pickup_decision(document, replace(parse_rollout_settings(
                        state["settings"]), objective="complete_settlement"), recorded=True)
                    total = sum(reason is None for _, _, reason, _, _ in rows) + bool(pickup)
                    settings = replace(parse_rollout_settings(state["settings"]),
                                       objective="complete_settlement")
                    auctions = tuple(d for _, d in session_auction_observations(document, settings))
                    total += sum(isinstance(d, AuctionDecision) for d in auctions)
                    recorded_count = coverage.local_play_count + bool(pickup) + len(auctions)
                    cached = app.session_batch.plan = (binding, generation, total, recorded_count)
                summary = progress_status(locale, state, "batch.session_stopping"
                    if phase == "stopping" else "whole_review." + phase,
                    assessable=cached[2], recorded=cached[3], access=access)
            if watch and watch[2] == "status":
                handler._send_json(200, {"phase": phase, **summary,
                                         "revision": result_revision(state)})
                return
            if watch:
                fragment, guard = comparisons(app, active, state, locale)
                handler._send_bytes(200, fragment.encode(), content_type="text/html; charset=utf-8",
                                    extra_headers=(("X-Result-Revision", result_revision(state)),))
                return
            body += '<h2>' + translated(locale, "batch.session") + '</h2>'
            body += link(locale, detail + "/review" if detail else DECISIONS, "match_nav.single")
            if current:
                poll = None if origin else f"{PAGE}/watch/{binding}"
                body += progress_panel(locale, poll, summary, state["settings"])
                action = "cancel" if running else "resume"
                if summary.get("can_resume", True):
                    body += f'<div data-batch-{action}>' + form(locale, PAGE + "/" + action,
                        hidden("binding", binding), "whole_review." + action) + '</div>'
                if running:
                    body += '<div data-batch-resume hidden>' + form(locale, PAGE + "/resume",
                        hidden("binding", binding), "whole_review.resume") + '</div>'
                refresh = origin[0] if origin else PAGE
                body += '<div data-batch-native>' + link(locale, refresh, "whole_review.refresh")
                if not origin:
                    body += link(locale, OVERVIEW, "whole_review.overview")
                body += '</div>'
                if path == OVERVIEW:
                    fragment, guard = comparisons(app, active, state, locale, navigation=navigation)
                    body += (fragment if origin else
                             f'<div data-batch-results data-revision="{result_revision(state)}">'
                             f'{fragment}</div>')
                else:
                    body += '<div data-batch-results></div>'
            if (not running and path != OVERVIEW
                    and not (current and restriction == "unsupported_source")):
                if restriction and (not current or phase == "finished" and access.can_resume):
                    body += paragraph(locale, "automatic.state." + restriction)
                objectives = ["complete_settlement", "played_game_goal"]
                if recorded_cent_authority(active):
                    objectives.insert(0, CENT_OBJECTIVE)
                default = state["settings"]["objective"] if current else objectives[0]
                fields = hidden("binding", binding) + select_field(locale, "objective",
                    "rollout.objective", [(v, text(locale, "rollout.objective." + v))
                                          for v in objectives], default)
                fields += effort_select(locale, "analysis_effort", "analysis.effort",
                                        default_effort)
                feedback = start_feedback(app, active, binding)
                if feedback:
                    fields += hidden("retry_generation", feedback.feedback_generation)
                fields += disclosure(locale, "batch.calculation",
                    input_field(locale, "random_seed", "rollout.seed", "0"), technical=True)
                assumptions = ""
                for k in sorted({k for root in roots(active)
                                 for k in missing_rollout_settlement_inputs(root)}):
                    assumptions += input_field(locale, "analysis_" + k, "rollout.analysis_" + k)
                if assumptions:
                    fields += disclosure(locale, "whole_review.assumptions",
                        paragraph(locale, "whole_review.assumptions_help") + assumptions)
                start = form(locale, PAGE + "/start", fields, "batch.game_start", primary=True)
                body += disclosure(locale, "whole_review.new", start) if current else start
        return_to = origin[0] if origin and origin["destination"] == "overview" else path
        handler._rendered_language_source = capture_language_source_v1(app, return_to,
            session_batch_binding=binding if path in (PAGE, OVERVIEW) else None)
        handler._content_page("/sessions", return_to=return_to, title=title, content=body,
            feedback_identity=active, feedback_family="sessions", untranslated_workflow_body=False,
            analysis=True, status=status)
    except (OSError, RuntimeError, ValueError, SkatMindError) as error:
        handler._retained_delivery_guard = None
        if navigation:
            raise RecordingOpenConflict() from error
        handler._send_common_error(409)
