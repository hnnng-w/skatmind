"""Strict, non-executing admission of retained original-ten comparisons."""

import json
from dataclasses import asdict, dataclass
from fractions import Fraction

from .auction_comparison import AuctionComparison, AuctionRow, ListPointsRow
from .auction_decision import (
    LIST_POINTS,
    REFERENCE_POINTS,
    SCORE_POLICY,
    AuctionDecision,
    match_auction_decision,
    session_auction_decision,
)
from .auction_policy import plan
from .automatic_learning_codec import canonical_json, fingerprint, integer
from .automatic_learning_compatibility import comparison_payload, execution_header
from .automatic_learning_contracts import EvidenceEntryV1
from .automatic_learning_objects import StoredObjectV1
from .automatic_match_evidence import MatchCaptureCandidate, UnsupportedMatchEvidence
from .automatic_pickup_evidence import saved_cent_binding
from .whole_game_rollout_contracts import WholeGameRolloutSettingsV1


def auction_request(decision):
    request = {**asdict(decision), "method": decision.method}
    if decision.objective == LIST_POINTS:
        request["policy"] = {"id": SCORE_POLICY, "reference_points": REFERENCE_POINTS,
                             "remaining_including_current": 37 - decision.position}
    return json.loads(json.dumps(request))


def auction_result(result):
    def rows(values):
        encoded = []
        for r in values:
            row = {"action": r.action, "wins": r.wins, "defended": r.defended,
                   "passed_out": r.passed_out}
            if isinstance(r, ListPointsRow):
                row.update(expected_points=list(r.expected.as_integer_ratio()),
                           expected_downside=list(r.expected_downside.as_integer_ratio()),
                           preference=list(r.preference.as_integer_ratio()))
            else:
                row["expected"] = list(r.expected.as_integer_ratio())
            encoded.append(row)
        return encoded

    return {
        "request": fingerprint(result.decision.method, auction_request(result.decision)),
        "status": result.status,
        "common_samples": result.common_samples,
        "plan": asdict(result.plan),
        "best": list(result.best),
        "transitions": result.transitions,
        "unsupported": list(result.decision.unsupported),
        "money_basis": result.money_basis,
        **({"net_gaps": list(result.net_gaps)} if result.net_gaps else {}),
        "score_context": list(result.score_context) if result.score_context else None,
        "rows": rows(result.rows),
        "conditional_settlement_rows": rows(result.conditional_rows),
    }


@dataclass(frozen=True, slots=True)
class RetainedAuction:
    source: object
    entry: EvidenceEntryV1
    comparison: AuctionComparison

    def download(self, kind):
        if kind == "request":
            data = auction_request(self.comparison.decision)
        elif kind == "result":
            data = auction_result(self.comparison)
        else:
            raise KeyError("Unknown auction artifact.")
        return f"auction-{kind}.json", canonical_json(data) + b"\n"


def build_auction_candidate(source_object, record, result):
    d = result.decision
    if d.actual is None or d.source_fingerprint != record.source_version.content_fingerprint:
        raise ValueError("An exact recorded action is required.")
    request = auction_request(d)
    kind = f"{record.source_version.source.family}_auction"
    codec = 2 if kind == "session_auction" else 5 if d.objective == LIST_POINTS else 6
    obj = StoredObjectV1(
        area="reports",
        kind=kind,
        codec_version=codec,
        dependencies=(record.object_ref,),
        payload=canonical_json({**execution_header(kind, codec),
                                "request": request, "result": auction_result(result)}),
    )
    entry = EvidenceEntryV1(
        evidence_class="auction",
        source_version_id=record.source_version.identity,
        envelope=obj.reference,
        situation=None,
        semantic_fingerprint=fingerprint(d.method, request),
    )
    return MatchCaptureCandidate(record, entry, (source_object, obj))


def _fraction(pair):
    num, den = pair
    integer(den, 1)
    if type(num) is not int:
        raise ValueError("Expected an exact signed value.")
    return Fraction(num, den)


def _archived_table_score(doc, position, codec):
    """Reconstruct pre-capacity scores only for their exact archive versions."""
    from .auction_money import _table_totals
    from .event_context_sources import _normal_match_fact, build_recording_facts_v1
    from .recorded_completion import RecordingBoundary

    facts = build_recording_facts_v1(doc, through_position=position - 1)
    settlements = []
    for fact in facts.outcomes:
        game = doc.workspace.slots[fact.position - 1].observed_game
        if fact.status == "passed":
            continue
        if codec <= 2 and game and not game.gift_ending:
            if len(game.plays) < 30:
                return None
            if game.declaration.game_type == "null":
                fact = _normal_match_fact(doc.workspace, game, fact.position)
        if game and game.gift_ending and fact.status == "source_conflict":
            # Codecs 1/2 trusted the count; 3 checked membership but not capacity.
            boundary = RecordingBoundary.match(game, None)
            if codec == 3 and not any(boundary._matador_assignments()):
                return None
            score = boundary._point_result(game.declaration).score
            if score is None:
                return None
            settlements.append((game.declarer_player_id, score))
        elif fact.status == "settled":
            settlements.append((fact.declarer_id, fact.settlement_score))
        else:
            return None
    return _table_totals(facts, position, settlements)


def decode_auction(obj, entry, source):
    codec = obj.codec_version
    points = codec in (2, 3, 4, 5) and obj.kind == "match_auction"
    if obj.kind not in ("match_auction", "session_auction"):
        raise UnsupportedMatchEvidence("Unsupported original-ten comparison version.")
    data = comparison_payload(obj)
    request, result = data["request"], data["result"]
    settings = WholeGameRolloutSettingsV1(**request["settings"])
    doc = source.document
    record = source.record
    family = record.source_version.source.family
    if family == "session":
        integer(request["observation_revision"], 1)
        if request["observation_revision"] > doc.state.revision:
            raise ValueError("Unknown observed Session revision.")
        d = session_auction_decision(
            doc,
            settings,
            binding=saved_cent_binding(request),
            revision=request["observation_revision"],
        )
    else:
        d = match_auction_decision(
            doc.workspace,
            doc.content_fingerprint,
            request["position"],
            settings,
            index=len(request["prefix"]),
            score_for_game=(lambda: _archived_table_score(doc, request["position"], codec))
            if codec in (1, 2, 3) else None,
            objective=LIST_POINTS if points else "tournament_net",
        )
    if (
        not isinstance(d, AuctionDecision)
        or d.actual is None
        or set(data) != {"request", "result"}
        or canonical_json(request) != canonical_json(auction_request(d))
        or entry.semantic_fingerprint != fingerprint(d.method, request)
        or obj.kind != f"{family}_auction"
        or entry.evidence_class != "auction"
        or entry.situation is not None
        or entry.source_version_id != record.source_version.identity
        or obj.dependencies != (record.object_ref,)
        or entry.envelope != obj.reference
    ):
        raise ValueError("The archived request differs from the original-ten observation.")
    count, transitions = result["common_samples"], result["transitions"]
    integer(count)
    integer(transitions)
    complete = result["status"] == "complete"
    basis = result["money_basis"]
    gaps = tuple(result.get("net_gaps", ()))
    if basis is not None or gaps:
        if not (complete and d.cent and basis in ("gross", "net")
                and (basis == "gross") == bool(gaps)):
            raise ValueError("A Cent basis requires a complete single-basis comparison.")
        permitted = {"passed_posting_unknown"}
        if d.cent.provider_fees:
            permitted.add("defender_fee_allocation")
            if Fraction(d.cent.tariff).denominator != 1:
                permitted.add("fractional_principal_posting")
        else:
            permitted.add("local_fees_unknown")
        if tuple(sorted(set(gaps))) != gaps or not set(gaps) <= permitted:
            raise ValueError("Invalid personal posting gaps for these Cent terms.")
    if (
        count > settings.requested_worlds
        or transitions > settings.max_card_transitions
        or complete
        and count != settings.requested_worlds
        or result["status"]
        not in (
            "complete",
            "wall_clock_timeout",
            "transition_budget_exhausted",
            "preparation_budget_exhausted",
            "field_facts_missing",
            "net_unavailable",
            "passed_posting_unknown",
        )
        or result["status"] == "field_facts_missing"
        and (family != "match" or points)
        or complete
        and family == "match" and not points
        or result["status"] in ("net_unavailable", "passed_posting_unknown")
        and not d.cent
    ):
        raise ValueError("Invalid retained original-ten outcome.")
    rows = []
    conditional = result["status"] == "field_facts_missing"
    if conditional and count != settings.requested_worlds:
        raise ValueError("A conditional comparison requires complete common coverage.")
    for raw in result["conditional_settlement_rows"] if conditional else result["rows"]:
        for field in ("wins", "defended", "passed_out"):
            integer(raw[field])
            if raw[field] > count:
                raise ValueError("More outcomes than common deals.")
        if raw["passed_out"] + max(raw["wins"], raw["defended"]) > count:
            raise ValueError("Passed games cannot be wins or defenses.")
        mean = _fraction(raw["expected_points"] if points else raw["expected"])
        fields = (raw["action"], mean, raw["wins"], raw["defended"], raw["passed_out"])
        if points:
            loss = _fraction(raw["expected_downside"])
            if (loss < 0 or mean + loss < 0 or (loss * count).denominator != 1
                    or (mean * count).denominator != 1):
                raise ValueError("Invalid mean personal list contribution or downside.")
            rows.append(ListPointsRow.from_means(*fields, loss, d.downside_weight))
        else:
            rows.append(AuctionRow(*fields))
    if tuple(r.action for r in rows) != (d.actions if complete or conditional else ()):
        raise ValueError("Incomplete legal action coverage.")
    comparison = AuctionComparison(
        d,
        result["status"],
        count,
        () if conditional else tuple(rows),
        plan(d.starting_hand),
        transitions,
        basis,
        d.table_score,
        tuple(rows) if conditional else (),
        gaps,
    )
    if canonical_json(result) != canonical_json(auction_result(comparison)):
        raise ValueError("Noncanonical original-ten comparison.")
    return RetainedAuction(source, entry, comparison)
