"""Game-specific Learning eligibility on top of strict original execution admission."""

from contextlib import nullcontext
from dataclasses import dataclass, field
from hashlib import sha256

from skatmind.accounting_store import (
    AccountingJournalV1,
    read_accounting_bytes,
    resume_accounting,
    watch_cent_source,
)
from skatmind.automatic_learning_codec import fingerprint
from skatmind.errors import SkatMindError
from skatmind.event_context_sources import recording_version_v1
from skatmind.recorded_cent import RecordedCentContext

from .cent_continuity import _read, _receipt_path, validate_binding
from .session_recorded_cent import _financial_context


def _receipt(root, source):
    try:
        endpoints = _read(_receipt_path(root, source))
        return None if endpoints is None else tuple(endpoints)
    except (ValueError, OSError):
        return ()  # Invalid is distinct from a legacy member without a receipt.


def _journal(root):
    try:
        raw = read_accounting_bytes(root)
        return raw, None if raw is None else sha256(raw).digest()
    except (OSError, ValueError):
        return None, b""  # Unreadable; never grant a positive or unbound lookup.


def _resolve(raw, sources):
    """Keep only the watched heads and their verified history for this operation."""
    try:
        journal = resume_accounting(raw) if raw is not None else AccountingJournalV1()
    except (ValueError, TypeError, KeyError, RecursionError, SkatMindError):
        return None
    owners = {binding.source: row for row in journal.round_heads
              for binding in row.context.bindings if binding.source in sources}
    rounds = {row.identity for row in owners.values()}
    history = {(row.identity, row.revision): row for row in journal.rounds
               if row.identity in rounds}
    # Bind even a replaced historical row behind an apparently identical head.
    proof = fingerprint("learning_cent_history_v1",
                        [history[key].to_dict() for key in sorted(history)])
    return owners, history, proof


@dataclass(frozen=True, slots=True)
class CentInventory:
    # Strong references keep the existing weak, per-Session epochs alive.
    watches: tuple = ()
    history: str | None = None
    # The whole-file hash is only a fast path. It is not a view identity.
    journal_digest: bytes | None = field(default=None, compare=False)
    monetary_ids: frozenset[str] = frozenset()
    stale_ids: frozenset[str] = frozenset()

    @property
    def unchanged(self):
        with self.publication():
            return all(epoch.generation == generation for _, epoch, generation, _ in self.watches)

    def publication(self):
        """Order final authorization and manifest CAS with journal replacement."""
        if not self.watches:
            return nullcontext()
        # All watches belong to one managed home. The final CAS guard re-enters
        # this lock through current(); it must never wait for the general home lock.
        return self.watches[0][1].owner.accounting_publication

    def current(self, root, *, exact_bytes=False):
        if not self.watches:
            return True
        if any(epoch.generation != generation or _receipt(root, source) != receipt
               for source, epoch, generation, receipt in self.watches):
            return False
        raw, digest = _journal(root)
        if digest != self.journal_digest:
            if exact_bytes or digest == b"" or self.history is None:
                return False
            resolved = _resolve(raw, {watch[0] for watch in self.watches})
            if resolved is None or resolved[2] != self.history:
                return False
        return self.unchanged


def _compatible(decision, source, current, history):
    # Archive admission already reconstructed the complete decision (including
    # the observed action and cutoff) from this exact Session and saved binding.
    # Resolve the original stamps before comparing game facts across revisions.
    identity, revision, context, position = decision.terms_identity
    row = history.get((identity, revision))
    if row is None or row.context.fingerprint != context or current.game_position != position:
        return False
    original = _financial_context(row, source)
    return original == current and decision.cent == original.terms


def capture_cent_inventory(home, sessions, admitted):
    """Classify once per admitted execution; validate physical continuity once per source."""
    current = {record.source_version.identity: source.document
               for _, record, source in sessions.sources}
    monetary, pending = {}, {}
    for identity, retained in admitted.items():
        entry = retained.entry
        if entry.envelope.kind == "session_rollout":
            request = retained.execution.request.to_dict()["document"]
            derivation = request["whole_game_rollout_derivation"]
            if "cent_context" not in derivation:
                continue
            monetary[identity] = RecordedCentContext.from_dict(derivation["cent_context"])
        elif entry.envelope.kind not in ("session_auction", "session_pickup"):
            continue
        if entry.source_version_id in current:
            pending.setdefault(entry.source_version_id, []).append(retained)
    if not pending:
        return CentInventory(monetary_ids=frozenset(monetary))

    category = home.category("sessions").path
    paths = {fingerprint("session_candidate_locator_v1", name): category / name
             for name, _, _ in sessions.physical[1]}
    selected = {row.source_version_id: paths[row.candidate_id] for row in sessions.rows
                if row.status == "selected"}
    sources = {key: recording_version_v1(current[key]).source for key in sorted(pending)}
    watches = []
    for source in sources.values():
        epoch = watch_cent_source(home.root, source.product_id)
        watches.append((source, epoch, epoch.generation, _receipt(home.root, source)))
    raw, digest = _journal(home.root)
    resolved = _resolve(raw, set(sources.values())) if digest != b"" else None
    owners, history, proof = resolved or ({}, {}, None)
    stale = set()
    for key, values in pending.items():
        source, document = sources[key], current[key]
        owner = owners.get(source)
        context = None
        if owner is not None:
            try:
                validate_binding(owner, document, selected[key])
                context = _financial_context(owner, source)
                # Legacy platform-less terms cannot establish the actual fee basis.
                if (context.session_players[0] != document.state.local_player_id
                        or context.platform is None):
                    context = None
            except (ValueError, OSError, SkatMindError):
                pass
        for value in values:
            identity = value.entry.identity
            if identity in monetary:
                eligible = monetary[identity] == context
            else:
                decision = value.comparison.decision
                if decision.terms_identity is None:
                    eligible = resolved is not None and owner is None
                else:
                    eligible = context is not None and _compatible(
                        decision, source, context, history)
            if not eligible:
                stale.add(identity)
    return CentInventory(tuple(watches), proof, digest, frozenset(monetary), frozenset(stale))
