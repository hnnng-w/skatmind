"""Resolve the reviewed member, including earlier games of an advanced round."""

from dataclasses import dataclass

from skatmind.accounting_state import CentRoundV1
from skatmind.accounting_store import load_accounting, watch_cent_source
from skatmind.event_context_sources import recording_version_v1
from skatmind.mode_accounting import accounting_identity
from skatmind.recorded_cent import RecordedCentContext

from .cent_continuity import entries_for, unique_entry, validate_binding
from .whole_match_progress import file_identity


def _financial_context(row, source):
    binding = row.context.binding(source)
    if binding is None:
        return None
    players = binding.players
    index = next(i for i, player in enumerate(players)
                 if player.source_player_id == binding.source_selected_player_id)
    rotated = players[index:] + players[:index]
    terms = row.context.applicable_terms(binding.game_position)
    return RecordedCentContext(
        round_id=row.identity, game_position=binding.game_position, session_id=source.product_id,
        binding_fingerprint=accounting_identity("binding", binding.to_dict()),
        session_players=tuple(p.source_player_id for p in rotated),
        participants=tuple(p.event_player_id for p in rotated),
        tariff=terms.financial.cent_tariff, platform=terms.platform, accounting_rule=row.rule)


@dataclass(frozen=True, slots=True)
class RecordedCentAuthority:
    context: RecordedCentContext
    revision: int
    source: object

    def require_current(self, active):
        current = recorded_cent_authority(active, since=self.revision, expected=self.context)
        if current is None or current.context != self.context:
            raise ValueError("The reviewed game's Cent binding changed.")


def recorded_cent_authority(active, *, since=None, expected=None):
    home = active.category_root.parent
    source = recording_version_v1(active.document).source
    epoch = watch_cent_source(home, source.product_id)
    with epoch.lock:
        journal = load_accounting(home)
        owner = journal.for_source(source)
        if not isinstance(owner, CentRoundV1):
            return None
        if (unique_entry(entries_for(active.category_root), source).path != active.path
                or file_identity(active.path) != active.saved_file_identity):
            raise ValueError("The bound recording changed.")
        validate_binding(owner, active.document, active.path)
        context = _financial_context(owner, source)
        if active.state.local_player_id != context.session_players[0]:
            raise ValueError("The selected participant differs from the recorded perspective.")
        if since is not None and (owner.revision < since or any(
                _financial_context(row, source) != expected for row in journal.rounds
                if row.identity == owner.identity and row.revision >= since)):
            raise ValueError("The reviewed game's financial facts changed during analysis.")
        return RecordedCentAuthority(context, owner.revision, epoch)
