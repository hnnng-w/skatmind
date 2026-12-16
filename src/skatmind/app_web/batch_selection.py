"""Re-admit a signed batch row without resolving the archive under its own writer."""

from contextlib import ExitStack, contextmanager

from skatmind.automatic_learning_io import acquire_local_lease, release_local_lease
from skatmind.match_source_coordination import match_source_coordinator

from .recorded_review_opening import RecordingOpenConflict


def batch_publication(app, family, origin, entry):
    session = family == "session"
    if session:
        from .session_batch import progress_file
        from .session_batch_web import require_origin
    else:
        from .whole_match_job import progress_file
        from .whole_match_web import require_origin

    active = require_origin(app, origin, entry=entry)
    lock = active.lock if session else active.capture.lock
    owner = app.session_batch if session else app.whole_match
    progress = progress_file(app, active)
    source = match_source_coordinator(active.category_root).watch_source(active.path.name)
    epoch = source.generation

    @contextmanager
    def publication():
        # A producer may already own the recording and be waiting on this writer.
        # The worker lock pins a local worker's existing lease against release.
        with ExitStack() as locks:
            for fence in (lock, app.lock, owner.lock, source.lock):
                if not fence.acquire(blocking=False):
                    raise RecordingOpenConflict()
                locks.callback(fence.release)
            current = (app.managed_stateful.active_session if session
                       else app.managed_stateful.active_match)
            if active is not current or active.retired or source.generation != epoch:
                raise RecordingOpenConflict()
            worker = owner.worker
            if worker is None:
                # Another app process can replace the run before touching the archive.
                locks.callback(release_local_lease, acquire_local_lease(progress.root))
            elif worker.active is not active or worker.progress.path != progress.path:
                raise RecordingOpenConflict()
            require_origin(app, origin, entry=entry)
            yield

    return publication
