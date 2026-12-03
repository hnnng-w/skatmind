"""Source-bound native returns from the post-pickup recorder."""

from dataclasses import dataclass, replace

from skatmind.pickup_comparison import PickupComparison

from .bidding_capture import _require_fresh
from .compact_declaration_http import DeclarationConflict
from .live_hand_draft import _native_request, relay_native_request
from .pickup_recording import PickupDraft, checked_entry, pickup_binding, read_draft

PICKUP_OWNER = "pickup-editor"


@dataclass(frozen=True)
class PickupReturn:
    active: object
    session: bool
    previous: PickupDraft | None
    draft: PickupDraft
    anchor = "#prepare-game"

    def apply(self, app):
        managed = app.managed_stateful
        with managed.session_lifecycle_lock if self.session else managed.match_lifecycle_lock:
            current = managed.active_session if self.session else managed.active_match
            if current is not self.active:
                raise DeclarationConflict()
            with current.lock if self.session else current.capture.lock:
                if (current.pickup_draft is not self.previous
                        or pickup_binding(current, self.session) != self.draft.source):
                    raise DeclarationConflict()
                _require_fresh(current, self.session)
                with app.lock:
                    prior_error = app.form_feedback.current(
                        "sessions" if self.session else "matches", active_identity=current)
                current.pickup_draft = replace(self.draft, prior_error=prior_error)


def handle_pickup_navigation(handler, path, values):
    session = path == "/sessions/command"
    app = handler.server.app_context
    managed = app.managed_stateful
    relay = None
    with managed.session_lifecycle_lock if session else managed.match_lifecycle_lock:
        active = managed.active_session if session else managed.active_match
        if active is None or app.recording_task == "/record-after":
            raise DeclarationConflict()
        with active.lock if session else active.capture.lock:
            source = values.get("selection")
            entry = checked_entry(active, values, session)
            if not entry.stage or values.pop("pickup_form", None) != entry.stage:
                raise DeclarationConflict()
            parts = values.pop("pickup_action").split(".")
            values.pop("pickup_progress", None)
            draft = read_draft(source, values, entry)
            route = ("/sessions/current" if session
                     else f"/matches/position/{active.selected_position}")
            if parts[0] in ("adopt", "progress"):
                if session:
                    from .session_live_advice import expire_changed_cent_advice, live_delivery_guard
                    expire_changed_cent_advice(app, active)
                    guard = live_delivery_guard(app, active, None)
                else:
                    from .match_live_advice import (
                        expire_changed_match_live,
                        match_live_delivery_guard,
                    )
                    expire_changed_match_live(active, app)
                    guard = match_live_delivery_guard(app, active)
                attempt, result = active.live.attempt, active.live.outcome
                if (not attempt or not attempt.pickup or parts[1:] != [attempt.presentation_id]
                        or entry.stage != "discards"):
                    raise DeclarationConflict()
                if parts[0] == "adopt":
                    if (not isinstance(result, PickupComparison) or result.status != "complete"
                            or result.decision is not attempt.pickup or not result.ranked
                            or guard is None):
                        raise DeclarationConflict()
                    try:
                        guard()
                    except (OSError, ValueError) as error:
                        raise DeclarationConflict() from error
                    choice = result.ranked[0].choice
                    draft = replace(draft, contract=choice.contract, cards=choice.discards)
            elif parts != ["preview"]:
                revision = active.state.revision if session else active.workspace.revision
                relay = _native_request(parts, dict(values, managed_handle=active.handle,
                    expected_revision=str(revision)), session, route)
                if parts[0] != "language":
                    relay[1]["pickup_progress"] = "show"
            if relay is None:
                active.pickup_draft = draft
            else:
                handler._native_editor_return = PickupReturn(
                    active, session, active.pickup_draft, draft)
    if relay is None:
        handler._redirect(route + "#prepare-game")
    else:
        relay_native_request(handler, *relay, session=session)
