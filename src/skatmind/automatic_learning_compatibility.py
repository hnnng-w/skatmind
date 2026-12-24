"""Closed private archive contracts. Distribution metadata grants no read authority."""

from dataclasses import replace
from importlib import metadata

from .automatic_learning_codec import canonical_json, decode_json
from .automatic_learning_contracts import REPORT_KINDS, SOURCE_KINDS
from .match_workspace_persistence_contracts import (
    LEGACY_MATCH_WORKSPACE_DOCUMENT_KIND,
    MATCH_WORKSPACE_DOCUMENT_KIND,
)
from .session_persistence_contracts import (
    LEGACY_SESSION_PERSISTENCE_DOCUMENT_KIND,
    SESSION_PERSISTENCE_DOCUMENT_KIND,
)


class UnsupportedMatchEvidence(ValueError):
    """No semantic reader for this intact contract."""


class UnsupportedWriter(ValueError):
    """Publication is unavailable for this runtime or a specific dependency."""

    status = "unsupported_writer"


class UnsupportedSource(UnsupportedWriter):
    """The indexed original has no compatible reader for this operation."""

    status = "unsupported_source"


class UnsupportedCombination(UnsupportedWriter):
    """The original is readable, but cannot support this writer's execution."""

    status = "unsupported_combination"


COMPATIBILITY_STATUSES = frozenset({
    UnsupportedWriter.status, UnsupportedSource.status, UnsupportedCombination.status,
})


HEADER = ("version", "producer", "producer_contract", "package_version")
# (kind, codec) selects one exact method-specific decoder and producer contract.
# Envelope, payload and producer contract versions are all exactly 1.
_CURRENT = {
    ("match_source", 2): "managed_match_decision",
    ("match_decision", 2): "managed_match_decision",
    ("match_rollout", 2): "managed_match_rollout",
    ("session_source", 2): "managed_session_recorded_review",
    ("session_decision", 2): "managed_session_recorded_review",
    ("session_rollout", 2): "managed_session_recorded_review",
    ("historical_source", 2): "native_historical_review",
    ("historical_review", 2): "native_historical_review",
    ("match_historical", 2): "native_historical_review",
    ("match_auction", 5): "original_ten_auction_rollout_v1",
    ("match_auction", 6): "original_ten_auction_rollout_v1",
    ("session_auction", 2): "original_ten_auction_rollout_v1",
    ("match_pickup", 2): "joint_pickup_rollout_v1",
    ("session_pickup", 2): "joint_pickup_rollout_v1",
}
READERS = {"0.17.0": _CURRENT.copy()}
WRITERS = {"0.17.0": _CURRENT.copy()}
DEPENDENCIES = frozenset({("0.17.0", "0.17.0")})  # source, execution
LEGACY_COMPARISONS = frozenset({
    ("match_auction", 1), ("match_auction", 2), ("match_auction", 3), ("match_auction", 4),
    ("session_auction", 1), ("session_pickup", 1), ("match_pickup", 1),
})
_CONTRACTS = {
    "match": (MATCH_WORKSPACE_DOCUMENT_KIND, LEGACY_MATCH_WORKSPACE_DOCUMENT_KIND),
    "session": (SESSION_PERSISTENCE_DOCUMENT_KIND, LEGACY_SESSION_PERSISTENCE_DOCUMENT_KIND),
    "historical_review": ("saved_historical_review",),
}


def require_writer():
    from . import __version__, _version

    try:
        package = metadata.version("skatmind")
        versions = {d.version for d in metadata.distributions(name="skatmind")}
    except (OSError, ValueError, TypeError, LookupError, metadata.PackageNotFoundError) as error:
        raise UnsupportedWriter("Missing archive writer identity.") from error
    if (type(package) is not str or package not in WRITERS or versions != {package}
            or package != __version__ or package != _version.__version__
            or WRITERS[package] != _CURRENT or READERS.get(package) != _CURRENT
            or (package, package) not in DEPENDENCIES):
        raise UnsupportedWriter("Unsupported or contradictory archive writer.")
    return package


def header(kind, codec, package):
    """Canonical representation for a live projection or an independently checked reader."""
    return {"version": 1, "producer": _CURRENT[kind, codec], "producer_contract": 1,
            "package_version": package}


def execution_header(kind, codec=2):
    package = require_writer()
    result = header(kind, codec, package)
    if (WRITERS[package].get((kind, codec)) != result["producer"]
            or READERS.get(package, {}).get((kind, codec)) != result["producer"]):
        raise UnsupportedWriter("No compatible execution adapter.")
    return result


def read_header(obj, data):
    kind, codec = obj.kind, obj.codec_version
    package = data.get("package_version")
    area = "sources" if kind in SOURCE_KINDS.values() else "reports"
    if (obj.area != area or obj.version != 1 or type(package) is not str
            or type(data.get("version")) is not int or data["version"] != 1
            or type(data.get("producer_contract")) is not int or data["producer_contract"] != 1
            or type(data.get("producer")) is not str
            or READERS.get(package, {}).get((kind, codec)) != data["producer"]):
        raise UnsupportedMatchEvidence("Unsupported archive producer contract.")
    return package


def comparison_payload(obj):
    data = decode_json(obj.payload)
    if (obj.kind, obj.codec_version) not in LEGACY_COMPARISONS:
        read_header(obj, data)
        for key in HEADER:
            del data[key]
    return data


def check_dependency(source, report):
    package = read_header(source, decode_json(source.payload))
    if report.area != "reports" or report.dependencies != (source.reference,):
        raise ValueError("An execution needs its exact original.")
    if (report.kind, report.codec_version) in LEGACY_COMPARISONS:
        if package != "0.17.0":
            raise UnsupportedMatchEvidence("Unsupported legacy comparison source.")
    elif (package, read_header(report, decode_json(report.payload))) not in DEPENDENCIES:
        raise UnsupportedMatchEvidence("Unsupported source/execution combination.")


def decode_original(obj, record):
    from .automatic_historical_evidence import decode_historical_source
    from .automatic_match_evidence import decode_match_source
    from .automatic_session_evidence import decode_session_source

    version = record.source_version
    family = version.source.family
    if (obj.kind != SOURCE_KINDS[family] or obj.reference != record.object_ref
            or version.source_contract not in _CONTRACTS[family] or version.contract_version != 1):
        raise UnsupportedMatchEvidence("Unsupported original source contract.")
    return {"match": decode_match_source, "session": decode_session_source,
            "historical_review": decode_historical_source}[family](obj, record)


def resolve_source(live, store, before, *, originals=None):
    """Return the physical original, after full reconstruction and live comparison."""
    key = live[1].source_version.identity
    matches = [s for s in before.sources if s.source_version.identity == key]
    if not matches:
        return live
    original, = matches
    obj = (store.read_object(original.object_ref) if originals is None
           else originals.get(original.object_ref))
    if obj is None:
        raise ValueError("Missing admitted original source.")
    resolved = verify_original(live, obj, original, before)
    if store._manifest() != before:
        raise ValueError("The archived original disagrees with the captured recording.")
    return resolved


def verify_original(live, obj, original, before):
    """Verify one indexed dependency independently of the caller's storage guard."""
    proposed, record, projection = live
    entry = obj.entry
    if entry.reference != original.object_ref or entry not in before.objects:
        raise ValueError("The original does not match its indexed object.")
    decoded = decode_original(obj, original)
    expected = decode_json(proposed.payload)
    expected["package_version"] = read_header(obj, decode_json(obj.payload))
    actual = decoded.snapshot if obj.kind == "match_source" else decoded
    if obj.kind == "historical_source":
        projection = replace(projection, record=original, package=decoded.package)
    elif obj.kind != "match_source":
        projection = replace(projection, record=original)
    if (replace(record, object_ref=original.object_ref) != original
            or replace(proposed, payload=canonical_json(expected)) != obj
            or projection != actual):
        raise ValueError("The archived original disagrees with the captured recording.")
    return obj, original, actual


def resolve_execution_source(live, store, before):
    """Resolve before reuse; only a new execution needs a permitted writer pair."""
    try:
        return resolve_source(live, store, before)
    except UnsupportedMatchEvidence as error:
        require_writer()
        raise UnsupportedSource("No compatible reader for the original.") from error


def for_execution(live, store):
    if store is not None:
        live = resolve_execution_source(live, store, store._manifest())
    require_execution_writer(live[0])
    return live


def require_execution_writer(obj):
    _require_combination(obj, require_writer())


def _require_combination(obj, writer):
    if (read_header(obj, decode_json(obj.payload)), writer) not in DEPENDENCIES:
        raise UnsupportedCombination("No compatible execution adapter for this source.")


def decode_report(obj, entry, source, source_object, *, publishing=False):
    from .automatic_auction_evidence import decode_auction
    from .automatic_historical_evidence import decode_historical_execution
    from .automatic_match_evidence import decode_match_decision
    from .automatic_match_historical_evidence import decode_match_historical_execution
    from .automatic_match_rollout_evidence import decode_match_rollout
    from .automatic_pickup_evidence import decode_pickup
    from .automatic_session_evidence import decode_session_execution

    family = source.record.source_version.source.family
    if obj.kind != REPORT_KINDS.get((family, entry.evidence_class)):
        raise UnsupportedMatchEvidence("Unsupported execution family.")
    check_dependency(source_object, obj)
    adapter = {
        "session_auction": decode_auction, "match_auction": decode_auction,
        "session_pickup": decode_pickup, "match_pickup": decode_pickup,
        "match_decision": decode_match_decision, "match_rollout": decode_match_rollout,
        "session_decision": decode_session_execution, "session_rollout": decode_session_execution,
        "historical_review": decode_historical_execution,
        "match_historical": decode_match_historical_execution,
    }[obj.kind]
    if publishing and obj.kind in ("match_decision", "match_historical"):
        return adapter(obj, entry, source, publishing=True)
    return adapter(obj, entry, source)


def authorize_source(obj, record, before):
    writer = require_writer()
    version = record.source_version
    existing = [s for s in before.sources if s.source_version.identity == version.identity]
    if existing:
        if existing != [record] or obj.entry not in before.objects:
            raise ValueError("A different original already owns this version.")
    elif (version.source in before.historical_retired
          or any(s.source_version.source == version.source and s.scope != record.scope
                 for s in before.sources)
          or read_header(obj, decode_json(obj.payload)) != writer
          or (obj.kind, obj.codec_version) not in WRITERS[writer]):
        raise UnsupportedWriter("Cannot publish this source.")
    return decode_original(obj, record)


def authorize_evidence(value, before):
    """Re-enter the original readers, including on save-only retries."""
    writer = require_writer()
    obj, report = value.objects
    try:
        source = authorize_source(obj, value.source, before)
    except UnsupportedMatchEvidence as error:
        raise UnsupportedSource("No compatible reader for the original.") from error
    _require_combination(obj, writer)
    if (read_header(report, decode_json(report.payload)) != writer
            or (report.kind, report.codec_version) not in WRITERS[writer]):
        raise UnsupportedWriter("Cannot publish this execution.")
    decode_report(report, value.evidence, source, obj,
                  publishing=value.evidence not in before.evidence)


def evidence_manifest(value, before):
    """Derive the only admissible append (or exact repeat) for a typed attempt."""
    from .automatic_learning_contracts import HistoricalReviewHeadV1

    record, entry = value.source, value.evidence
    heads = before.historical_heads
    if entry.envelope.kind == "historical_review":
        head = HistoricalReviewHeadV1(source=record.source_version.source,
            source_version_id=record.source_version.identity, evidence_id=entry.identity)
        heads = tuple(sorted((*(row for row in heads if row.source != head.source), head),
                             key=lambda row: row.source.identity))
    return replace(before, revision=before.revision + 1,
        objects=before.objects + tuple(obj.entry for obj in value.objects
                                       if obj.entry not in before.objects),
        sources=before.sources + (() if record in before.sources else (record,)),
        evidence=before.evidence + (() if entry in before.evidence else (entry,)),
        historical_heads=heads)
