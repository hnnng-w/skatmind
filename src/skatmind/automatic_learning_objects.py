"""Storage envelopes preserve finite JSON without claiming genuine execution."""

from __future__ import annotations

from dataclasses import dataclass

from .automatic_learning_codec import (
    _decode_json_and_canonical_bytes,
    _encode_json,
    _fingerprint_canonical,
    canonical_json,
    decode_json,
    integer,
    text,
)
from .automatic_learning_contracts import (
    OBJECT_AREAS,
    GenerationV1,
    ManifestV1,
    ObjectEntryV1,
    ObjectRefV1,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredObjectV1:
    area: str
    kind: str
    codec_version: int
    payload: bytes
    dependencies: tuple[ObjectRefV1, ...] = ()
    version: int = 1

    def __post_init__(self):
        self._validate_metadata()
        if _decode_json_and_canonical_bytes(self.payload)[1] != self.payload:
            raise ValueError("Storage payload must be canonical finite JSON bytes.")

    def _validate_metadata(self):
        if type(self.version) is not int or self.version != 1 or self.area not in OBJECT_AREAS:
            raise ValueError("Unsupported storage envelope.")
        text(self.kind)
        integer(self.codec_version, 1)
        if type(self.dependencies) is not tuple or any(
            type(ref) is not ObjectRefV1 for ref in self.dependencies
        ):
            raise ValueError("Dependencies must be exact immutable references.")
        if len(set(ref.identity for ref in self.dependencies)) != len(self.dependencies):
            raise ValueError("Duplicate dependency identities.")

    def to_dict(self):
        return {
            "version": self.version, "area": self.area, "kind": self.kind,
            "codec_version": self.codec_version,
            "dependencies": [ref.to_dict() for ref in self.dependencies],
            "payload": decode_json(self.payload),
        }

    @property
    def raw(self):
        return canonical_json(self.to_dict()) + b"\n"

    @property
    def reference(self):
        return self._reference(canonical_json(self.to_dict()))

    def _reference(self, canonical: bytes) -> ObjectRefV1:
        # The file terminator counts towards storage, but not towards the digest.
        return ObjectRefV1(
            area=self.area, kind=self.kind, codec_version=self.codec_version,
            fingerprint=_fingerprint_canonical("object_v1", canonical),
            size_bytes=len(canonical) + 1,
        )

    @property
    def entry(self):
        return ObjectEntryV1(reference=self.reference, dependencies=self.dependencies)

    @classmethod
    def from_bytes(cls, raw: bytes):
        return cls._decode_envelope(raw)[0]

    @classmethod
    def _from_bytes_and_reference(cls, raw: bytes) -> tuple[StoredObjectV1, ObjectRefV1]:
        result, canonical = cls._decode_envelope(raw)
        return result, result._reference(canonical)

    @classmethod
    def _decode_envelope(cls, raw: bytes) -> tuple[StoredObjectV1, bytes]:
        data, canonical = _decode_json_and_canonical_bytes(raw)
        if set(data) != {"version", "area", "kind", "codec_version", "dependencies", "payload"}:
            raise ValueError("Invalid storage envelope fields.")
        if type(data["dependencies"]) is not list or type(data["payload"]) is not dict:
            raise ValueError("Invalid storage envelope shape.")
        if raw != canonical + b"\n":
            raise ValueError("Stored objects must retain canonical bytes.")
        data["dependencies"] = tuple(ObjectRefV1.from_dict(ref) for ref in data["dependencies"])
        # The envelope check covered the entire payload. Retain only its immutable
        # canonical bytes, without re-parsing them through the direct constructor.
        data["payload"] = _encode_json(data["payload"])
        result = object.__new__(cls)
        for name, value in data.items():
            object.__setattr__(result, name, value)
        result._validate_metadata()
        return result, canonical


def manifest_bytes(manifest: ManifestV1) -> bytes:
    manifest = ManifestV1.from_dict(manifest.to_dict())
    return canonical_json({
        "document_kind": "skatmind_automatic_learning_manifest",
        "version": 1, "content_fingerprint": manifest.fingerprint,
        "manifest": manifest.to_dict(),
    }) + b"\n"


def resume_manifest(raw: bytes) -> ManifestV1:
    data = decode_json(raw)
    if (set(data) != {"document_kind", "version", "content_fingerprint", "manifest"}
            or data["document_kind"] != "skatmind_automatic_learning_manifest"
            or type(data["version"]) is not int or data["version"] != 1):
        raise ValueError("Invalid Automatic Learning manifest. Restore a known-valid copy.")
    manifest = ManifestV1.from_dict(data["manifest"])
    if data["content_fingerprint"] != manifest.fingerprint:
        raise ValueError("Invalid Automatic Learning manifest fingerprint.")
    return manifest


def validate_generation(obj: StoredObjectV1, manifest: ManifestV1) -> GenerationV1:
    if obj.kind != "generation_descriptor" or obj.codec_version not in (1, 2, 3, 4, 5, 6):
        raise ValueError("Unsupported generation descriptor.")
    data = decode_json(obj.payload)
    # Codec 2 adds the S4 input ledger. This remains structural validation only;
    # automatic_match_preparation.admit_generation owns semantic authorization.
    if obj.codec_version != 1 and type(data.get("recipe")) is not dict:
        raise ValueError("A generation requires a recipe object.")
    generation = GenerationV1.from_dict(data if obj.codec_version == 1 else data["recipe"])
    sources = {entry.source_version.identity: entry for entry in manifest.sources}
    evidence = {entry.identity: entry for entry in manifest.evidence}
    if (set(generation.source_version_ids) - sources.keys()
            or set(generation.evidence_ids) - evidence.keys()):
        raise ValueError("Generation references must be retained in the manifest.")
    selected = [sources[key] for key in generation.source_version_ids]
    if len({entry.source_version.source for entry in selected}) != len(selected):
        raise ValueError("A generation may select only one version of each logical source.")
    if any(evidence[key].source_version_id not in generation.source_version_ids
           for key in generation.evidence_ids):
        raise ValueError("Generation evidence escaped its exact source selection.")
    if obj.codec_version < 5 and any(evidence[key].evidence_class == "pickup"
                                     for key in generation.evidence_ids):
        raise ValueError("Pickup evidence requires a codec-5 generation.")
    if obj.codec_version < 6 and any(evidence[key].evidence_class == "auction"
                                     for key in generation.evidence_ids):
        raise ValueError("Original-ten evidence requires a codec-6 generation.")
    if {entry.source for entry in generation.exclusions} & {
        entry.source_version.source for entry in selected
    }:
        raise ValueError("A generation cannot include an excluded source.")
    dependencies = {entry.object_ref for entry in selected} | {
        evidence[key].envelope for key in generation.evidence_ids
    }
    if set(obj.dependencies) != dependencies:
        raise ValueError("Generation dependencies must equal selected sources and evidence.")
    return generation
