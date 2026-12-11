"""Financial facts acquired from the accounting owner when preparing a card review."""

from dataclasses import dataclass

from .automatic_learning_codec import Record, digest, unique
from .event_context_contracts import CENT_TARIFFS, bounded_text
from .live_cent import LiveCentTerms
from .mode_accounting import CENT_ACCOUNTING_RULE, CENT_PAIRWISE_RULE

CENT_OBJECTIVE = "personal_cent_return"
CENT_POLICY = "frozen_checkpoint_with_review_time_cent_terms"


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordedCentContext(Record):
    round_id: str
    game_position: int
    session_id: str
    binding_fingerprint: str
    # Both tuples start with the selected player, followed by left and right.
    session_players: tuple[str, ...]
    participants: tuple[str, ...]
    tariff: str
    platform: str | None
    accounting_rule: str
    version: int = 1

    def __post_init__(self):
        self.validate()
        digest(self.binding_fingerprint)
        for value in (self.round_id, self.session_id, *self.session_players, *self.participants):
            bounded_text(value)
        for players in (self.session_players, self.participants):
            unique(players)
            if len(players) != 3:
                raise ValueError("A Cent review requires three bound participants.")
        if (not 1 <= self.game_position <= 3 or self.tariff not in CENT_TARIFFS
                or self.platform not in (None, "euroskat", "in_person", "unknown")
                or self.accounting_rule not in (CENT_ACCOUNTING_RULE, CENT_PAIRWISE_RULE)
                or self.accounting_rule == CENT_ACCOUNTING_RULE
                and self.platform not in (None, "euroskat")):
            raise ValueError("Unsupported recorded Cent terms.")

    @property
    def terms(self):
        return LiveCentTerms(self.participants, self.tariff,
            self.platform == "euroskat" and self.accounting_rule == CENT_ACCOUNTING_RULE)
