"""Recording handoffs from a displayed, process-local Match Report."""

import hmac
import re

from .recorded_review_opening import RecordingOpenConflict, require_recording_fresh_v1
from .whole_match_progress import file_identity

REPORT_RETURN = re.compile(
    r"/matches/reports/(?P<report>[0-9a-f]{64})/return/(?P<game>[1-9]|[12][0-9]|3[0-6])/"
    r"(?P<target>recording|initial-hand|play-(?:[1-9]|[12][0-9]|30))/(?P<proof>[0-9a-f]{64})"
)


def report_returns(active, report_id, position):
    """Capture under the Match lock; the browser fragment is only a scroll hint."""
    store = active.capture.report_store
    report = store.get(report_id)
    if (report is None or report.match_position not in (None, position)
            or report.workspace_revision != active.workspace.revision
            or report.match_id != active.workspace.match_definition.match_id):
        raise RecordingOpenConflict()
    game = active.workspace.slots[position - 1].observed_game
    targets = ["recording", "initial-hand"]
    if game:
        targets.extend(f"play-{play.decision_index}" for play in game.plays)
    owner = (active.handle, active.saved_file_identity, active.capture.content_fingerprint,
             store.generation, report_id, position)
    links = {}
    for target in targets:
        proof = hmac.digest(active.card_entry_key, repr((owner, target)).encode(), "sha256").hex()
        links[target] = f"/matches/reports/{report_id}/return/{position}/{target}/{proof}"
    return links


def require_report_return(app, active, origin):
    """Caller owns the Match lock, both before selection and at delivery."""
    with app.lock:
        if active.retired or app.managed_stateful.active_match is not active:
            raise RecordingOpenConflict()
    links = report_returns(active, origin["report"], int(origin["game"]))
    if not hmac.compare_digest(links.get(origin["target"], ""), origin[0]):
        raise RecordingOpenConflict()
    require_recording_fresh_v1(active, "matches")
    if active.saved_file_identity != file_identity(active.path):
        raise RecordingOpenConflict()
