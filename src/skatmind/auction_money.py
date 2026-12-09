"""Bind empirical joint-table draws to a genuine original-ten Match decision."""

from dataclasses import asdict, dataclass
from fractions import Fraction

from .auction_decision import match_auction_decision
from .empirical_tournament_scenarios import (
    POLICY,
    TournamentFieldSheet,
    _joint_leaf,
    _sample_tables,
    _validate_rosters,
)
from .empirical_tournament_sources import (
    evidence_time,
    prepare_population,
    prepare_target,
    score_game,
    supported_match,
)
from .event_context_contracts import TOURNAMENT_RULE
from .event_context_sources import build_recording_facts_v1, recording_version_v1
from .match_workspace_persistence_codec import build_match_workspace_persistence_document_v1
from .mode_accounting import STANDARD_RULE
from .rollout_derivation import rollout_source_fingerprint
from .tournament_money_valuation import (
    Candidate,
    ListGame,
    TournamentModel,
    WorldOutcome,
    evaluate_auction_money,
)
from .whole_game_rollout import _Stopped


def recorded_table_score(workspace, position):
    """Only earlier, settled slots establish the selected player's score and losses."""
    earlier = workspace.slots[: position - 1]
    if any(
        s.slot_kind == "empty" or s.observed_game and len(s.observed_game.plays) < 30
        and not s.observed_game.gift_ending
        for s in earlier
    ):
        return None
    points = losses = 0
    if any(s.slot_kind != "passed_deal" for s in earlier):
        doc = build_match_workspace_persistence_document_v1(workspace)
        facts = build_recording_facts_v1(doc, through_position=position - 1)
        seat = facts.player_ids.index(facts.selected_player_id)
        for game in facts.outcomes:
            if game.status == "passed":
                continue
            if game.status != "settled":
                return None
            points += score_game(
                facts.player_ids, ListGame(game.declarer_id, game.settlement_score)
            )[seat]
            losses += game.declarer_id == facts.selected_player_id and game.settlement_score < 0
    return points, losses, 37 - position


@dataclass(frozen=True, slots=True)
class AuctionMoneySources:
    target: object
    context: object
    field: TournamentFieldSheet
    donors: tuple

    def prepare(self, decision, work):
        target, context, field = self.target, self.context, self.field
        position = decision.position
        version = recording_version_v1(target)
        cutoff = evidence_time(target.workspace.match_definition.played_at)
        if (
            type(field) is not TournamentFieldSheet
            or field.source != version
            or (field.event_id, field.series_id, field.game_position)
            != (context.event_id, context.series_id, position)
        ):
            raise ValueError("The factual sheet must belong to this exact Match game.")
        expected = match_auction_decision(
            target.workspace,
            target.content_fingerprint,
            position,
            decision.settings,
            index=None if decision.actual is None else len(decision.prefix),
            objective="tournament_net",
        )
        if decision != expected:
            raise ValueError("The original-ten decision differs from the target recording.")
        terms = context.applicable_terms(position)
        available = evidence_time(field.available_at)
        if (
            not supported_match(target)
            or terms.platform != "euroskat"
            or terms.scoring_rule != TOURNAMENT_RULE
            or field.series_count != 1
        ):
            raise _Stopped("unavailable", "unsupported_target_rules")
        if cutoff is None or available is None or available > cutoff:
            raise _Stopped("unavailable", "field_not_available_at_cutoff")
        prefix, places, points, gaps = prepare_target(
            target, context, position, None, work.prepare_unit
        )
        if gaps:
            raise _Stopped("unavailable", ",".join(gaps))
        selected = prefix.prepared.selected_participant_id
        binding = context.binding(version.source)
        if binding.player(decision.actor) != selected:
            raise ValueError("The payee must be the acting participant.")
        current = next((t for t in field.tables if t.places == places), None)
        if current is None:
            raise _Stopped("unavailable", "current_table_places_missing")
        _validate_rosters(field, current, selected)
        modeled = tuple(
            sorted(
                t.table_id for t in field.tables if (position if t == current else t.through) < 36
            )
        )
        population = prepare_population(target, self.donors, work_hook=work.prepare_unit)
        if modeled and not population.donors:
            raise _Stopped("unavailable", "eligible_donor_population_empty")
        n = decision.settings.requested_worlds
        if n * len(decision.actions) * sum(len(p.members or ()) for p in field.pools) > 500_000:
            raise _Stopped("unavailable", "field_scenario_work_limit")
        draws = tuple(
            _sample_tables(
                field,
                current,
                points,
                position,
                modeled,
                population.donors,
                decision.settings,
                work,
            )
        )
        identity = rollout_source_fingerprint(
            "skatmind.auction_money_v1",
            {
                "prefix": prefix.fingerprint,
                "decision": asdict(decision),
                "policy": POLICY,
                "field": asdict(field),
                "donors": [asdict(d.evidence) for d in population.donors],
                "tables": modeled,
                "draws": [ids for _, ids, _ in draws],
            },
        )
        model = TournamentModel(
            prefix_id=prefix.fingerprint,
            model_revision=POLICY,
            scenario_set_id=identity,
            fee_rule=STANDARD_RULE,
            payout_source=field.payout_source,
            pools=tuple(p.schedule for p in field.pools),
            worlds=tuple((f"deal-{i + 1}", Fraction(1, n)) for i in range(n)),
        )
        return AuctionMoney(prefix, model, field, places, binding, draws)


@dataclass(frozen=True, slots=True)
class AuctionMoney:
    prefix: object
    model: TournamentModel
    field: TournamentFieldSheet
    places: tuple
    binding: object
    draws: tuple

    def values(self, batches, work):
        candidates = []
        for action in batches[0]:
            worlds = []
            for batch, (wid, _), (scores, _, suffix) in zip(
                batches, self.model.worlds, self.draws, strict=True
            ):
                work.prepare_unit()
                outcome = batch[action]
                player = self.binding.player(outcome.declarer_id) if outcome.declarer_id else None
                game = ListGame(player, outcome.settlement_score)
                leaf = _joint_leaf(
                    wid,
                    scores,
                    self.places,
                    game,
                    suffix,
                    self.field,
                    self.prefix.prepared.selected_participant_id,
                )
                worlds.append(WorldOutcome(wid, game, (leaf,)))
            candidates.append(Candidate(action, self.model, tuple(worlds)))
        comparison = evaluate_auction_money(
            self.prefix, self.model, tuple(candidates), work_hook=work.check
        )
        if not comparison.ranking:
            gaps = sorted(
                {
                    gap
                    for c in comparison.candidates
                    for row in c.outcomes
                    for gap in row.unavailable
                }
            )
            raise _Stopped("unavailable", ",".join(gaps))
        # #330 yields EUR cents; the shared frontend monetary unit is EUR.
        return {c.name: c.expected.net_cents / 100 for c in comparison.candidates}
