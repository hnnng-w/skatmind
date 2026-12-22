"""Private automatic archive transactions with explicit no-execution admission.

Cooperating owners share reservations and pins. A nonblocking local OS lease
serializes other processes during mutations and while candidates/readers live.
Filesystem checks remain optimistic against writers bypassing this service.
"""

from __future__ import annotations

import os
import threading
import uuid
import weakref
from collections import Counter
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import automatic_learning_io as io
from .automatic_learning_codec import _fingerprint_canonical, digest, fingerprint, integer
from .automatic_learning_compatibility import (
    UnsupportedMatchEvidence,
    authorize_evidence,
    decode_original,
    decode_report,
    evidence_manifest,
    require_writer,
)
from .automatic_learning_contracts import (
    AUTOMATIC_LEARNING_MAX_EVIDENCE_PER_CLASS,
    AUTOMATIC_LEARNING_MAX_OBJECT_BYTES,
    AUTOMATIC_LEARNING_MAX_TOTAL_BYTES,
    EVIDENCE_CLASSES,
    OBJECT_AREAS,
    REPORT_KINDS,
    SOURCE_KINDS,
    ManifestV1,
    ObjectEntryV1,
    ObjectRefV1,
)
from .automatic_learning_objects import (
    StoredObjectV1,
    manifest_bytes,
    resume_manifest,
    validate_generation,
)


class StoreConflictError(ValueError):
    """A process-local owner/candidate/preview is stale; callers may explicitly retry."""


class StoreBusyError(StoreConflictError):
    """Another cooperating local process owns staged work or an in-flight reader."""


class StoreLimitError(ValueError):
    """Publication cannot fit; no eviction or truncation is performed."""


class StoreManifestError(ValueError):
    """Top-level authority could not be read/validated; never reset it as empty."""


class UnsupportedEvidenceError(ValueError):
    """Storage integrity is not semantic evidence admission."""


@dataclass(frozen=True, slots=True, kw_only=True)
class StoreLimitsV1:
    object_bytes: int = AUTOMATIC_LEARNING_MAX_OBJECT_BYTES
    total_bytes: int = AUTOMATIC_LEARNING_MAX_TOTAL_BYTES
    evidence_per_class: int = AUTOMATIC_LEARNING_MAX_EVIDENCE_PER_CLASS

    def __post_init__(self):
        for actual, maximum in (
            (self.object_bytes, AUTOMATIC_LEARNING_MAX_OBJECT_BYTES),
            (self.total_bytes, AUTOMATIC_LEARNING_MAX_TOTAL_BYTES),
            (self.evidence_per_class, AUTOMATIC_LEARNING_MAX_EVIDENCE_PER_CLASS),
        ):
            integer(actual, 1)
            if actual > maximum:
                raise ValueError("Injected limits may only tighten production bounds.")


DEFAULT_LIMITS = StoreLimitsV1()

# One optional S4 delivery receipt, never a general archive cache. Large archives
# retain the strict snapshot path; no entries are evicted/truncated for admission.
_DELIVERY_RECEIPT_MAX_OBJECTS = 64
_DELIVERY_RECEIPT_MAX_BYTES = 16 * 1024 * 1024


def _matches_object_bytes(ref: ObjectRefV1, raw: bytes) -> bool:
    return (len(raw) == ref.size_bytes and raw.endswith(b"\n")
            and _fingerprint_canonical("object_v1", raw[:-1]) == ref.fingerprint)


@dataclass(frozen=True, slots=True)
class WriteResultV1:
    status: str
    manifest_fingerprint: str


@dataclass(frozen=True, slots=True)
class ObjectStatusV1:
    reference: ObjectRefV1
    storage_status: str
    consumption_status: str


@dataclass(frozen=True, slots=True)
class ResumeV1:
    manifest: ManifestV1
    objects: tuple[ObjectStatusV1, ...]
    orphan_names: tuple[str, ...]
    temporary_names: tuple[str, ...]
    retained_bytes: int
    over_limit: bool
    available_evidence_ids: tuple[str, ...] = ()
    trusted_binding_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _DeliverySnapshotReceipt:
    owner: object
    limits: StoreLimitsV1
    resumed: ResumeV1
    objects: tuple[tuple[ObjectRefV1, bytes], ...]
    inventory_fingerprint: str
    admitted: tuple = field(default=(), repr=False, compare=False)


@dataclass(slots=True)
class SavedPageRead:
    """Local to one HTML response. Never keep the archive's typed values here."""

    receipt: _DeliverySnapshotReceipt | None = field(default=None, repr=False)

    def recheck(self, store):
        receipt, self.receipt = self.receipt, None
        if receipt is None:
            return store.snapshot()
        return store._snapshot_for_delivery(receipt)[0]


def _bounded_archive(manifest):
    return (len(manifest.objects) <= _DELIVERY_RECEIPT_MAX_OBJECTS
            and sum(entry.reference.size_bytes for entry in manifest.objects)
            <= _DELIVERY_RECEIPT_MAX_BYTES)


def _known_generation(ref):
    return ref.kind == "generation_descriptor" and ref.codec_version in (1, 2, 3, 4, 5, 6)


def _bounded_expansion(objects):
    from .automatic_learning_codec import decode_json

    expanded = 0
    try:
        for _ref, raw in objects:
            expanded += len(raw)
            payload = decode_json(raw).get("payload")
            if type(payload) is not dict:
                return False
            for value in payload.values():
                if type(value) is dict and value.get("encoding") == "zlib-json-v1":
                    size = value.get("size")
                    if type(size) is not int or size < 0:
                        return False
                    expanded += size
        return expanded <= 128 * 1024 * 1024
    except (ValueError, KeyError, TypeError):
        return False


@dataclass(frozen=True, slots=True)
class CandidateV1:
    owner: object
    token: object
    references: tuple[ObjectRefV1, ...]
    dependencies: tuple[ObjectRefV1, ...]
    expected_manifest: str | None = None
    writer: str | None = None
    proposed_manifest: str | None = None


@dataclass(frozen=True, slots=True)
class CleanupPreviewV1:
    owner: object
    expected_manifest: str
    epoch: int
    inventory_fingerprint: str
    manifest: ManifestV1
    files: tuple[tuple[str, tuple[int, ...]], ...]
    removed_evidence_ids: tuple[str, ...]


@dataclass
class _Coordinator:
    lock: object = field(default_factory=threading.RLock)
    candidates: dict = field(default_factory=dict)
    pins: Counter = field(default_factory=Counter)
    epoch: int = 0
    lease: object = None
    depth: int = 0

    def release_if_idle(self):
        if self.lease is not None and self.depth == 0 and not self.candidates and not self.pins:
            lease, self.lease = self.lease, None
            io.release_local_lease(lease)

    def __del__(self):
        # A dropped service owner must not leave its OS lease held indefinitely.
        if self.lease is not None:
            self.lease.close()


_COORDINATORS = weakref.WeakValueDictionary()
_COORDINATOR_LOCK = threading.Lock()


def _coordinator(root):
    key = io.checked_root(root)
    with _COORDINATOR_LOCK:
        value = _COORDINATORS.get(key)
        if value is None:
            value = _Coordinator()
            _COORDINATORS[key] = value
        return value


def resolve_automatic_learning_root_v1(managed_home: Path) -> Path:
    """Pure private locator. Never prepares the home, discovers items or creates files."""
    if not isinstance(managed_home, Path):
        raise ValueError("Expected an explicit managed-home Path.")
    return managed_home / "automatic-learning"


class AutomaticLearningStoreV1:
    """Fresh process-local owner over one strictly resumed explicit private root."""

    def __init__(self, root: Path, *, limits: StoreLimitsV1 = DEFAULT_LIMITS,
                 _seed_delivery_receipt: bool = False):
        if not isinstance(root, Path) or type(limits) is not StoreLimitsV1:
            raise ValueError("Expected an explicit Path and exact store limits.")
        self.root = root.absolute()
        self.limits = limits
        self.owner = object()
        self._coordinator = _coordinator(self.root)
        self._directories = {
            path: io.directory_identity(path)
            for path in (self.root, *(self.root / area for area in OBJECT_AREAS))
        }
        self._coordination_stamp = io.stamp(io.checked_path(self.root / ".coordination.lock"))
        self._startup_delivery_receipt = None
        if _seed_delivery_receipt:
            # This performs the mandatory strict admission once, byte-bracketed for
            # this new owner. Ordinary construction retains its original snapshot path.
            _resumed, self._startup_delivery_receipt = self._snapshot_for_delivery()
        else:
            self.snapshot()  # A failed resume never creates, repairs or rewrites anything.

    def _take_startup_delivery_receipt(self):
        """One-shot handoff; the receiver must still run fresh delivery validation."""
        with self._coordinator.lock:
            receipt, self._startup_delivery_receipt = self._startup_delivery_receipt, None
            return receipt

    def _check_root(self):
        io.checked_root(self.root)
        if any(io.directory_identity(path) != identity
               for path, identity in self._directories.items()):
            raise StoreConflictError("Automatic Learning owned directories changed.")
        if io.stamp(io.checked_path(self.root / ".coordination.lock")) != self._coordination_stamp:
            raise StoreConflictError("Automatic Learning coordination file changed.")

    @contextmanager
    def _guard(self):
        with self._coordinator.lock:
            self._check_root()
            if self._coordinator.lease is None:
                try:
                    self._coordinator.lease = io.acquire_local_lease(self.root)
                except OSError as error:
                    raise StoreBusyError(
                        "Automatic Learning is busy in another process."
                    ) from error
            self._coordinator.depth += 1
            try:
                yield
            finally:
                self._coordinator.depth -= 1
                self._coordinator.release_if_idle()

    def _manifest(self):
        self._check_root()
        try:
            return resume_manifest(io.read_bounded(
                self.root / "manifest.json", AUTOMATIC_LEARNING_MAX_OBJECT_BYTES,
            ))
        except (OSError, ValueError) as error:
            # Keep existing private diagnostics; browser classification uses this type only.
            raise StoreManifestError(str(error)) from error

    def _read(self, ref, *, wire=None):
        self._check_root()
        raw = io.read_bounded(io.object_path(self.root, ref), self.limits.object_bytes)
        obj, actual = StoredObjectV1._from_bytes_and_reference(raw)
        if actual != ref:
            raise ValueError("Object identity, contract or size does not match its reference.")
        if wire is not None:
            wire.append((ref, raw))
        return obj

    def read_object(self, reference: ObjectRefV1) -> StoredObjectV1:
        """Storage-only access, including orphans. Does not admit an executed Report."""
        with self._coordinator.lock:
            return self._read(reference)

    def read_evidence(self, evidence_id: str):
        """Admit only an indexed exact original dependency closure through typed codecs."""
        digest(evidence_id)
        with self._coordinator.lock:
            return self._read_evidence_many(self._manifest(), (evidence_id,))[0]

    def read_evidence_many(self, evidence_ids: tuple[str, ...], *, expected_manifest: str):
        """Read ordered operation-local values with one complete strict admission.

        No receipt/cache is retained or issued, including above delivery-receipt
        limits. Callers keep their reader pins and publication/final-delivery checks;
        returned typed values are data, never authority for a later operation.
        """
        digest(expected_manifest)
        if type(evidence_ids) is not tuple:
            raise ValueError("Expected an immutable tuple of evidence identities.")
        for evidence_id in evidence_ids:
            digest(evidence_id)
        with self._coordinator.lock:
            manifest = self._manifest()
            if manifest.fingerprint != expected_manifest:
                raise StoreConflictError("Evidence manifest changed before bulk validation.")
            return self._read_evidence_many(manifest, evidence_ids)

    def _read_evidence_many(self, manifest, evidence_ids):
        if not set(evidence_ids).issubset(entry.identity for entry in manifest.evidence):
            raise ValueError("Evidence is not indexed.")
        if not evidence_ids:
            return ()
        objects, storage = self._object_states(manifest)
        _statuses, admitted = self._admission(manifest, objects, storage)
        if self._manifest().fingerprint != manifest.fingerprint:
            raise StoreConflictError("Evidence manifest changed during validation.")
        if any(evidence_id not in admitted for evidence_id in evidence_ids):
            raise UnsupportedEvidenceError("Indexed evidence is unavailable or unsupported.")
        return tuple(admitted[evidence_id] for evidence_id in evidence_ids)

    def _admission(self, manifest, objects, storage):
        from .errors import SkatMindError

        entries = {entry.reference: entry for entry in manifest.objects}
        sources = {entry.object_ref: entry for entry in manifest.sources}
        evidence = {entry.envelope: entry for entry in manifest.evidence}
        source_by_version = {entry.source_version.identity: entry for entry in manifest.sources}
        consumption, decoded, admitted = {}, {}, {}

        def classify(ref):
            if ref in consumption:
                return consumption[ref]
            dependencies = [classify(dep) for dep in entries[ref].dependencies]
            if storage[ref] != "valid":
                status = storage[ref]
            elif any(value in ("missing", "corrupt", "dependency_unavailable")
                     for value in dependencies):
                status = "dependency_unavailable"
            else:
                status = "unsupported"
                try:
                    if ref in sources:
                        decoded[ref] = decode_original(objects[ref], sources[ref])
                        status = "available"
                    elif ref in evidence:
                        entry = evidence[ref]
                        source_ref = source_by_version[entry.source_version_id].object_ref
                        if source_ref in decoded:
                            admitted[entry.identity] = decode_report(
                                objects[ref], entry, decoded[source_ref], objects[source_ref])
                            status = "available"
                except UnsupportedMatchEvidence:
                    pass
                except (ValueError, TypeError, KeyError, AttributeError,
                        RecursionError, SkatMindError):
                    status = "corrupt"
            consumption[ref] = status
            return status

        for ref in entries:
            classify(ref)
        return consumption, admitted

    def _object_states(self, manifest, *, required=None, wire=None):
        objects, status = {}, {}
        for entry in manifest.objects:
            ref = entry.reference
            if required is not None and ref not in required:
                continue
            try:
                obj = self._read(ref) if wire is None else self._read(ref, wire=wire)
                # _read already verified the full reference against this physical read.
                if ObjectEntryV1(reference=ref, dependencies=obj.dependencies) != entry:
                    raise ValueError("Object dependencies disagree with the manifest.")
                objects[ref] = obj
                status[ref] = "valid"
            except FileNotFoundError:
                status[ref] = "missing"
            except (OSError, ValueError, RecursionError):
                status[ref] = "corrupt"
        for ref in manifest.generations:
            if status.get(ref) == "valid" and (required is not None or _known_generation(ref)):
                try:
                    validate_generation(objects[ref], manifest)
                except (ValueError, KeyError, TypeError, RecursionError):
                    status[ref] = "corrupt"
        return objects, status

    def snapshot(self, *, _admitted=None, _page: SavedPageRead | None = None,
                 _sources=None) -> ResumeV1:
        with self._coordinator.lock:
            manifest = self._manifest()
            if _page is not None:
                _page.receipt = None
            wire = [] if _page is not None and _bounded_archive(manifest) else None
            objects, storage = (self._object_states(manifest) if wire is None else
                                self._object_states(manifest, wire=wire))
            entries = {entry.reference: entry for entry in manifest.objects}
            consumption, admitted = self._admission(manifest, objects, storage)
            if _admitted is not None:
                _admitted.update(admitted)
            states = tuple(ObjectStatusV1(ref, storage[ref], consumption[ref]) for ref in entries)
            files = io.scan_files(self.root)
            indexed = {io.object_path(self.root, ref) for ref in entries}
            orphan_names, temporary_names = [], []
            for path, (_stamp, owned) in files.items():
                if not owned:
                    continue
                name = path.relative_to(self.root).as_posix()
                if path.suffix == ".tmp":
                    temporary_names.append(name)
                elif path not in indexed:
                    orphan_names.append(name)
            retained = io.total_bytes(self.root, files)
            if self._manifest().fingerprint != manifest.fingerprint:
                raise StoreConflictError("Automatic Learning manifest changed during resume.")
            if _sources is not None:
                # Operation-local only: use the exact objects from this strict pass.
                _sources.update((ref, objects[ref]) for ref in entries
                                if ref.area == "sources" and consumption[ref] == "available")
            resumed = ResumeV1(
                manifest, states, tuple(sorted(orphan_names)), tuple(sorted(temporary_names)),
                retained, retained > self.limits.total_bytes,
                tuple(entry.identity for entry in manifest.evidence if entry.identity in admitted),
            )
            # Capture only the bytes actually decoded by this strict admission.
            # A separate read around admission cannot establish that binding.
            if (wire is not None and not resumed.over_limit
                    and all(row.storage_status == "valid" and (
                        row.consumption_status == "available" or
                        row.reference in manifest.generations and _known_generation(row.reference))
                        for row in states)
                    and _bounded_expansion(wire)):
                _page.receipt = _DeliverySnapshotReceipt(
                    self.owner, self.limits, resumed, tuple(wire),
                    self._inventory_fingerprint(files))
            return resumed

    def _snapshot_for_delivery(self, receipt=None, admitted=None, sources=None):
        """Reuse one admitted snapshot only after fresh exact-byte/closure checks.

        Caller retains at most one receipt. It is process/store-owner scoped and
        bounded by both object count and bytes. Every invocation still checks owned
        roots, the complete manifest, all indexed object bytes and the full storage
        inventory. Restart or changed inputs re-enter strict snapshot admission;
        unreadable/storage-invalid objects are not retained in a receipt. There is
        no TTL, metadata-only hit or persisted cache. Existing snapshot,
        read_evidence and publication paths remain strict. A caller may collect
        this operation's admitted values even when no receipt can be retained.
        On a receipt hit the original bytes are already in the checked receipt.
        """
        with self._coordinator.lock:
            manifest = self._manifest()
            if not _bounded_archive(manifest):
                return self.snapshot(_admitted=admitted, _sources=sources), None

            def read_objects():
                self._check_root()
                return tuple((entry.reference, io.read_bounded(
                    io.object_path(self.root, entry.reference),
                    min(entry.reference.size_bytes, self.limits.object_bytes)))
                    for entry in manifest.objects)

            try:
                objects = read_objects()
            except (OSError, ValueError):
                return self.snapshot(_admitted=admitted, _sources=sources), None
            inventory = self._inventory_fingerprint(io.scan_files(self.root))
            if (type(receipt) is _DeliverySnapshotReceipt and receipt.owner is self.owner
                    and receipt.limits == self.limits and receipt.resumed.manifest == manifest
                    and receipt.objects == objects and receipt.inventory_fingerprint == inventory):
                # The expansion bound was checked on these exact immutable bytes.
                if self._manifest() != manifest:
                    raise StoreConflictError("Archive authority changed during delivery checks.")
                if admitted is not None:
                    admitted.update(receipt.admitted)
                return receipt.resumed, receipt

            # Historical tuples compress repetitive provenance. Bound retained typed
            # delivery values independently of the unchanged 16-MiB stored-byte cap.
            if not _bounded_expansion(objects):
                return self.snapshot(_admitted=admitted, _sources=sources), None
            # Both outer reads could see the same substitution around strict admission.
            # Bind every retained byte string to the reference verified inside snapshot.
            values = {}
            resumed = self.snapshot(_admitted=values, _sources=sources)
            if admitted is not None:
                admitted.update(values)
            if any(row.storage_status != "valid" for row in resumed.objects):
                return resumed, None
            if (resumed.manifest != manifest or read_objects() != objects
                    or any(not _matches_object_bytes(ref, raw) for ref, raw in objects)
                    or self._inventory_fingerprint(io.scan_files(self.root)) != inventory
                    or self._manifest() != manifest):
                raise StoreConflictError("Archive changed while capturing delivery admission.")
            return resumed, _DeliverySnapshotReceipt(self.owner, self.limits, resumed,
                                                      objects, inventory, tuple(values.items()))

    def read_delivery_evidence(self, evidence_id, receipt):
        """Reuse a typed value only after the original bounded receipt passes fresh byte checks."""
        return self.read_delivery_evidence_many((evidence_id,), receipt)[0]

    def read_delivery_evidence_many(self, evidence_ids, receipt, *, expected_manifest=None):
        """Project one operation's values after freshly validating its original receipt."""
        if type(evidence_ids) is not tuple:
            raise ValueError("Expected an immutable tuple of evidence identities.")
        _resumed, current = self._snapshot_for_delivery(receipt)
        if receipt is None or current is not receipt:
            raise StoreConflictError("Original evidence delivery receipt changed.")
        if expected_manifest is not None and _resumed.manifest.fingerprint != expected_manifest:
            raise StoreConflictError("Evidence delivery manifest changed.")
        admitted = dict(receipt.admitted)
        if any(evidence_id not in admitted for evidence_id in evidence_ids):
            raise UnsupportedEvidenceError("Evidence is unavailable in this exact delivery.")
        return tuple(admitted[evidence_id] for evidence_id in evidence_ids)

    def _quota(self, *, extra: tuple[ObjectRefV1, ...] = (), candidates=None):
        files = io.scan_files(self.root)
        active = self._coordinator.candidates if candidates is None else candidates
        refs = {}
        for ref in (*extra, *(ref for value in active.values() for ref in value.references)):
            if ref.size_bytes > self.limits.object_bytes:
                raise StoreLimitError("Automatic Learning object byte limit exceeded.")
            prior = refs.get(ref.identity)
            if prior is not None and prior != ref:
                raise ValueError("Conflicting pending object references.")
            refs[ref.identity] = ref
        pending = sum(ref.size_bytes for ref in refs.values()
                      if io.object_path(self.root, ref) not in files)
        if io.total_bytes(self.root, files) + pending > self.limits.total_bytes:
            raise StoreLimitError("Automatic Learning retained and pending byte limit exceeded.")

    def begin_evidence(self, value, before):
        authorize_evidence(value, before)
        requested = evidence_manifest(value, before)
        reservation = self.begin_candidate(value.objects, expected_manifest=before.fingerprint,
                                           proposed_manifest=requested.fingerprint)
        return requested, reservation

    def begin_candidate(self, objects: tuple[StoredObjectV1, ...], *,
                        expected_manifest=None, proposed_manifest=None) -> CandidateV1:
        """Reserves staged bytes, superseding this owner's sole prior candidate."""
        writer = require_writer()
        if type(objects) is not tuple or any(type(obj) is not StoredObjectV1 for obj in objects):
            raise ValueError("Expected an immutable tuple of storage objects.")
        refs = tuple(obj.reference for obj in objects)
        if len({ref.identity for ref in refs}) != len(refs):
            raise ValueError("Duplicate candidate objects.")
        with self._guard():
            if self._manifest().fingerprint != expected_manifest and expected_manifest is not None:
                raise StoreConflictError("Archive changed before reservation.")
            # Capture existing dependency closure even before a planned envelope is written.
            dependencies = set()

            def visit(ref):
                if ref not in refs and ref not in dependencies:
                    obj = self._read(ref)
                    dependencies.add(ref)
                    for dependency in obj.dependencies:
                        visit(dependency)

            for obj in objects:
                for dependency in obj.dependencies:
                    visit(dependency)
            candidate = CandidateV1(self.owner, object(), refs, tuple(sorted(
                dependencies, key=lambda ref: ref.identity,
            )), expected_manifest, writer, proposed_manifest)
            candidates = dict(self._coordinator.candidates)
            candidates[self.owner] = candidate
            self._quota(candidates=candidates)
            self._coordinator.candidates = candidates
            self._coordinator.epoch += 1
            return candidate

    def _candidate(self, candidate):
        if (type(candidate) is not CandidateV1 or candidate.owner is not self.owner
                or self._coordinator.candidates.get(self.owner) is not candidate):
            raise StoreConflictError("Automatic Learning candidate was superseded or released.")

    def release_candidate(self, candidate: CandidateV1):
        with self._guard():
            self._candidate(candidate)
            del self._coordinator.candidates[self.owner]
            self._coordinator.epoch += 1

    def publish_object(self, obj: StoredObjectV1, *, candidate: CandidateV1 | None = None) -> str:
        """Complete immutable no-clobber publication; leaves a storage-only orphan."""
        try:
            return self._publish_object(obj, candidate=candidate)
        except StoreBusyError:
            return "conflict"

    def _publish_object(self, obj, *, candidate):
        writer = require_writer()
        if type(obj) is not StoredObjectV1:
            raise ValueError("Expected an exact storage object.")
        raw = obj.raw
        obj, ref = StoredObjectV1._from_bytes_and_reference(raw)
        with self._guard():
            before = self._manifest()
            if candidate is not None:
                self._candidate(candidate)
                if (candidate.writer != writer or candidate.expected_manifest is not None
                        and before.fingerprint != candidate.expected_manifest):
                    raise StoreConflictError("Archive changed before staging.")
                if ref not in candidate.references:
                    raise ValueError("Object was not reserved by this candidate.")
            for dependency in obj.dependencies:
                self._read(dependency)
            try:
                existing = self._read(ref)
            except FileNotFoundError:
                if obj.entry in before.objects:
                    raise StoreConflictError("An indexed original disappeared.") from None
            else:
                if existing != obj:
                    raise ValueError("Occupied immutable object differs.")
                return "unchanged"
            self._quota(extra=(ref,))
            self._coordinator.epoch += 1
            path = io.object_path(self.root, ref)
            temporary = io.write_temporary(path.parent, raw)
            try:
                self._check_root()
                if require_writer() != writer or self._manifest() != before:
                    raise StoreConflictError("Archive authority changed during staging.")
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    if self._read(ref) != obj:
                        raise ValueError("Immutable publication winner differs.") from None
                    return "unchanged"
                io.sync_directory(path.parent)
                return "saved"
            finally:
                # No authoritative object is removed, even if link/return fails.
                self._check_root()
                io.discard_temporary(self.root, temporary)

    def _validate_update(self, manifest, current):
        manifest = ManifestV1.from_dict(manifest.to_dict())
        for kind in EVIDENCE_CLASSES:
            if sum(entry.evidence_class == kind for entry in manifest.evidence) > (
                self.limits.evidence_per_class
            ):
                raise StoreLimitError("Automatic Learning evidence class limit exceeded.")
        old_entries = set(current.objects)
        entries = {entry.reference: entry for entry in manifest.objects}
        required = set()

        def visit(ref):
            if ref not in required:
                required.add(ref)
                for dep in entries[ref].dependencies:
                    visit(dep)

        for entry in manifest.objects:
            if entry not in old_entries:
                visit(entry.reference)
        for entry in manifest.evidence:
            if entry not in current.evidence:
                visit(entry.envelope)
        for entry in manifest.sources:
            if entry not in current.sources:
                visit(entry.object_ref)
        for entry in manifest.bindings:
            if entry not in current.bindings:
                visit(entry.proof)
        for ref in manifest.generations:
            if ref not in current.generations:
                visit(ref)
        # Only new bindings and their transitive dependencies must be intact.
        # Unchanged entries can already be quarantined. No consumption authority
        # is inferred here, including on an exclusion-only manifest change.
        if required:
            _, states = self._object_states(manifest, required=required)
            if any(states[ref] != "valid" for ref in required):
                raise ValueError("Manifest publication requires complete intact dependencies.")
        # Check structural bindings, not method-specific execution semantics.
        sources = {entry.source_version.identity: entry for entry in manifest.sources}
        for source in manifest.sources:
            expected_kind = SOURCE_KINDS[source.source_version.source.family]
            if (source not in current.sources
                    and source.object_ref.kind != expected_kind):
                raise ValueError("Source family and stored kind disagree.")
        for entry in manifest.evidence:
            family = sources[entry.source_version_id].source_version.source.family
            if (entry not in current.evidence
                    and entry.envelope.kind != REPORT_KINDS.get((family, entry.evidence_class))):
                raise ValueError("Evidence family and stored kind disagree.")
        return manifest

    def update_manifest(
        self, requested: ManifestV1, *, expected_manifest: str,
        candidate: CandidateV1 | None = None,
        commit_guard=None, publication_context=nullcontext,
    ) -> WriteResultV1:
        """Dependencies first, flushed same-directory CAS last; never rolls back a commit."""
        try:
            return self._update_manifest(
                requested, expected_manifest=expected_manifest, candidate=candidate,
                commit_guard=commit_guard, publication_context=publication_context,
            )
        except StoreBusyError:
            return WriteResultV1("conflict", self._manifest().fingerprint)

    def _update_manifest(self, requested, *, expected_manifest, candidate, commit_guard=None,
                         publication_context=nullcontext):
        writer = require_writer()
        digest(expected_manifest)
        if type(requested) is not ManifestV1:
            raise ValueError("Expected an exact manifest.")
        with self._guard():
            current = self._manifest()
            if commit_guard is not None and not commit_guard():
                return WriteResultV1("conflict", current.fingerprint)
            if current.fingerprint != expected_manifest:
                return WriteResultV1("conflict", current.fingerprint)
            if candidate is not None:
                try:
                    self._candidate(candidate)
                except StoreConflictError:
                    return WriteResultV1("conflict", current.fingerprint)
                if (candidate.writer != writer or candidate.expected_manifest is not None
                        and (candidate.expected_manifest != expected_manifest
                             or candidate.proposed_manifest != requested.fingerprint)):
                    return WriteResultV1("conflict", current.fingerprint)
            if requested.space_id != current.space_id:
                raise ValueError("The automatic space identity is immutable.")
            if not set(current.historical_retired).issubset(requested.historical_retired):
                raise ValueError("Deleted Review identities cannot be resurrected.")
            for old_values, new_values, key in (
                (current.sources, requested.sources, lambda entry: entry.source_version.identity),
                (current.evidence, requested.evidence, lambda entry: entry.identity),
            ):
                old = {key(entry): entry for entry in old_values}
                if any(key(entry) in old and old[key(entry)] != entry for entry in new_values):
                    raise ValueError("Retained exact source/execution bindings are immutable.")
            old_scopes = {entry.source_version.source: entry.scope for entry in current.sources}
            if any(entry.source_version.source in old_scopes
                   and old_scopes[entry.source_version.source] != entry.scope
                   for entry in requested.sources):
                raise ValueError("A correction cannot change its logical identity namespace.")
            requested = self._validate_update(requested, current)
            if replace(requested, revision=current.revision) == current:
                if candidate is not None:
                    self.release_candidate(candidate)
                return WriteResultV1("unchanged", current.fingerprint)
            if requested.revision != current.revision + 1:
                raise ValueError("A manifest change must increment revision exactly once.")
            raw = manifest_bytes(requested)
            if len(raw) > AUTOMATIC_LEARNING_MAX_OBJECT_BYTES:
                raise StoreLimitError("Automatic Learning manifest byte limit exceeded.")
            if not set(requested.objects).issubset(current.objects):
                self._quota()
            temporary = io.write_temporary(self.root, raw)
            self._coordinator.epoch += 1
            try:
                # Optional owner fencing is confined to this final CAS. Callers
                # entering Product locks here must not wait on another store client.
                with publication_context():
                    latest = self._manifest()  # Immediately before atomic replacement.
                    if (latest.fingerprint != expected_manifest
                            or commit_guard is not None and not commit_guard()):
                        return WriteResultV1("conflict", latest.fingerprint)
                    if require_writer() != writer:
                        raise StoreConflictError("Archive writer changed.")
                    os.replace(temporary, self.root / "manifest.json")
                # COMMIT BOUNDARY: no cleanup of manifest or rollback after this line.
                io.sync_directory(self.root)
                if candidate is not None:
                    self.release_candidate(candidate)
                return WriteResultV1("saved", requested.fingerprint)
            finally:
                self._check_root()
                io.discard_temporary(self.root, temporary)

    def _check_pinned_bytes(self, ref, expected):
        self._check_root()
        raw = io.read_bounded(io.object_path(self.root, ref),
                              min(ref.size_bytes, self.limits.object_bytes))
        if raw != expected or not _matches_object_bytes(ref, raw):
            raise ValueError("Reader dependency changed.")

    @contextmanager
    def pin_objects(self, references: tuple[ObjectRefV1, ...], *, expected_manifest: str,
                    _delivery_receipt: _DeliverySnapshotReceipt | None = None):
        """Pins immutable dependency closure until the caller finishes storage delivery."""
        digest(expected_manifest)
        with self._guard():
            manifest = self._manifest()
            if manifest.fingerprint != expected_manifest:
                raise StoreConflictError("Reader manifest changed.")
            entries = {entry.reference: entry for entry in manifest.objects}
            closure = set()
            # Only a generation reader can reuse the canonical envelope checks of
            # its bounded admission. Still read every dependency under this guard.
            verified = {}
            if (type(_delivery_receipt) is _DeliverySnapshotReceipt
                    and _delivery_receipt.owner is self.owner
                    and _delivery_receipt.limits == self.limits
                    and _delivery_receipt.resumed.manifest == manifest
                    and len(references) == 1 and references[0] in manifest.generations
                    and _delivery_receipt.inventory_fingerprint == self._inventory_fingerprint(
                        io.scan_files(self.root))):
                verified = dict(_delivery_receipt.objects)

            def visit(ref):
                if ref not in entries:
                    raise ValueError("Readers can pin only manifest-indexed dependencies.")
                if ref not in closure:
                    if ref in verified:
                        self._check_pinned_bytes(ref, verified[ref])
                    else:
                        self._read(ref)
                    closure.add(ref)
                    for dep in entries[ref].dependencies:
                        visit(dep)

            for ref in references:
                visit(ref)
            # Do not keep receipt bytes or typed values alive through network I/O.
            verified.clear()
            del _delivery_receipt
            self._check_root()
            self._coordinator.pins.update(closure)
            self._coordinator.epoch += 1
        try:
            yield
        finally:
            # Only unwind the original counters and already-held lease. Reopening
            # a replaced root here could leak pins or trigger a second response.
            with self._coordinator.lock:
                self._coordinator.pins.subtract(closure)
                self._coordinator.pins += Counter()
                self._coordinator.epoch += 1
                self._coordinator.release_if_idle()

    def _protected(self, manifest):
        refs = {entry.reference for entry in manifest.objects} | set(self._coordinator.pins)
        for candidate in self._coordinator.candidates.values():
            refs.update(candidate.references)
            refs.update(candidate.dependencies)
            # A staged object may depend on already published objects not in its reservation.
            pending = list(candidate.references)
            while pending:
                ref = pending.pop()
                try:
                    obj = self._read(ref)
                except FileNotFoundError:
                    continue
                except (OSError, ValueError):
                    # Unknown edges must not license deletion. Require release/recovery first.
                    raise StoreConflictError(
                        "Cannot clean up an invalid active candidate."
                    ) from None
                for dep in obj.dependencies:
                    if dep not in refs:
                        refs.add(dep)
                        pending.append(dep)
        return {io.object_path(self.root, ref) for ref in refs}

    def preview_cleanup(
        self, *, expected_manifest: str, remove_evidence_ids: tuple[str, ...] = (),
        release_source_version_ids: tuple[str, ...] = (),
    ) -> CleanupPreviewV1:
        """Exact explicit deletion preview; source release is separate from evidence removal."""
        digest(expected_manifest)
        with self._guard():
            current = self._manifest()
            if current.fingerprint != expected_manifest:
                raise StoreConflictError("Cleanup manifest changed.")
            for ids in (remove_evidence_ids, release_source_version_ids):
                if type(ids) is not tuple or len(set(ids)) != len(ids):
                    raise ValueError("Removal identities must be unique immutable tuples.")
                for value in ids:
                    digest(value)
            removed = set(remove_evidence_ids)
            released = set(release_source_version_ids)
            if (removed - {entry.identity for entry in current.evidence}
                    or released - {entry.source_version.identity for entry in current.sources}):
                raise ValueError("Removal identity is not retained.")
            removed_refs = {
                entry.envelope for entry in current.evidence if entry.identity in removed
            }
            removed_refs.update(entry.object_ref for entry in current.sources
                                if entry.source_version.identity in released)
            entries = {entry.reference: entry for entry in current.objects}

            def depends(ref):
                return ref in removed_refs or any(depends(dep) for dep in entries[ref].dependencies)

            generations = [ref if ref is not None and not depends(ref) else None
                           for ref in (current.current_generation, current.previous_generation)]
            from .automatic_match_continuity import basis_for_cleanup

            basis = current.match_basis
            if basis is None and tuple(generations) != (
                    current.current_generation, current.previous_generation):
                basis = basis_for_cleanup(self, current)
            if basis is not None and released.intersection(basis.recipe.source_version_ids):
                basis = None
            sources = tuple(entry for entry in current.sources
                            if entry.source_version.identity not in released)
            evidence = tuple(entry for entry in current.evidence if entry.identity not in removed)
            roots = [entry.object_ref for entry in sources] + [entry.envelope for entry in evidence]
            roots += [entry.proof for entry in current.bindings]
            roots += [ref for ref in generations if ref]
            reached = set()

            def visit(ref):
                if ref not in reached:
                    reached.add(ref)
                    for dep in entries[ref].dependencies:
                        visit(dep)

            for ref in roots:
                visit(ref)
            changed = bool(removed or released or basis != current.match_basis)
            requested = replace(
                current, revision=current.revision + int(changed),
                sources=sources, evidence=evidence,
                excluded_analysis_ids=tuple(identity for identity in current.excluded_analysis_ids
                                            if identity not in removed),
                objects=tuple(entry for entry in current.objects if entry.reference in reached),
                current_generation=generations[0], previous_generation=generations[1],
                match_basis=basis,
            )
            protected = self._protected(requested)
            inventory = io.scan_files(self.root)
            files = tuple(sorted(
                (path.relative_to(self.root).as_posix(), stamp)
                for path, (stamp, owned) in inventory.items()
                if owned and path not in protected
            ))
            return CleanupPreviewV1(
                self.owner, expected_manifest, self._coordinator.epoch,
                self._inventory_fingerprint(inventory), requested, files,
                remove_evidence_ids,
            )

    def _inventory_fingerprint(self, files):
        return fingerprint("cleanup_inventory_v1", sorted(
            [path.relative_to(self.root).as_posix(), list(stamp), owned]
            for path, (stamp, owned) in files.items()
        ))

    def commit_cleanup(self, preview: CleanupPreviewV1, *, commit_guard=None) -> WriteResultV1:
        """Remove references first. Interrupted physical deletion leaves harmless orphans."""
        try:
            return self._commit_cleanup(preview, commit_guard=commit_guard)
        except StoreBusyError:
            return WriteResultV1("conflict", self._manifest().fingerprint)

    def _commit_cleanup(self, preview, *, commit_guard=None):
        writer = require_writer()
        if type(preview) is not CleanupPreviewV1 or preview.owner is not self.owner:
            raise StoreConflictError("Cleanup preview belongs to a different owner.")
        with self._guard():
            current = self._manifest()
            if (current.fingerprint != preview.expected_manifest
                    or self._coordinator.epoch != preview.epoch
                    or commit_guard is not None and not commit_guard()):
                return WriteResultV1("conflict", current.fingerprint)
            protected = self._protected(preview.manifest)
            files = io.scan_files(self.root)
            if self._inventory_fingerprint(files) != preview.inventory_fingerprint:
                return WriteResultV1("conflict", current.fingerprint)
            for name, expected_stamp in preview.files:
                path = self.root / name
                if path in protected or files.get(path) != (expected_stamp, True):
                    return WriteResultV1("conflict", current.fingerprint)
            if preview.manifest != current:
                result = self.update_manifest(
                    preview.manifest, expected_manifest=current.fingerprint,
                    commit_guard=commit_guard,
                )
                if result.status == "conflict":
                    return result
                current = preview.manifest
            self._coordinator.epoch += 1
            for name, expected_stamp in preview.files:
                # Recheck before each deletion, including an external newer manifest commit.
                if (require_writer() != writer
                        or self._manifest().fingerprint != current.fingerprint):
                    return WriteResultV1("conflict", self._manifest().fingerprint)
                path = self.root / name
                if io.stamp(io.checked_path(path)) != expected_stamp:
                    return WriteResultV1("conflict", current.fingerprint)
                path.unlink()
            return WriteResultV1(
                "saved" if (preview.files
                            or preview.manifest.fingerprint != preview.expected_manifest)
                else "unchanged", current.fingerprint,
            )


def initialize_automatic_learning_store_v1(
    root: Path, *, limits: StoreLimitsV1 = DEFAULT_LIMITS,
) -> AutomaticLearningStoreV1:
    """Explicit absent-root initialization. A committed manifest is never rolled back."""
    require_writer()
    if not isinstance(root, Path) or type(limits) is not StoreLimitsV1:
        raise ValueError("Expected an explicit root and exact limits.")
    root = root.absolute()
    io.checked_root(root.parent)
    root.mkdir()  # Never replace or repair an existing/partially initialized root.
    for area in OBJECT_AREAS:
        (root / area).mkdir()
    with (root / ".coordination.lock").open("xb") as file:
        file.write(b"\0")
        file.flush()
        os.fsync(file.fileno())
    manifest = ManifestV1(space_id=f"automatic-{uuid.uuid4().hex}")
    temporary = io.write_temporary(root, manifest_bytes(manifest))
    try:
        os.link(temporary, root / "manifest.json")  # No-clobber initial commit.
        io.sync_directory(root)
    finally:
        io.discard_temporary(root, temporary)
    return AutomaticLearningStoreV1(root, limits=limits)


def resume_automatic_learning_store_v1(
    root: Path, *, limits: StoreLimitsV1 = DEFAULT_LIMITS,
) -> AutomaticLearningStoreV1:
    return AutomaticLearningStoreV1(root, limits=limits)
