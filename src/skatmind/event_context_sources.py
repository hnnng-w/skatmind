"""Existing recording adapters; settlement facts are derived without Card analysis."""

from .event_context_contracts import (
    EventBindingV1,
    ParticipantMapV1,
    RecordingKeyV1,
    RecordingVersionV1,
    identity,
    position,
)
from .event_context_projection import (
    DecisionCutoffV1,
    DeclarationFactV1,
    GameSignatureV1,
    OutcomeFactV1,
    RecordingFactsV1,
    reported_result_fingerprint,
)
from .historical_game import build_historical_game_record, build_historical_game_summary
from .match_capture_game_updates import _validated_trace
from .match_historical_materialization import (
    _materialize_match_observed_game_historical_from_reconstruction_v1,
)
from .match_observed_reconstruction import build_match_observed_game_reconstruction_v1
from .match_workspace_persistence_codec import resume_match_workspace_document_v1
from .match_workspace_persistence_contracts import MatchWorkspacePersistenceDocumentV1
from .match_workspace_rotation import build_match_workspace_seat_assignment_v1
from .performance_rating import get_game_outcome_for_rating
from .recorded_completion import RecordingBoundary
from .session_historical_export import export_session_historical_game_request_v1
from .session_persistence_codec import resume_session_document_v1
from .session_persistence_contracts import SessionPersistenceDocumentV1
from .session_transitions import replay_session_state_v1

# These paths establish ordinary or accepted-concession outcomes without a proof
# search. Other Session endings remain explicitly unsettled for this adapter.
ESTABLISHED_SESSION_ENDINGS = ("normal_completion", "declarer_concession", "defender_concession")


def recording_version_v1(document):
    if type(document) is MatchWorkspacePersistenceDocumentV1:
        return RecordingVersionV1(source=RecordingKeyV1(family="match",
            product_id=document.workspace.match_definition.match_id),
            content_fingerprint=document.content_fingerprint, revision=document.workspace.revision)
    if type(document) is SessionPersistenceDocumentV1:
        return RecordingVersionV1(source=RecordingKeyV1(family="session",
            product_id=document.state.session_id), content_fingerprint=document.content_fingerprint,
            revision=document.state.revision)
    raise ValueError("Expected a strict Match or Session persistence document.")


def recording_players_v1(document):
    if type(document) is MatchWorkspacePersistenceDocumentV1:
        definition = document.workspace.match_definition
        return tuple(p.player_id for p in definition.participants), definition.perspective_player_id
    if type(document) is SessionPersistenceDocumentV1:
        return tuple(p.player_id for p in document.state.players), document.state.local_player_id
    raise ValueError("Expected an exact supported recording document.")


def build_event_binding_v1(document, *, game_position=None, player_map=None,
                           selected_player_id=None):
    players, selected = recording_players_v1(document)
    # Existing perspective is authoritative; full-deal Sessions without a local
    # player may explicitly identify one existing participant when first attached.
    if selected is None:
        selected = selected_player_id
    elif selected_player_id is not None and selected_player_id != selected:
        raise ValueError("Do not replace the recording's selected participant.")
    mapping = {player: player for player in players} if player_map is None else player_map
    if set(mapping) != set(players):
        raise ValueError("Participant mapping must cover the actual recording players exactly.")
    return EventBindingV1(attached_source=recording_version_v1(document),
        game_position=game_position,
        players=tuple(ParticipantMapV1(source_player_id=player, event_player_id=mapping[player])
                      for player in players), source_selected_player_id=selected)


def validate_session_match_seats_v1(context, session, binding, match_document):
    """An explicit mapping must also respect the fixed Match's actual rotation."""
    from .match_workspace_rotation import build_match_workspace_seat_assignment_v1

    match_binding = context.binding(recording_version_v1(match_document).source)
    if match_binding is None:
        raise ValueError("The supplied Match is not attached to this event.")
    seats = build_match_workspace_seat_assignment_v1(match_document.workspace.match_definition,
                                                     binding.game_position)
    for player in session.state.players:
        expected = match_binding.player(getattr(seats, player.seat + "_player_id"))
        if binding.player(player.player_id) != expected:
            raise ValueError("Session participant mapping contradicts Match seat rotation.")


def _normalize_event_participants(value, seats):
    """Normalize only explicit participant-reference fields in supported event structures."""
    if isinstance(value, list):
        return [_normalize_event_participants(item, seats) for item in value]
    if not isinstance(value, dict):
        return value
    singular = {"conceding_defender_player_id", "exposing_defender_player_id",
                "shown_to_defender_player_id", "defender_player_id"}
    result = {}
    for name, item in value.items():
        if name in singular:
            result[name] = None if item is None else seats[item]
        elif name == "consenting_defender_player_ids":
            result[name] = [seats[player] for player in item]
        else:
            result[name] = _normalize_event_participants(item, seats)
    return result


def _settled_fact(record, number):
    summary = build_historical_game_summary(record)
    settlement = summary.get("final_settlement_summary", {})
    outcome, score = get_game_outcome_for_rating(settlement), settlement.get("settlement_score")
    if (settlement.get("is_complete") is not True or outcome not in (
            "declarer_win", "declarer_loss") or type(score) is not int):
        return OutcomeFactV1(position=number, status="unsettled")
    # Normalize only identity aliases, not game facts. Equal outcomes alone do not
    # make two complete contradictory recordings the same accounting evidence.
    from .historical_game import build_serializable_historical_record

    value = build_serializable_historical_record(record)
    seats = {player.player_id: player.seat for player in record.players}
    value.pop("game_id")
    value.pop("played_at", None)
    for player in value["players"]:
        player["player_id"] = seats[player["player_id"]]
        player.pop("player_label", None)
        player["initial_hand"] = sorted(player["initial_hand"])
    value["declarer_player_id"] = seats[record.declarer_player_id]
    for trick in value["tricks"]:
        trick["leader_player_id"] = seats[trick["leader_player_id"]]
        for play in trick["plays"]:
            play["player_id"] = seats[play["player_id"]]
    value["skat"] = sorted(value["skat"])
    value["discarded_cards"] = sorted(value["discarded_cards"])
    for field in ("game_end", "game_events"):
        if field in value:
            value[field] = _normalize_event_participants(value[field], seats)
    return OutcomeFactV1(position=number, status="settled", declarer_id=record.declarer_player_id,
        outcome=outcome, settlement_score=score, evidence_fingerprint=identity("outcome", value))


def _signature(number, players, declarer, declaration, plays):
    from .game_declaration import build_serializable_game_declaration

    seats = {player.player_id: player.seat for player in players}
    known = {} if declaration is None else build_serializable_game_declaration(declaration)
    if declarer is not None:
        known["declarer_seat"] = seats[declarer]
    prefix, fingerprints = [], []
    for actor, card in plays:
        prefix.append([seats[actor], card])
        fingerprints.append(identity("observed_trace", prefix))
    return GameSignatureV1(position=number, declaration=tuple(
        DeclarationFactV1(name=name, value=str(value))
        for name, value in sorted(known.items()) if value is not None),
        trace_prefixes=tuple(fingerprints))


def _completion_fact(boundary, number, signature, players):
    result = boundary.result()
    if result.score is None:
        if boundary.end == "null_failure":
            return OutcomeFactV1(position=number, status="unsettled", version=2,
                declarer_id=boundary.declarer, outcome="declarer_loss")
        return OutcomeFactV1(position=number, status="unsettled")
    seats = {player.player_id: player.seat for player in players}
    # Bindings map each source's seats to the event table. The local game
    # number and source IDs identify a recording, not its settlement evidence.
    evidence = {
        "declaration": {fact.name: fact.value for fact in signature.declaration},
        "trace_prefixes": list(signature.trace_prefixes),
        "observations": [
            {**event.to_dict(), "player_id": seats[event.player_id] if event.player_id else None}
            for event in boundary.events
        ],
        "initial_hands": {seats[owner]: sorted(cards) for owner, cards in boundary.initial_hands
                          if cards},
        "original_skat": sorted(boundary.skat),
        "final_discards": sorted(boundary.discards),
        "known_declarer_hand": (
            sorted(boundary.known_remaining) if boundary.known_remaining is not None else None
        ),
        "end": boundary.end,
        "winner": result.winner,
        "declarer_points": result.declarer_points,
        "recipient": result.recipient,
        "awarded_cards": result.awarded_cards,
        "overbid": result.overbid,
        "score": result.score,
    }
    return OutcomeFactV1(position=number, status="settled", declarer_id=boundary.declarer,
        outcome="declarer_win" if result.score > 0 else "declarer_loss",
        settlement_score=result.score,
        evidence_fingerprint=identity("outcome", evidence))


def _normal_match_fact(workspace, game, number):
    materialized = _materialize_match_observed_game_historical_from_reconstruction_v1(
        workspace, reconstruction=build_match_observed_game_reconstruction_v1(game))
    return (_settled_fact(materialized.historical_game, number)
            if materialized.status == "available" else
            OutcomeFactV1(position=number, status="unsettled"))


def _match_fact(workspace, game, number, signature):
    rule_end = (_validated_trace(game).recording_rule_end
                if game.declaration and game.declaration.game_type == "null" else None)
    boundary = RecordingBoundary.match(game, rule_end)
    if boundary.matador_conflict:
        return OutcomeFactV1(position=number, status="source_conflict")
    if len(game.plays) == 30 and not game.gift_ending:
        fact = _normal_match_fact(workspace, game, number)
        if fact.status == "settled" or not rule_end:
            return fact
    if game.gift_ending or rule_end:
        return _completion_fact(boundary, number, signature, game.players)
    return OutcomeFactV1(position=number, status="unfinished")


def build_recording_facts_v1(document, *, through_position=36, decision_position=None,
                             selected_player_id=None, work_hook=None):
    """Strict source validation, then only requested earlier outcomes and target actors."""
    from .euroskat_observation import GIFT_ENDINGS

    position(through_position, zero=True)
    if type(document) is MatchWorkspacePersistenceDocumentV1:
        document = resume_match_workspace_document_v1(document.to_dict()).document
        workspace = document.workspace
        outcomes, decisions, signatures = [], [], []
        for slot in workspace.slots[:through_position]:
            if work_hook is not None:
                work_hook()
            number = slot.match_position
            if slot.result_only is not None:
                result = slot.result_only
                seats = build_match_workspace_seat_assignment_v1(workspace.match_definition, number)
                seat = next(name for name in ("forehand", "middlehand", "rearhand")
                            if getattr(seats, name + "_player_id") == result.declarer_player_id)
                signatures.append(GameSignatureV1(position=number, trace_prefixes=(),
                    declaration=(DeclarationFactV1(name="declarer_seat", value=seat),)))
                outcome = "declarer_win" if result.result == "won" else "declarer_loss"
                outcomes.append(OutcomeFactV1(position=number, status="settled",
                    declarer_id=result.declarer_player_id, outcome=outcome,
                    settlement_score=result.settled_game_value, evidence_fingerprint=
                    reported_result_fingerprint(seat, outcome, result.settled_game_value)))
                continue
            if slot.observed_game is not None:
                game = slot.observed_game
                signatures.append(_signature(number, game.players, game.declarer_player_id,
                    game.declaration, tuple((play.player_id, play.card) for play in game.plays)))
            if slot.slot_kind in ("empty", "passed_deal"):
                outcomes.append(OutcomeFactV1(position=number,
                    status="missing" if slot.slot_kind == "empty" else "passed"))
            else:
                outcomes.append(_match_fact(workspace, game, number, signatures[-1]))
        if decision_position is not None:
            position(decision_position)
            game = workspace.slots[decision_position - 1].observed_game
            if game is not None:
                decisions = [DecisionCutoffV1(position=decision_position,
                    decision_index=index, actor_id=play.player_id, game_id=game.game_id)
                    for index, play in enumerate(game.plays, 1)]
    elif type(document) is SessionPersistenceDocumentV1:
        document = resume_session_document_v1(document).document
        projection = replay_session_state_v1(document.state)
        outcomes, decisions, signatures = [], [], []
        if through_position:
            signatures.append(_signature(1, projection.players, projection.declarer_player_id,
                                         projection.declaration, projection.plays))
            fact = OutcomeFactV1(position=1,
                status="passed" if projection.game_end_reason == "passed_deal" else
                "unfinished" if projection.phase != "ended" else "unsettled")
            boundary = (RecordingBoundary.session(projection)
                        if projection.declaration and projection.declarer_player_id else None)
            if boundary and boundary.matador_conflict:
                fact = OutcomeFactV1(position=1, status="source_conflict")
            elif projection.game_end_reason in GIFT_ENDINGS.values():
                fact = _completion_fact(boundary, 1, signatures[-1], projection.players)
            elif (projection.game_end_reason in ESTABLISHED_SESSION_ENDINGS
                    and document.state.validation.historical_export.status == "available"):
                exported = export_session_historical_game_request_v1(document.state)
                if exported.status == "available":
                    record = build_historical_game_record(
                        exported.request.to_dict()["document"]["historical_game_input"])
                    fact = _settled_fact(record, 1)
            if projection.recording_rule_end and fact.status in ("unfinished", "unsettled"):
                fact = _completion_fact(boundary, 1, signatures[-1], projection.players)
            elif (fact.status == "unsettled" and projection.game_end_reason == "normal_completion"
                    and projection.observations):
                fact = _completion_fact(boundary, 1, signatures[-1], projection.players)
            outcomes.append(fact)
        if decision_position is not None:
            decisions = [DecisionCutoffV1(position=1, decision_index=index, actor_id=actor,
                                          game_id=projection.game_id)
                         for index, (actor, _card) in enumerate(projection.plays, 1)]
    else:
        raise ValueError("Expected a strict supported recording document.")
    players, selected = recording_players_v1(document)
    if selected is None:
        selected = selected_player_id
    return RecordingFactsV1(source=recording_version_v1(document), player_ids=players,
        selected_player_id=selected, outcomes=tuple(outcomes), decisions=tuple(decisions),
        signatures=tuple(signatures))
