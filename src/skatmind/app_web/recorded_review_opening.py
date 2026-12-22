from __future__ import annotations

import re

from skatmind.api.v1.session import files as session_files
from skatmind.automatic_learning_codec import fingerprint
from skatmind.errors import SkatMindError
from skatmind.match_workspace_persistence import load_match_workspace_file_v1

from .managed_item_storage import validate_managed_direct_child_path_v1
from .match_frontend import open_unified_match_v1
from .session_batch_routes import SCOPES as SESSION_SCOPES
from .session_frontend import open_guided_session_v1
from .whole_match_progress import file_identity
from .whole_match_routes import SCOPES as MATCH_SCOPES
from .workflow_state import StaleFrontendWorkflowRevisionError

RECORDED_REVIEW_ROUTE = "/review/recorded"
OPEN_RECORDING_ROUTE = "/review/open-recording"
RECORDING_FAMILIES = ("sessions", "matches")


class RecordingOpenConflict(StaleFrontendWorkflowRevisionError):
    def __init__(self, reason="selection"):
        self.reason = reason
        super().__init__("The selected recording context changed.")


def require_unique_recording(app, active, version, physical=None):
    """Bind one save attempt to an opened file and its unique logical owner.

    Resume the bounded family inventory outside the commit. Under the source
    barrier only compare fresh physical identities and bytes against that capture.
    """
    from .automatic_match_inventory import _capture, capture_match_inventory
    from .automatic_session_inventory import capture_session_inventory

    family = version.source.family
    root = app.managed_stateful.root("sessions" if family == "session" else "matches")
    try:
        if active.category_root != root or active.path.parent != root:
            raise RecordingOpenConflict("file")
        if physical is None:
            capture = capture_session_inventory if family == "session" else capture_match_inventory
            inventory = capture(app.managed_home)
            locator = fingerprint(family + "_candidate_locator_v1", active.path.name)
            if not any(row.candidate_id == locator and row.status == "selected"
                       and row.source_version_id == version.identity for row in inventory.rows):
                raise RecordingOpenConflict("file")
            physical = inventory.physical
        else:
            identity, entries = _capture(root)
            if (identity, tuple(row[:3] for row in entries)) != physical:
                raise RecordingOpenConflict("file")
        if active.saved_file_identity != file_identity(active.path):
            raise RecordingOpenConflict("file")
        return physical
    except (OSError, ValueError, SkatMindError) as error:
        raise RecordingOpenConflict("file") from error


def require_recording_fresh_v1(active, family: str):
    """Return this check's strict document without replacing the active recording."""
    try:
        validate_managed_direct_child_path_v1(active.category_root, active.path,
                                             expected_kind="file")
        if family == "sessions":
            document = session_files.load_session_file(active.path).value.document
            expected = active.document.content_fingerprint
        else:
            document = load_match_workspace_file_v1(active.path).document
            expected = active.capture.content_fingerprint
        if document.content_fingerprint != expected:
            raise RecordingOpenConflict("file")
        return document
    except (OSError, ValueError, SkatMindError) as error:
        raise RecordingOpenConflict("file") from error


def open_recording_for_review_v1(context, values: dict[str, str]) -> str:
    if set(values) - {"bound_selection"} != {"family", "handle", "generation"}:
        raise ValueError("Recording selection accepts only family, handle and generation.")
    family = values["family"]
    if (family not in RECORDING_FAMILIES or (family != "sessions" and "bound_selection" in values)
            or not re.fullmatch(r"[0-9a-f]{64}", values["handle"])
            or not re.fullmatch(r"[1-9][0-9]{0,15}", values["generation"])):
        raise ValueError("Recording selection fields are invalid.")
    managed = context.managed_stateful
    attribute = "active_session" if family == "sessions" else "active_match"
    gate = managed.session_lifecycle_lock if family == "sessions" else managed.match_lifecycle_lock
    generation = int(values["generation"])

    def resolve():
        try:
            entry = managed.resolve(family, handle=values["handle"], generation=generation)
        except ValueError as error:
            raise RecordingOpenConflict() from error
        if entry.summary.status != "available":
            raise RecordingOpenConflict()
        return entry

    with context.lock:
        entry = resolve()
        previous = getattr(managed, attribute)
        root = managed.root(family)
    with gate:
        with context.lock:
            if getattr(managed, attribute) is not previous or resolve() is not entry:
                raise RecordingOpenConflict()
        same = (previous is not None and previous.handle == entry.summary.handle
                and previous.path == entry.path)
        if same:
            active = previous
        else:
            try:
                active = (open_guided_session_v1(root, entry) if family == "sessions"
                          else open_unified_match_v1(root, entry))
            except (OSError, ValueError, SkatMindError) as error:
                raise RecordingOpenConflict() from error
        lock = active.lock if family == "sessions" else active.capture.lock
        with lock:
            identity = (active.state.session_id if family == "sessions"
                        else active.workspace.match_definition.match_id)
            if identity != entry.summary.semantic_product_id:
                raise RecordingOpenConflict()
            require_recording_fresh_v1(active, family)
            if family == "sessions":
                from skatmind.accounting_state import CentRoundV1
                from skatmind.accounting_store import load_accounting
                from skatmind.event_context_sources import recording_version_v1

                from .cent_sources import bound_selection, open_bound, session_entries
                journal = load_accounting(context.managed_home.root)
                owner = journal.for_source(recording_version_v1(active.document).source)
                if isinstance(owner, CentRoundV1):
                    binding = owner.context.binding(recording_version_v1(active.document).source)
                    try:
                        bound = open_bound(context, owner, binding, session_entries(context))
                    except (OSError, ValueError, SkatMindError) as error:
                        raise RecordingOpenConflict("file") from error
                    if (bound.path != active.path or bound.document != active.document
                            or values.get("bound_selection") != bound_selection(
                                context, journal, owner, binding, bound)):
                        raise RecordingOpenConflict("file")
                elif "bound_selection" in values:
                    raise RecordingOpenConflict("file")
            with context.lock:
                if getattr(managed, attribute) is not previous or resolve() is not entry:
                    raise RecordingOpenConflict()
                if not same:
                    from .recording_deletion import invalidate_deletion_activation
                    invalidate_deletion_activation(context, previous, active)
                    if family == "sessions":
                        managed.activate_session(active)
                    else:
                        managed.activate_match(active)
                    context.form_feedback.clear(family)
            location = SESSION_SCOPES if family == "sessions" else MATCH_SCOPES
        if not same and previous is not None:
            old_lock = previous.lock if family == "sessions" else previous.capture.lock
            with old_lock:
                previous.live.configure(None)
                if family == "sessions":
                    previous.clear_execution()
                else:
                    previous.capture.report_store.clear()
                    previous.recovery.clear()
    return location
