"""Batch receipts describe work; only admitted results establish comparison coverage."""

from dataclasses import dataclass
from html import escape

from skatmind import automatic_learning_io as io
from skatmind.automatic_learning_codec import decode_json
from skatmind.automatic_learning_compatibility import (
    UnsupportedMatchEvidence,
    UnsupportedSource,
    UnsupportedWriter,
    check_dependency,
    decode_original,
    decode_report,
    require_execution_writer,
    require_writer,
    verify_original,
)
from skatmind.automatic_learning_contracts import AUTOMATIC_LEARNING_MAX_OBJECT_BYTES
from skatmind.automatic_learning_objects import StoredObjectV1, resume_manifest
from skatmind.automatic_match_evidence import build_managed_match_source
from skatmind.automatic_match_execution_codec import decode_execution_value
from skatmind.automatic_session_evidence import build_managed_session_source
from skatmind.errors import SkatMindError
from skatmind.match_debrief import completed_rollout
from skatmind.match_workspace_persistence import load_match_workspace_file_v1

from .automatic_learning import automatic_learning_root_v1
from .stateful_localization import text, translated
from .task_first_rendering import disclosure, paragraph


@dataclass(frozen=True)
class BatchAccess:
    restriction: str | None = None
    can_resume: bool = True


def _matches_report(obj, source, report, entry, key, target):
    """Use the archive's exact reader for native controls and explicit continuation."""
    value = decode_report(report, entry, source, obj)
    if entry.evidence_class != "rollout":
        return value.comparison.decision == target and value.comparison.status == "complete"
    if report.kind == "session_rollout":
        row, request = target
        result = value.execution.result.result.document
        return (value.checkpoint == row.checkpoint and value.observation == row.observation
                and value.execution.request == request
                and result["whole_game_rollout_result"]["status"] == "complete")
    return (value.comparison is not None and value.report.value.options == target
            and key == f"{value.report.match_position}:{value.report.decision_index}")


def _poll_match(obj, report, entry, key, target):
    """Advisory only: check compatibility and the frozen input without admitting evidence."""
    check_dependency(obj, report)
    data = decode_json(report.payload)
    if entry.evidence_class != "rollout":
        return data["result"]["status"] == "complete"
    if report.kind == "session_rollout":
        row, request = target
        return (data["checkpoint"] == row.checkpoint.to_dict()
                and data["observation"] == row.observation.to_dict()
                and decode_execution_value(data["request"]) == request
                and decode_execution_value(data["result"])["document"][
                    "whole_game_rollout_result"]["status"] == "complete")
    match = decode_execution_value(data["report"])
    return (completed_rollout(match) and match.value.options == target
            and match.value.profile_binding.acting_player_id == entry.situation.actor_id
            and key == f"{match.match_position}:{match.decision_index}")


def _can_reconcile(app, active, state, root, manifest, original, obj, *, session, poll):
    """Look only for complete comparisons for this exact run. Never publish from this read."""
    from .pickup_review import comparison_identity

    if session:
        from .session_batch import review_targets
    else:
        from .whole_match_job import review_targets

    plays, decisions, actor = review_targets(app, active, state)
    comparisons = {comparison_identity(d): k for k, d in decisions.items() if d is not None}
    targets = plays | {k: decisions[k] for k in comparisons.values()}
    positions = {} if session else {s.observed_game.game_id: s.match_position
                                    for s in active.workspace.slots if s.observed_game}
    version = original.source_version.identity
    candidates = {}
    for entry in manifest.evidence:
        if entry.source_version_id != version:
            continue
        if entry.evidence_class in ("auction", "pickup"):
            key = comparisons.get(entry.semantic_fingerprint)
        elif entry.evidence_class == "rollout" and entry.situation.actor_id == actor:
            position = 1 if session else positions.get(entry.situation.game_id)
            key = f"{position}:{entry.situation.decision_index}"
        else:
            continue
        if key in targets:
            candidates.setdefault(key, []).append(entry)

    source = None if poll else decode_original(obj, original)
    objects = {o.reference: o for o in manifest.objects}
    covered = 0
    for key, entries in candidates.items():
        previous = state["refs"].get(key)
        retained = previous[1] if previous and previous[0] != "saving" else None
        # A second execution for an already covered row cannot advance a partial
        # run. Prefer the receipt's exact identity whenever it is still valid.
        if len(candidates) < len(targets) and all(e.identity == retained for e in entries):
            continue
        for entry in sorted(entries, key=lambda e: e.identity != retained):
            try:
                raw = io.read_bounded(io.object_path(root, entry.envelope),
                                      AUTOMATIC_LEARNING_MAX_OBJECT_BYTES)
                report = StoredObjectV1.from_bytes(raw)
                if report.entry != objects[entry.envelope]:
                    continue
                if poll:
                    matches = _poll_match(obj, report, entry, key, targets[key])
                else:
                    matches = _matches_report(obj, source, report, entry, key, targets[key])
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError,
                    SkatMindError):
                continue
            if matches:
                if entry.identity != retained:
                    return True
                covered += 1
                break
    return covered > 0 and covered == len(targets)


def batch_access(app, active, *, session, state=None, poll=False):
    """Return the write restriction and whether this run has a useful continuation."""
    restriction = None
    try:
        require_writer()
    except UnsupportedWriter as error:
        restriction = error.status
    try:
        root = automatic_learning_root_v1(app.managed_home)
        io.checked_root(root)
        limit = AUTOMATIC_LEARNING_MAX_OBJECT_BYTES
        manifest = resume_manifest(io.read_bounded(root / "manifest.json", limit))
        fingerprint = (active.document.content_fingerprint if session
                       else active.capture.content_fingerprint)
        if not any(r.source_version.content_fingerprint == fingerprint for r in manifest.sources):
            return BatchAccess(restriction, not restriction)
        if session:
            live = build_managed_session_source(active.document)
        else:
            document = load_match_workspace_file_v1(active.path).document
            if (document.content_fingerprint != fingerprint
                    or document.workspace != active.workspace):
                return BatchAccess(restriction, not restriction)
            live = build_managed_match_source(document)
        original = next((r for r in manifest.sources if r.source_version == live[1].source_version),
                        None)
        if original is not None:
            path = io.object_path(root, original.object_ref)
            obj = StoredObjectV1.from_bytes(io.read_bounded(path, limit))
            verify_original(live, obj, original, manifest)
            if not restriction:
                try:
                    require_execution_writer(obj)
                except UnsupportedWriter as error:
                    restriction = error.status
            if restriction and state:
                possible = _can_reconcile(app, active, state, root, manifest,
                                          original, obj, session=session, poll=poll)
                return BatchAccess(restriction, possible)
    except UnsupportedMatchEvidence:
        return BatchAccess(UnsupportedSource.status, False)
    except (OSError, ValueError, SkatMindError):
        # Missing or damaged bytes and storage conflicts do not prove incompatibility.
        # Actual work still requires full independent admission in the worker.
        pass
    return BatchAccess(restriction, not restriction)


def progress_status(locale, state, phase_key, *, assessable, recorded, access,
                    counts_key="whole_review.progress"):
    refs = state["refs"].values()
    computed = sum(ref[0] == "computed" for ref in refs)
    reused = sum(ref[0] == "reused" for ref in refs)
    # Keep the existing progress wire format. A restart can restore authority
    # or open an interrupted run with a different package.
    if access.restriction and (not access.can_resume or state["phase"] != "finished"):
        phase_key = "automatic.state." + access.restriction
    return {
        **({} if access.can_resume else {"can_resume": False}),
        "processed": computed + reused,
        "label": text(locale, phase_key)
        + " · " + text(
            locale, "batch.processed", count=computed + reused, total=assessable),
        "counts": text(locale, counts_key, total=recorded,
                       computed=computed, reused=reused),
    }


def progress_panel(locale, watch, status, settings):
    # Returned comparisons carry navigation authority the generic projection cannot reproduce.
    polling = f' data-batch-watch="{escape(watch)}"' if watch else ""
    return ('<div class="batch-summary"><p role="status" aria-live="polite"' + polling
            + ' data-unavailable="' + translated(locale, "batch.watch_unavailable")
            + '">' + escape(status["label"]) + '</p><p data-batch-counts>'
            + escape(status["counts"]) + '</p>'
            + paragraph(locale, "whole_review.settings", objective=text(locale, "rollout.objective."
                + settings["objective"]), worlds=settings["requested_worlds"])
            + disclosure(locale, "batch.calculation", paragraph(locale, "batch.budget",
                seconds=settings["wall_clock_timeout_ms"] // 1000, seed=settings["random_seed"]))
            + '</div>')


def comparison_coverage(locale, total, complete, forced, incomplete):
    metrics = (("available", complete), ("forced", forced), ("gaps", total - complete - forced),
               ("incomplete", incomplete))
    return ('<section class="batch-summary"><h3>' + translated(locale, "whole_review.coverage",
            total=total) + '</h3><dl>' + ''.join('<div><dt>' + translated(locale, "batch." + key)
            + f'</dt><dd>{count}</dd></div>' for key, count in metrics) + '</dl></section>')
