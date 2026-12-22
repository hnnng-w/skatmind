"""Explicit private automatic Match preparation and guarded process-local access.

No routes, passive reconstruction, analysis execution, manual collection mutation,
automatic retry or repair. Final publication orders app -> source barrier -> store;
accepted writers order Product -> optional app -> source barrier. No Corpus lock
is held with a Product lock.
"""

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace

from skatmind import automatic_learning_io as io
from skatmind.automatic_historical_preparation import (
    AUCTION_ADAPTERS,
    AUCTION_BUILDERS,
    HISTORICAL_ADAPTERS,
    HISTORICAL_BUILDERS,
    PICKUP_ADAPTERS,
    PICKUP_BUILDERS,
    POINTS_ADAPTERS,
    AutomaticHistoricalGeneration,
    auction_adapters,
    build_historical_bundle,
)
from skatmind.automatic_learning_compatibility import (
    UnsupportedWriter,
    authorize_source,
    require_writer,
)
from skatmind.automatic_learning_contracts import ExclusionV1, GenerationV1
from skatmind.automatic_learning_objects import StoredObjectV1
from skatmind.automatic_learning_store import (
    _DELIVERY_RECEIPT_MAX_BYTES,
    _DELIVERY_RECEIPT_MAX_OBJECTS,
    AutomaticLearningStoreV1,
    StoreConflictError,
    StoreLimitError,
    StoreManifestError,
)
from skatmind.automatic_match_continuity import basis_for_update, basis_from_generation
from skatmind.automatic_match_preparation import (
    ADAPTERS,
    BUILDERS,
    AutomaticMatchGeneration,
    EvidenceOutcome,
    UnsupportedGeneration,
    automatic_ids,
    build_automatic_match_bundle,
    input_fingerprint,
)
from skatmind.automatic_mixed_preparation import (
    MIXED_ADAPTERS,
    MIXED_BUILDERS,
    AutomaticMixedGeneration,
    admit_generation,
    build_mixed_bundle,
    generation_object,
)
from skatmind.errors import SkatMindError

from .automatic_match_inventory import (
    InventoryConflict,
)
from .automatic_session_inventory import (
    MixedSourceCoordinator,
)
from .automatic_session_inventory import (
    capture_mixed_inventory as capture_match_inventory,
)
from .automatic_session_inventory import (
    mixed_inventory_still_current as inventory_still_current,
)
from .saved_match_analyses import archive_store

_DELIVERY_OPERATION = ContextVar("automatic_learning_delivery_operation", default=None)


@dataclass(slots=True)
class _DeliveryOperation:
    service: object
    binding: object = None


@dataclass(frozen=True, slots=True)
class AutomaticMatchServiceResult:
    status: str
    generation: AutomaticMatchGeneration | None = None
    committed: bool = False
    failure: str | None = None
    attempt: object = None
    manifest: object = None


@dataclass(frozen=True, slots=True)
class AutomaticDeliveryBinding:
    owner: object
    store: object
    attempt: object
    installed: object
    result: AutomaticMatchServiceResult
    resumed: object
    inventory: object
    epoch: int


@dataclass(frozen=True, slots=True)
class _Installed:
    reference: object
    generation: AutomaticMatchGeneration
    bundle: object
    inventory: object


@dataclass(frozen=True, slots=True)
class _MixedDeliveryReceipt:
    archive: object
    inventory: object | None  # Installation can seed only the committed archive.
    epoch: tuple


def _bounded_delivery_inputs(resumed, inventory):
    candidates = (*inventory.matches.physical[1], *inventory.sessions.physical[1])
    count = len(resumed.manifest.objects) + len(candidates)
    size = sum(row.reference.size_bytes for row in resumed.manifest.objects)
    size += sum(physical[0][2] for _name, physical, _digest in candidates)
    return count <= _DELIVERY_RECEIPT_MAX_OBJECTS and size <= _DELIVERY_RECEIPT_MAX_BYTES


def _selection(inventory, resumed):
    manifest = resumed.manifest
    states = {row.reference: row.consumption_status for row in resumed.objects}
    archived = {row.source_version.identity: row for row in manifest.sources}
    exclusions = {row.source: row for row in manifest.exclusions}
    for row in inventory.rows:
        if row.source is not None and row.status != "selected":
            exclusions[row.source] = ExclusionV1(source=row.source,
                reason="unsupported" if row.status == "ineligible" else row.status)
    live = {row.source for row in inventory.rows if row.source is not None}
    # Unknown invalid candidates never inherit a guessed Product identity. A prior
    # aggregate is hidden conservatively when its identity cannot be found alive.
    for source in manifest.sources:
        key = source.source_version.source
        if (key.family in ("match", "session", "historical_review")
                and key not in live and key not in exclusions):
            exclusions[key] = ExclusionV1(source=key, reason="missing")
    selected = []
    for value in inventory.sources:
        _obj, record, _snapshot = value
        old = archived.get(record.source_version.identity)
        if old is not None and (old != record or states[old.object_ref] != "available"):
            reason = "unsupported" if states[old.object_ref] == "unsupported" else "invalid"
            exclusions[record.source_version.source] = ExclusionV1(
                source=record.source_version.source, reason=reason)
        else:
            selected.append(value)
    # No origin validator is registered yet. Explicit unverified shared-game claims
    # block both endpoints; equal names/cards/placeholder strings establish no link.
    untrusted = {entity.source for binding in manifest.bindings
                 if binding.kind == "cross_source_game"
                 for entity in (binding.subject, binding.target) if entity is not None}
    for key in untrusted:
        exclusions[key] = ExclusionV1(source=key, reason="ambiguous")
    selected = tuple(value for value in selected if value[1].source_version.source not in untrusted)
    ids = tuple(value[1].source_version.identity for value in selected)
    opted_out = frozenset(manifest.excluded_analysis_ids)
    outcomes = tuple(EvidenceOutcome(evidence_id=entry.identity,
        status=(states[entry.envelope] if states[entry.envelope] != "available" else
                "non_current" if (entry.source_version_id not in ids
                                  or entry.identity in inventory.cent.stale_ids) else
                "explicit" if entry.identity in opted_out else "selected"))
        for entry in sorted(manifest.evidence, key=lambda entry: entry.identity))
    exclusions = tuple(sorted(exclusions.values(), key=lambda row: row.source.identity))
    identity = input_fingerprint(inventory.rows, outcomes, exclusions, ids)
    return selected, outcomes, exclusions, identity


def _requested_manifest(before, sources, obj, generation):
    records = {row.source_version.identity: row for row in before.sources}
    entries = {row.reference: row for row in before.objects}
    for source_obj, record, _snapshot in sources:
        records[record.source_version.identity] = record
        entries[source_obj.reference] = source_obj.entry
    entries[obj.reference] = obj.entry
    # Retire only the third descriptor reference. Its bytes remain an orphan until
    # explicit cleanup; all archived sources and executions remain indexed.
    roots = [row.object_ref for row in records.values()]
    roots += [row.envelope for row in before.evidence] + [row.proof for row in before.bindings]
    roots += [obj.reference] + ([before.current_generation] if before.current_generation else [])
    reached = set()

    def visit(ref):
        if ref not in reached:
            reached.add(ref)
            for dependency in entries[ref].dependencies:
                visit(dependency)

    for ref in roots:
        visit(ref)
    requested = replace(before, revision=before.revision + 1,
        objects=tuple(entries[ref] for ref in sorted(reached, key=lambda ref: ref.identity)),
        sources=tuple(records[key] for key in sorted(records)),
        current_generation=obj.reference, previous_generation=before.current_generation)
    return replace(requested, match_basis=basis_from_generation(generation, requested))


def _lost_authority(previous, inventory, resumed):
    """Block compatibility loss only for still-selected live versions."""
    if previous is None:
        return False
    live = {s.source_version.identity for _, s, _ in inventory.sources}
    retained = live.intersection(previous.recipe.source_version_ids)
    states = {row.reference: row.consumption_status for row in resumed.objects}
    manifest = resumed.manifest
    # Missing and corrupt objects (and reports depending on them) have explicit
    # quarantine outcomes. Only an unsupported contract is a compatibility veto.
    if any(s.source_version.identity in retained and states[s.object_ref] == "unsupported"
           for s in manifest.sources):
        return True
    required = set(previous.recipe.evidence_ids) - set(manifest.excluded_analysis_ids)
    return any(e.source_version_id in retained and e.identity in required
               and states[e.envelope] == "unsupported" for e in manifest.evidence)


class AutomaticMatchLearningServiceV1:
    """A separate preparation owner; a copied bundle never authorizes delivery."""

    def __init__(self, app):
        self.app = app
        self.home = app.managed_home
        self.archive_scope = app.saved_match_analyses
        self._roots = {root: io.checked_root(root) for root in (
            self.home.root, self.home.category("matches").path,
            self.home.category("sessions").path)}
        self.coordinator = MixedSourceCoordinator(self.home)
        self.attempt = None
        self.store = None
        self.archive = None
        self._installed = None
        self._cent_invalidated = False
        self._delivery_snapshot_receipt = None

    @classmethod
    def open(cls, app):
        value = cls(app)
        with app.lock:
            app.automatic_match_learning = value
        return value

    def _owner(self, attempt=None):
        try:
            if any(io.checked_root(root) != identity for root, identity in self._roots.items()):
                return False
        except (OSError, ValueError):
            return False
        return (self.app.automatic_match_learning is self
                and self.app.managed_home is self.home
                and self.app.saved_match_analyses is self.archive_scope
                and (self.archive is None or self.archive_scope.store is self.archive)
                and (attempt is None or self.attempt is attempt))

    def _store(self, *, initialize=False):
        if not self._owner():
            raise StoreConflictError("Automatic Match owner changed.")
        archive = archive_store(self.app, initialize=initialize)
        if archive is not None and self.store is None:
            # Fresh store owner shares root quotas/pins/lock, never S2/S3 reservations.
            self.archive = archive
            self.store = AutomaticLearningStoreV1(archive.root, limits=archive.limits,
                                                 _seed_delivery_receipt=True)
        if not self._owner():
            raise StoreConflictError("Automatic Match archive owner changed.")
        return self.store

    def _capture(self, store):
        epoch = self.coordinator.generation
        previous = self._delivery_snapshot_receipt
        startup = store._take_startup_delivery_receipt()
        admitted, originals = {}, {}
        resumed, archive = store._snapshot_for_delivery(
            startup if previous is None else previous.archive, admitted, originals)
        if (previous is not None and previous.inventory is not None
                and archive is not None and archive is previous.archive
                and epoch == previous.epoch
                and inventory_still_current(self.home, previous.inventory, exact_bytes=True)):
            inventory = previous.inventory
        else:
            if archive is not None and not originals:
                originals = {ref: StoredObjectV1.from_bytes(raw) for ref, raw in archive.objects
                             if ref.area == "sources"}
            inventory = capture_match_inventory(self.home, resumed.manifest.exclusions,
                store=store, resumed=resumed, admitted=admitted, originals=originals)
        if (archive is not None and archive is startup
                and not _bounded_delivery_inputs(resumed, inventory)):
            # Constructor seeding knows only archive bounds. If the complete live
            # input set exceeds the combined bound, retain strict capture admission.
            if store.snapshot() != resumed:
                raise StoreConflictError("Archive changed during unbounded startup capture.")
        with self.coordinator.lock:
            if epoch != self.coordinator.generation or not inventory_still_current(
                    self.home, inventory):
                raise InventoryConflict("Managed Match sources changed during capture.")
            self._delivery_snapshot_receipt = (
                _MixedDeliveryReceipt(archive, inventory, epoch)
                if archive is not None and _bounded_delivery_inputs(resumed, inventory) else None)
        return resumed, inventory, epoch

    def _inspect(self, store):
        if store is None:
            return AutomaticMatchServiceResult("missing"), None, None
        resumed, inventory, _epoch = self._capture(store)
        manifest = resumed.manifest
        ref = manifest.current_generation
        installed = self._installed
        # A previously installed, intact generation can be explicitly viewed as
        # outdated when another writer advances current and retains it as previous.
        if installed is not None and installed.reference in manifest.generations:
            ref = installed.reference
        if ref is None:
            return AutomaticMatchServiceResult("missing"), resumed, inventory
        obj = store.read_object(ref)
        generation = admit_generation(obj, manifest)
        states = {row.reference: row for row in resumed.objects}
        if any(states[dep].consumption_status != "available" for dep in obj.dependencies):
            return AutomaticMatchServiceResult("excluded", generation), resumed, inventory
        live = {row.source for row in inventory.rows if row.source is not None}
        sources = {row.source_version.identity: row for row in manifest.sources}
        if any(sources[key].source_version.source not in live
               for key in generation.recipe.source_version_ids):
            return AutomaticMatchServiceResult("deleted", generation), resumed, inventory
        blocked = {row.source for row in inventory.rows if row.status != "selected"}
        if any(sources[key].source_version.source in blocked
               for key in generation.recipe.source_version_ids):
            return AutomaticMatchServiceResult("excluded", generation), resumed, inventory
        if set(manifest.excluded_analysis_ids).intersection(generation.recipe.evidence_ids):
            return AutomaticMatchServiceResult("excluded", generation), resumed, inventory
        _, outcomes, _, identity = _selection(inventory, resumed)
        protected = {entry.identity for entry in manifest.evidence
                     if entry.evidence_class in ("auction", "pickup")}
        protected.update(inventory.cent.monetary_ids)
        protected.intersection_update(generation.recipe.evidence_ids)
        if any(row.evidence_id in protected and row.status != "selected" for row in outcomes):
            # A later restoration can qualify the original for an explicit
            # rebuild, but cannot silently revive a withdrawn installation.
            if installed is not None and protected.intersection(inventory.cent.stale_ids):
                with self.app.lock:
                    if self._installed is installed and installed.reference == ref:
                        self._cent_invalidated = True
            return AutomaticMatchServiceResult("excluded", generation), resumed, inventory
        if self._cent_invalidated and installed is not None and installed.reference == ref:
            return AutomaticMatchServiceResult("excluded", generation), resumed, inventory
        outdated = identity != generation.input_fingerprint or ref != manifest.current_generation
        valid_bundle = (installed is not None and installed.reference == ref
                        and installed.generation == generation)
        status = "outdated" if outdated else "current" if valid_bundle else "reconstruction_needed"
        return AutomaticMatchServiceResult(status, generation), resumed, inventory

    def inspect(self):
        """Passive validation only; never creates a store, prepares or writes."""
        try:
            result, resumed, inventory = self._inspect(self._store())
            with self.app.lock, self.coordinator.lock:
                if (not self._owner() or inventory is not None and not inventory_still_current(
                        self.home, inventory) or resumed is not None and
                        self.store._manifest() != resumed.manifest):
                    return AutomaticMatchServiceResult("conflict")
            return result
        except UnsupportedGeneration:
            return AutomaticMatchServiceResult("unsupported")
        except (StoreConflictError, InventoryConflict):
            return AutomaticMatchServiceResult("conflict")
        except StoreManifestError:
            return AutomaticMatchServiceResult("excluded", failure="invalid_storage")
        except (OSError, ValueError, SkatMindError):
            return AutomaticMatchServiceResult("excluded")

    def _archive_receipt(self, resumed, inventory, epoch):
        receipt = self._delivery_snapshot_receipt
        if (receipt is not None and receipt.archive.resumed is resumed
                and receipt.inventory == inventory and receipt.epoch == epoch):
            return receipt.archive
        return None

    def update(self, *, expected=None):
        try:
            require_writer()
        except UnsupportedWriter:
            return AutomaticMatchServiceResult("unsupported_writer")
        reservation = store = None
        commit_started = False
        requested = obj = bundle = generation = inventory = None
        with self.app.lock:
            if not self._owner() or expected is not None and (
                    expected.owner is not self or self.store is not expected.store
                    or self.attempt is not expected.attempt
                    or self._installed is not expected.installed):
                return AutomaticMatchServiceResult("conflict")
            attempt = self.attempt = object()
        try:
            if expected is not None and expected.store is None and (
                    not inventory_still_current(self.home, expected.inventory)
                    or archive_store(self.app) is not None):
                raise StoreConflictError("Automatic creation inputs changed.")
            store = self._store(initialize=True)
            resumed, inventory, epoch = self._capture(store)
            before = resumed.manifest
            # A form was validated before claiming the attempt. Its source and
            # archive must still match this fresh capture, including first creation.
            if expected is not None and (
                    expected.epoch != epoch or expected.inventory != inventory
                    or expected.store is not None and expected.resumed != resumed
                    or expected.store is None and (before.revision or before.objects)):
                raise StoreConflictError("Automatic update inputs changed.")
            sources, outcomes, exclusions, identity = _selection(inventory, resumed)
            previous = (None if before.current_generation is None else
                        admit_generation(store.read_object(before.current_generation), before))
            if _lost_authority(previous, inventory, resumed):
                return AutomaticMatchServiceResult("unsupported")
            same = previous is not None and previous.input_fingerprint == identity
            installed = self._installed
            if (same and installed is not None and not self._cent_invalidated
                    and installed.reference == before.current_generation
                    and installed.generation == previous):
                # Consumption does full before/after authorization, including storage pins.
                consumed = self.consume(lambda bundle: bundle)
                # consume captures its own attempt. Authorize this update's receipt
                # against its original state, including changes around that call.
                with self.app.lock, self.coordinator.lock, store._guard():
                    if (not self._owner(attempt) or self._installed is not installed
                            or self._cent_invalidated
                            or self.store is not store or self.coordinator.generation != epoch
                            or consumed is not installed.bundle or store._manifest() != before
                            or not inventory_still_current(self.home, inventory)):
                        raise StoreConflictError("Automatic reuse was superseded.")
                    return AutomaticMatchServiceResult("reused", previous, attempt=attempt,
                                                       manifest=before)
            selected_ids = tuple(value[1].source_version.identity for value in sources)
            auction = (any(row.evidence_class == "auction" for row in before.evidence)
                       or previous is not None
                       and previous.recipe.adapter_versions in (AUCTION_ADAPTERS, POINTS_ADAPTERS))
            pickup = (auction or any(row.evidence_class == "pickup" for row in before.evidence)
                      or previous is not None
                      and previous.recipe.adapter_versions == PICKUP_ADAPTERS)
            historical = (pickup or bool(inventory.historical.rows)
                or type(previous) is AutomaticHistoricalGeneration
                or any(row.evidence_class == "historical" for row in before.evidence)
                or any(row.source_version.source.family == "historical_review"
                       for row in before.sources))
            mixed = (historical or bool(inventory.sessions.rows)
                     or type(previous) is AutomaticMixedGeneration
                     or any(row.source_version.source.family == "session"
                            for row in before.sources))
            catalog_revision = (0 if previous is None else previous.recipe.catalog_revision)
            if previous is None and sources or previous is not None and (
                    previous.recipe.source_version_ids != selected_ids):
                catalog_revision += 1
            match_ids = tuple(row[1].source_version.identity for row in sources
                              if row[1].source_version.source.family == "match")
            selected_evidence = {row.evidence_id for row in outcomes if row.status == "selected"}
            match_evidence_ids = tuple(sorted(row.identity for row in before.evidence
                if row.identity in selected_evidence and row.source_version_id in match_ids
                and row.evidence_class in ("decision", "rollout")))
            basis = basis_for_update(store, before, previous, match_ids, match_evidence_ids)
            old_match_ids = () if basis is None else basis.recipe.source_version_ids
            match_revision = 0 if basis is None else basis.recipe.catalog_revision
            if match_ids != old_match_ids:
                match_revision += 1
            catalog_revision = (max(catalog_revision, match_revision) if mixed else match_revision)
            corpus_id, dataset_id = automatic_ids(before.space_id)
            with ExitStack() as stack:
                refs = {value[1].object_ref for value in sources if value[1] in before.sources}
                evidence_ids = tuple(row.evidence_id for row in outcomes
                                     if row.status == "selected")
                refs.update(entry.envelope for entry in before.evidence
                            if entry.identity in evidence_ids)
                stack.enter_context(store.pin_objects(
                    tuple(refs), expected_manifest=before.fingerprint))
                evidence = store.read_evidence_many(evidence_ids,
                                                     expected_manifest=before.fingerprint)
                for original, record, _ in sources:
                    if record not in before.sources:
                        authorize_source(original, record, before)
                with self.app.lock:
                    if not self._owner(attempt):
                        raise StoreConflictError("Automatic preparation attempt changed.")
                    reservation = store.begin_candidate(tuple(value[0] for value in sources),
                                                        expected_manifest=before.fingerprint)
                if historical:
                    bundle = build_historical_bundle(sources, evidence, corpus_id=corpus_id,
                        dataset_id=dataset_id, catalog_revision=match_revision,
                        pickup=pickup, auction=auction)
                elif mixed:
                    bundle = build_mixed_bundle(sources, evidence, mixed=True, corpus_id=corpus_id,
                        dataset_id=dataset_id, catalog_revision=match_revision)
                else:
                    bundle = build_automatic_match_bundle(sources, evidence, corpus_id=corpus_id,
                        dataset_id=dataset_id, catalog_revision=catalog_revision)
                recipe = GenerationV1(source_version_ids=selected_ids,
                    evidence_ids=evidence_ids,
                    exclusions=exclusions, skipped_situations=bundle.skipped,
                    corpus_id=corpus_id, dataset_id=dataset_id, catalog_revision=catalog_revision,
                    seed=0, partition_weights=(70, 15, 15),
                    adapter_versions=(auction_adapters(row.entry for row in evidence)
                                      if auction else
                                      PICKUP_ADAPTERS if pickup else
                                      HISTORICAL_ADAPTERS if historical else
                                      MIXED_ADAPTERS if mixed else ADAPTERS),
                    builder_versions=(AUCTION_BUILDERS if auction else
                                      PICKUP_BUILDERS if pickup else
                                      HISTORICAL_BUILDERS if historical else
                                      MIXED_BUILDERS if mixed else BUILDERS),
                    derived_fingerprints=bundle.fingerprints)
                generation = (AutomaticHistoricalGeneration(
                    recipe, inventory.rows, outcomes, identity, match_revision) if historical else
                    AutomaticMixedGeneration(recipe, inventory.rows, outcomes, identity,
                                             match_revision) if mixed else
                    AutomaticMatchGeneration(recipe, inventory.rows, outcomes, identity))
                if same and generation != previous:
                    raise ValueError("Reconstruction differs from the accepted generation.")
                obj = generation_object(generation, sources, evidence)
                requested = (before if same else
                             _requested_manifest(before, sources, obj, generation))
                if admit_generation(obj, requested) != generation:
                    raise ValueError("Proposed generation differs from its reader.")
                # Even a receipt hit rereads all bytes, inventory and manifest.
                # Without this exact bounded capture keep the strict snapshot.
                receipt = self._archive_receipt(resumed, inventory, epoch)
                latest = (store.snapshot() if receipt is None else
                          store._snapshot_for_delivery(receipt)[0])
                if latest != resumed:
                    raise StoreConflictError("Automatic archive changed during preparation.")
                with self.app.lock:
                    if not self._owner(attempt):
                        raise StoreConflictError("Automatic preparation was superseded.")
                    reservation = store.begin_candidate((
                        *tuple(value[0] for value in sources), obj),
                        expected_manifest=before.fingerprint,
                        proposed_manifest=requested.fingerprint)
                for value in (*tuple(value[0] for value in sources), obj):
                    if store.publish_object(value, candidate=reservation) == "conflict":
                        raise StoreConflictError("Automatic dependency publication conflicted.")
                with self.app.lock, self.coordinator.lock:
                    def guard():
                        return (self._owner(attempt) and self.store is store
                                and self.coordinator.generation == epoch
                                and inventory_still_current(self.home, inventory))
                    commit_started = True
                    result = store.update_manifest(requested, expected_manifest=before.fingerprint,
                        candidate=reservation, commit_guard=guard,
                        publication_context=inventory.cent.publication)
                    if result.status == "conflict":
                        commit_started = False
                        raise StoreConflictError("Automatic generation publication conflicted.")
                # Read authority again: successful return alone does not mean still-current.
                return self._install(store, requested, obj, generation, bundle, inventory,
                                     attempt, epoch, "rebuilt" if same else "prepared")
        except UnsupportedWriter:
            return AutomaticMatchServiceResult("unsupported_writer")
        except UnsupportedGeneration:
            return AutomaticMatchServiceResult("unsupported")
        except StoreLimitError:
            return AutomaticMatchServiceResult("quota")
        except StoreManifestError:
            return AutomaticMatchServiceResult("failed", failure="invalid_storage")
        except (OSError, ValueError, SkatMindError) as error:
            if commit_started and store is not None and requested is not None and obj is not None:
                try:
                    authority = store.snapshot().manifest
                    if authority == requested:
                        return self._install(store, requested, obj, generation, bundle, inventory,
                                             attempt, epoch, "prepared")
                    if (obj.reference in authority.generations
                            and obj.reference not in before.generations):
                        return AutomaticMatchServiceResult("committed_superseded", generation, True)
                except (OSError, ValueError, SkatMindError):
                    return AutomaticMatchServiceResult("unconfirmed")
            status = ("conflict" if isinstance(error, (StoreConflictError, InventoryConflict))
                      else "failed")
            return AutomaticMatchServiceResult(status)
        finally:
            if store is not None and reservation is not None:
                try:
                    store.release_candidate(reservation)
                except (OSError, ValueError):
                    pass  # Never releases newer work or deletes committed dependencies.

    def _install(self, store, requested, obj, generation, bundle, inventory,
                 attempt, epoch, status):
        # Confirm publication independently of live inputs. A failed freshness
        # check below requires explicit reconstruction, never publication retry.
        previous = self._delivery_snapshot_receipt
        authority, archive = store._snapshot_for_delivery(
            None if previous is None else previous.archive)
        if authority.manifest != requested:
            return AutomaticMatchServiceResult("committed_superseded", generation, True)
        available = {row.reference for row in authority.objects
                     if row.consumption_status == "available"}
        if (not set(obj.dependencies) <= available
                or not any(row.reference == obj.reference and row.storage_status == "valid"
                           for row in authority.objects)):
            return AutomaticMatchServiceResult("reconstruction_needed", generation, True)
        # A changed manifest needs its own mixed inventory on the next capture.
        # Only the exact, bounded archive admission can be handed forward here.
        receipt = None
        if archive is not None and _bounded_delivery_inputs(authority, inventory):
            receipt = (previous if previous is not None and previous.archive is archive
                       else _MixedDeliveryReceipt(archive, None, epoch))
        with self.app.lock, self.coordinator.lock, store._guard():
            if (not self._owner(attempt) or self.store is not store
                    or self.coordinator.generation != epoch or store._manifest() != requested
                    or not inventory_still_current(self.home, inventory)):
                return AutomaticMatchServiceResult("reconstruction_needed", generation, True)
            self._delivery_snapshot_receipt = receipt
            self._installed = _Installed(obj.reference, generation, bundle, inventory)
            self._cent_invalidated = False
        return AutomaticMatchServiceResult(status, generation, True, attempt=attempt,
                                           manifest=requested)

    def consume(self, projector, *, allow_outdated=False):
        """Project/serialize unlocked, then validate immediately before delivery.

        A caller must deliver the returned value immediately; retaining a previous
        returned value does not create an authorization for subsequent requests.
        """
        attempt = self.attempt
        result, resumed, inventory = self._inspect(self._store())
        allowed = ("current", "outdated") if allow_outdated else ("current",)
        installed = self._installed
        if result.status not in allowed or installed is None:
            raise StoreConflictError("Automatic result changed, deleted or needs reconstruction.")
        epoch = self.coordinator.generation
        with self.store.pin_objects((installed.reference,),
                expected_manifest=resumed.manifest.fingerprint,
                _delivery_receipt=self._archive_receipt(resumed, inventory, epoch)):
            value = projector(installed.bundle)
            final, latest, current_inventory = self._inspect(self._store())
            with self.app.lock, self.coordinator.lock, self.store._guard():
                if (not self._owner() or self.attempt is not attempt
                        or self._installed is not installed
                        or final != result or latest.manifest != resumed.manifest
                        or current_inventory != inventory or self.coordinator.generation != epoch
                        or self.store._manifest() != resumed.manifest
                        or not inventory_still_current(self.home, inventory)):
                    raise StoreConflictError("Automatic result changed during final delivery.")
            return value

    def download(self, kind, *, allow_outdated=False):
        return self.consume(lambda bundle: bundle.download(kind), allow_outdated=allow_outdated)

    def read_delivery_evidence(self, binding, evidence_id):
        self.validate_delivery(binding)
        receipt = self._delivery_snapshot_receipt
        if receipt is not None and receipt.inventory == binding.inventory:
            return self.store.read_delivery_evidence(evidence_id, receipt.archive)
        return self.store.read_evidence(evidence_id)

    def read_delivery_evidence_many(self, binding, evidence_ids):
        """Load list captions once; the original binding still guards final delivery."""
        self.validate_delivery(binding)
        if binding.resumed is None:
            raise StoreConflictError("Automatic storage has not been created.")
        receipt = self._delivery_snapshot_receipt
        if receipt is not None and receipt.inventory == binding.inventory:
            return self.store.read_delivery_evidence_many(evidence_ids, receipt.archive,
                expected_manifest=binding.resumed.manifest.fingerprint)
        return self.store.read_evidence_many(evidence_ids,
            expected_manifest=binding.resumed.manifest.fingerprint)

    def read_delivery_historical_sources(self, binding, source_version_ids):
        """Project distinct admitted source versions, never load Reports for captions.

        These operation-local values are data only. Readers and fresh final delivery
        still protect the complete original evidence closure, including Report bytes.
        """
        from skatmind.automatic_historical_evidence import decode_historical_source

        self.validate_delivery(binding)
        if binding.resumed is None:
            raise StoreConflictError("Saved Review storage is unavailable.")
        records = {row.source_version.identity: row for row in binding.resumed.manifest.sources}
        states = {row.reference: row.consumption_status for row in binding.resumed.objects}
        values = {}
        for identity in dict.fromkeys(source_version_ids):
            record = records[identity]
            if (record.source_version.source.family != "historical_review"
                    or states[record.object_ref] != "available"):
                raise StoreConflictError("Saved Review source is unavailable.")
            values[identity] = decode_historical_source(
                self.store.read_object(record.object_ref), record)
        return values

    def capture_delivery(self):
        """Capture exact HTML/control authority, including absent-store membership."""
        attempt, installed = self.attempt, self._installed
        store = self._store()
        result, resumed, inventory = self._inspect(store)
        if inventory is None:
            inventory = capture_match_inventory(self.home)
        binding = AutomaticDeliveryBinding(self, store, attempt, installed, result, resumed,
                                            inventory, self.coordinator.generation)
        self._remember_delivery(binding)
        self.validate_delivery(binding)
        return binding

    @contextmanager
    def delivery_operation(self):
        """One response shares capture work, never final authorization or a later GET."""
        token = _DELIVERY_OPERATION.set(_DeliveryOperation(self))
        try:
            yield
        finally:
            _DELIVERY_OPERATION.reset(token)

    def _remember_delivery(self, binding):
        operation = _DELIVERY_OPERATION.get()
        if operation is not None and operation.service is self:
            operation.binding = binding

    def validate_final_delivery(self, binding):
        """Always re-read exact archive/source bytes immediately before response headers."""
        if self.store is not binding.store:
            raise StoreConflictError("Automatic delivery store owner changed.")
        token = _DELIVERY_OPERATION.set(None)
        try:
            self.validate_delivery(binding)
            if self.store is not binding.store:
                raise StoreConflictError("Automatic delivery store changed during final checks.")
        finally:
            _DELIVERY_OPERATION.reset(token)

    def validate_delivery(self, binding):
        """After serialization, immediately before headers; a projection is not authority."""
        operation = _DELIVERY_OPERATION.get()
        if (operation is not None and operation.service is self
                and operation.binding == binding):
            with self.app.lock, self.coordinator.lock:
                if (binding.owner is not self or not self._owner(binding.attempt)
                        or self.store is not binding.store
                        or self.attempt is not binding.attempt
                        or self._installed is not binding.installed
                        or self.coordinator.generation != binding.epoch
                        or not binding.inventory.cent.unchanged):
                    raise StoreConflictError("Automatic delivery owner changed during rendering.")
            return
        result, resumed, inventory = self._inspect(self._store())
        if inventory is None:
            inventory = capture_match_inventory(self.home)
        with self.app.lock, self.coordinator.lock, ExitStack() as stack:
            if self.store is not None:
                stack.enter_context(self.store._guard())
            if (binding.owner is not self or self.store is not binding.store
                    or not self._owner(binding.attempt)
                    or self.attempt is not binding.attempt
                    or self._installed is not binding.installed
                    or result != binding.result or resumed != binding.resumed
                    or inventory != binding.inventory
                    or self.coordinator.generation != binding.epoch
                    or resumed is not None and self.store._manifest() != resumed.manifest
                    or not inventory_still_current(self.home, inventory)):
                raise StoreConflictError("Automatic delivery binding changed.")
        self._remember_delivery(binding)

    def _reader_receipt(self, binding):
        operation = _DELIVERY_OPERATION.get()
        if (operation is not None and operation.service is self
                and binding.store is self.store and operation.binding == binding):
            return self._archive_receipt(binding.resumed, binding.inventory, binding.epoch)
        return None

    @contextmanager
    def delivery_reader(self, binding):
        """Keep the dependency closure pinned through HTTP delivery, outside projectors."""
        with ExitStack() as stack:
            if binding.installed is not None and binding.result.status in ("current", "outdated"):
                stack.enter_context(binding.store.pin_objects((binding.installed.reference,),
                    expected_manifest=binding.resumed.manifest.fingerprint,
                    _delivery_receipt=self._reader_receipt(binding)))
            self.validate_delivery(binding)
            yield
