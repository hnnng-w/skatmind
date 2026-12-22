"""Retain a joint pickup comparison with its exact source; admission executes no play."""

from dataclasses import asdict, dataclass
from fractions import Fraction

from .automatic_learning_codec import (
    canonical_json,
    digest,
    fingerprint,
    integer,
    text,
)
from .automatic_learning_compatibility import comparison_payload, execution_header
from .automatic_learning_contracts import EvidenceEntryV1
from .automatic_learning_objects import StoredObjectV1
from .automatic_match_evidence import MatchCaptureCandidate, UnsupportedMatchEvidence
from .live_cent import LiveCentTerms
from .pickup_comparison import PickupChoice, PickupComparison, PickupRow, pickup_shortlist
from .pickup_decision import match_pickup_decision, session_pickup_decision
from .whole_game_rollout_contracts import WholeGameRolloutSettingsV1


def pickup_request(decision):
    request = asdict(decision)
    for field in ("seats", "starting_hand", "skat"):
        request[field] = list(request[field])
    if decision.cent:
        request["cent"]["players"] = list(decision.cent.players)
        request["terms_identity"] = list(decision.terms_identity)
    if decision.actual:
        request["actual"]["discards"] = list(decision.actual.discards)
    return {**request, "phase": decision.phase, "method": decision.method}


def pickup_result(result):
    decision = result.decision
    ranked = result.ranked
    return {
        "phase": decision.phase,
        "method": decision.method,
        "request_fingerprint": fingerprint("joint_pickup_request_v1", pickup_request(decision)),
        "status": result.status,
        "common_samples": result.common_samples,
        "possible_combinations": result.legal_count,
        "compared_combinations": len(result.rows),
        "best": [
            {"contract": row.choice.contract, "discards": list(row.choice.discards)}
            for row in ranked
            if row.total_value == ranked[0].total_value
        ],
        "transitions": result.transitions,
        "unsupported_contracts": list(result.unsupported_contracts),
        "rows": [
            {
                "choice": {"contract": row.choice.contract, "discards": list(row.choice.discards)},
                "playing_hand": [c for c in decision.cards if c not in row.choice.discards],
                "successes": row.successes,
                "total_value": [row.total_value.numerator, row.total_value.denominator],
            }
            for row in result.rows
        ],
    }


@dataclass(frozen=True, slots=True)
class RetainedPickup:
    source: object
    entry: EvidenceEntryV1
    comparison: PickupComparison

    def download(self, kind):
        if kind == "request":
            data = pickup_request(self.comparison.decision)
        elif kind == "result":
            data = pickup_result(self.comparison)
        else:
            raise KeyError("Unknown pickup artifact.")
        return f"pickup-{kind}.json", canonical_json(data) + b"\n"


def build_pickup_candidate(source_object, record, result):
    if result.decision.actual is None or result.decision.source_fingerprint != (
        record.source_version.content_fingerprint
    ):
        raise ValueError("Retaining a comparison requires the exact observed choice.")
    family = record.source_version.source.family
    request = pickup_request(result.decision)
    obj = StoredObjectV1(
        area="reports",
        kind=f"{family}_pickup",
        codec_version=2,
        dependencies=(record.object_ref,),
        payload=canonical_json({**execution_header(f"{family}_pickup"),
                                "request": request, "result": pickup_result(result)}),
    )
    entry = EvidenceEntryV1(
        evidence_class="pickup",
        source_version_id=record.source_version.identity,
        envelope=obj.reference,
        situation=None,
        semantic_fingerprint=fingerprint("joint_pickup_request_v1", request),
    )
    return MatchCaptureCandidate(record, entry, (source_object, obj))


def saved_cent_binding(request):
    if request["cent"] is None:
        return None
    from .app_web.session_live_cent import CentBinding
    from .event_context_contracts import CENT_TARIFFS

    terms = dict(request["cent"])
    terms["players"] = tuple(terms["players"])
    binding = CentBinding(*request["terms_identity"], LiveCentTerms(**terms))
    text(binding.round_id)
    integer(binding.round_revision)
    digest(binding.context_fingerprint)
    integer(binding.position, 1)
    if (binding.position > 3 or len(binding.terms.players) != 3
            or len(set(binding.terms.players)) != 3 or binding.terms.tariff not in CENT_TARIFFS
            or type(binding.terms.provider_fees) is not bool):
        raise ValueError("Invalid saved Cent terms.")
    for player in binding.terms.players:
        text(player)
    return binding


def decode_pickup(obj, entry, source):
    if obj.kind not in ("match_pickup", "session_pickup"):
        raise UnsupportedMatchEvidence("Unsupported pickup comparison version.")
    data = comparison_payload(obj)
    request, result = data["request"], data["result"]
    settings = WholeGameRolloutSettingsV1(**request["settings"])
    document = source.document
    family = source.record.source_version.source.family
    if family == "session":
        binding = saved_cent_binding(request)
        decision = session_pickup_decision(document, settings, binding=binding, recorded=True)
    else:
        position = next(
            (
                slot.match_position
                for slot in document.workspace.slots
                if slot.observed_game and slot.observed_game.game_id == request["game_id"]
            ),
            None,
        )
        if position is None:
            raise ValueError("Unknown pickup game.")
        decision = match_pickup_decision(
            document.workspace, document.content_fingerprint, position, settings, recorded=True
        )
    if (
        decision is None
        or set(data) != {"request", "result"}
        or canonical_json(request) != canonical_json(pickup_request(decision))
        or entry.semantic_fingerprint != fingerprint("joint_pickup_request_v1", request)
        or obj.kind != f"{family}_pickup"
        or entry.situation is not None
        or entry.evidence_class != "pickup"
        or entry.source_version_id != source.record.source_version.identity
        or obj.dependencies != (source.record.object_ref,)
        or entry.envelope != obj.reference
    ):
        raise ValueError("Retained pickup source or request differs.")
    count = result["common_samples"]
    integer(count)
    integer(result["transitions"])
    if (
        count > settings.requested_worlds
        or result["transitions"] > settings.max_card_transitions
        or result["status"]
        not in (
            "complete",
            "wall_clock_timeout",
            "net_unavailable",
            "preparation_budget_exhausted",
            "transition_budget_exhausted",
        )
        or (result["status"] == "complete") != (count == settings.requested_worlds)
    ):
        raise ValueError("Invalid retained pickup work or status.")
    rows = []
    for raw in result["rows"]:
        choice = PickupChoice(**raw["choice"])
        integer(raw["successes"])
        if not set(choice.discards) <= set(decision.cards) or raw["successes"] > count:
            raise ValueError("Unreconciled pickup candidate.")
        numerator, denominator = raw["total_value"]
        integer(denominator, 1)
        if type(numerator) is not int or count == 0 and numerator != 0:
            raise ValueError("Invalid pickup value.")
        rows.append(PickupRow(choice, raw["successes"], Fraction(numerator, denominator)))
    shortlist, unsupported = pickup_shortlist(decision)
    if (
        not rows
        and (result["unsupported_contracts"] or result["transitions"])
        or result["status"] == "net_unavailable"
        and decision.cent is None
    ):
        raise ValueError("Pickup coverage is inconsistent with the stopped comparison.")
    if rows or count or result["status"] == "complete":
        if (
            tuple(row.choice for row in rows)
            != tuple(choice for choices, _, _ in shortlist for choice in choices)
            or tuple(result["unsupported_contracts"]) != unsupported
            or result["transitions"] < len(rows) * count * 30
        ):
            raise ValueError("Retained comparison differs from the own-hand shortlist.")
        transitions = result["transitions"]
        committed = len(rows) * count * 30
        if (
            result["status"] == "complete"
            and transitions != committed
            or transitions > committed + 30 * len(rows)
        ):
            raise ValueError("Invalid partial common-world transition count.")
    comparison = PickupComparison(
        decision,
        result["status"],
        count,
        tuple(rows),
        tuple(result["unsupported_contracts"]),
        result["transitions"],
    )
    if canonical_json(pickup_result(comparison)) != canonical_json(result):
        raise ValueError("Noncanonical pickup result.")
    return RetainedPickup(source, entry, comparison)
