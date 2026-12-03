"""Transient Hand editor for the perspective auction winner. No recording mutations."""

import hmac
import re
import secrets
from dataclasses import dataclass, replace
from urllib.parse import urlencode

from skatmind.auction_comparison import AuctionComparison
from skatmind.bidding import replay_bidding
from skatmind.game_declaration import VALID_DECLARATION_GAME_TYPES
from skatmind.session_transitions import replay_session_state_v1

from .bidding_capture import _require_fresh, bidding_binding
from .compact_declaration_http import DeclarationConflict
from .match_declaration_drafts import EVIDENCE_FIELDS, MATCH_RECORDING_FORM_ID

SESSION_FORM_ID = "session-hand-declaration"
FLAGS = ("schneider_announced", "schwarz_announced", "ouvert")


@dataclass(frozen=True, slots=True)
class HandDraft:
    source: str
    identity: str
    values: dict[str, str | bool]
    opened: bool = True


@dataclass(frozen=True, slots=True)
class NativeHandReturn:
    """Deliver submitted edits only after the actual language or Live action succeeds."""

    active: object
    session: bool
    previous: HandDraft
    updated: HandDraft
    anchor = "#hand-draft"

    def apply(self, app):
        managed = app.managed_stateful
        with managed.session_lifecycle_lock if self.session else managed.match_lifecycle_lock:
            current = managed.active_session if self.session else managed.active_match
            if current is not self.active:
                raise DeclarationConflict()
            with current.lock if self.session else current.capture.lock:
                if (current.hand_draft is not self.previous
                        or bidding_binding(current, self.session) != self.updated.source):
                    raise DeclarationConflict()
                _require_fresh(current, self.session)
                current.hand_draft = self.updated


def winner_turn(seats, actor, events):
    if actor and events:
        turn = replay_bidding(seats, events)
        if turn.declarer == actor:
            return turn
    return None


def current_draft(active, source):
    draft = active.hand_draft
    return draft if draft and draft.source == source else None


def hand_view(source, draft):
    return source + "." + (draft.identity if draft else "choice")


def owner_id(session):
    return SESSION_FORM_ID if session else MATCH_RECORDING_FORM_ID


def _checked_source(active, session, fields):
    source = bidding_binding(active, session)
    draft = current_draft(active, source)
    expected = hand_view(source, draft)
    revision = active.state.revision if session else active.workspace.revision
    if (fields.get("expected_revision") != str(revision)
            or not session and fields.get("match_position") != str(active.selected_position)
            or not hmac.compare_digest(fields.get("hand_view", "").encode(), expected.encode())):
        raise DeclarationConflict()
    _require_fresh(active, session)
    if session:
        facts = replay_session_state_v1(active.state)
        turn = winner_turn(facts.player_ids, facts.local_player_id, facts.bidding)
        closed = facts.picked_up or facts.declaration
    else:
        slot = active.workspace.slots[active.selected_position - 1]
        game = slot.observed_game
        if not game:
            raise DeclarationConflict()
        turn = winner_turn(tuple(p.player_id for p in game.players),
                           game.perspective_player_id, slot.bidding)
        closed = slot.picked_up or game.declaration
    if not turn or closed or fields.get("managed_handle") != active.handle:
        raise DeclarationConflict()
    return source, draft


def strip_hand_controls(active, fields, *, session):
    """Only invoked for this marked owner; ordinary declarations retain their exact shape."""
    _, draft = _checked_source(active, session, fields)
    if fields.get("hand_game") != "true":
        raise ValueError("Expected a Hand declaration.")
    if not (draft and draft.opened) and (
            fields.get("recording_action", "set_declaration") == "set_declaration"):
        raise DeclarationConflict()
    for key in ("hand_view", "analysis_effort", "apply_block"):
        fields.pop(key, None)
    # Native radio groups have no successful control before the first selection.
    fields.setdefault("game_type", "")
    return draft if draft and draft.opened else None


def hand_values(fields):
    game = fields.get("game_type", "")
    count = fields.get("matadors", "")
    if (game and game not in VALID_DECLARATION_GAME_TYPES or len(count) > 2048
            or any(fields[k] != "true" for k in FLAGS if k in fields)):
        raise ValueError("Invalid declaration draft.")
    return dict(game_type=game, matadors=count, **{k: k in fields for k in FLAGS})


def _tested_hand(app, active, session, attempt_id, game, level):
    if session:
        from .session_live_advice import expire_changed_cent_advice
        expire_changed_cent_advice(app, active)
    else:
        from .match_live_advice import expire_changed_match_live
        expire_changed_match_live(active, app)
    attempt, result = active.live.attempt, active.live.outcome
    action = f"hand:{game}:{level}"
    if (not attempt or attempt.presentation_id != attempt_id
            or not isinstance(result, AuctionComparison) or result.status != "complete"
            or result.decision is not attempt.auction or result.decision.phase != "before_pickup"
            or not any(r.action == action for r in result.rows)):
        raise DeclarationConflict()
    return dict(game_type=game, matadors="", ouvert=level == "ouvert",
                schneider_announced=game != "null" and level != "plain",
                schwarz_announced=game != "null" and level in ("schwarz", "ouvert"))


def _native_request(parts, fields, session, page):
    action = parts[0]
    if action == "language" and len(parts) == 4 and parts[1] in ("de", "en"):
        return "/actions/profile/language", dict(language=parts[1], profile_generation=parts[2],
            return_to=page, _frontend_language_context=parts[3])
    if (action not in ("start", "effort", "stop") or len(parts) != 2
            or not re.fullmatch("[0-9a-f]{64}", parts[1])):
        raise ValueError("Invalid native Hand editor control.")
    payload = {key: fields[key] for key in ("managed_handle", "expected_revision")}
    payload["live_binding"] = parts[1]
    if action == "effort":
        payload.update({key: fields[key] for key in ("analysis_effort", "apply_block")
                        if key in fields})
    return ("/sessions/live-" if session else "/matches/live-") + action, payload


def handle_hand_navigation(handler, path, parsed):
    """A named non-save submitter uses the declaration owner, never its mutation dispatch."""
    session = path == "/sessions/command"
    app = handler.server.app_context
    managed = app.managed_stateful
    relay = None
    with managed.session_lifecycle_lock if session else managed.match_lifecycle_lock:
        active = managed.active_session if session else managed.active_match
        if active is None or app.recording_task == "/record-after":
            raise DeclarationConflict()
        with active.lock if session else active.capture.lock:
            active.require_attached()
            if any(len(v) != 1 for k, v in parsed.items() if k not in EVIDENCE_FIELDS):
                raise ValueError("Duplicate Hand control.")
            fields = {k: v[0] for k, v in parsed.items() if k not in EVIDENCE_FIELDS}
            if "recording_action" in fields:
                raise ValueError("A Hand navigation cannot also save.")
            source, draft = _checked_source(active, session, fields)
            route = ("/sessions/current" if session else
                     f"/matches/position/{active.selected_position}")
            parts = fields["hand_action"].split(".")
            anchor = "#hand-draft"
            if parts == ["open"]:
                if draft and draft.opened:
                    raise DeclarationConflict()
                active.hand_draft = HandDraft(source, secrets.token_hex(16),
                                              draft.values if draft else {})
            elif parts[0] == "adopt" and len(parts) == 4:
                values = _tested_hand(app, active, session, *parts[1:])
                active.hand_draft = HandDraft(source, secrets.token_hex(16), values)
            elif not draft or not draft.opened:
                raise DeclarationConflict()
            elif parts == ["back"]:
                active.hand_draft = HandDraft(source, secrets.token_hex(16),
                                              hand_values(fields), opened=False)
                anchor = "#auction-help"
            elif parts[0] == "progress":
                attempt = active.live.attempt
                if attempt is None or parts != ["progress", attempt.presentation_id]:
                    raise DeclarationConflict()
                active.hand_draft = replace(draft, values=hand_values(fields))
            else:
                relay = _native_request(parts, fields, session, route)
                handler._native_editor_return = NativeHandReturn(active, session, draft,
                    replace(draft, values=hand_values(fields)))
    if relay is None:
        handler._redirect(route + anchor)
        return
    relay_native_request(handler, *relay, session=session)


def relay_native_request(handler, route, payload, *, session):
    from .match_live_http import handle_match_input

    body = urlencode(payload).encode()
    media = "application/x-www-form-urlencoded"
    handler._prepare_form_submission(route, body, media)
    if route == "/actions/profile/language":
        handler._profile_operation(route, body, media)
    elif session:
        handler._session_input(route, body, media)
    else:
        handle_match_input(handler, route, body, media)
