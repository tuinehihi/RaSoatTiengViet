"""Coalesce layout requests and keep Word COM off the AI publishing path."""
from time import monotonic
from language.grammar_checks import LOG
from app_session.issue_rows import position_targets
from word_com.word_runtime import log_error


def queue_layout(session, document, cancelled, rows):
    """Called under session.wake; keep one pending job for the active snapshot."""
    if cancelled.is_set():
        return
    # Reserve each row once per snapshot, including unavailable layout results.
    pending = [row for row in rows if row not in session.layout_requested and row[0].paragraph
               and row[0].page is None]
    if not pending:
        return
    session.layout_requested.update(pending)
    current = session.layout_pending
    if current is not None and current[1] is cancelled:
        pending = current[2] + pending
    session.layout_pending = document, cancelled, pending
    session.wake.notify_all()


def layout_loop(session):
    """One consumer; Word COM calls are still serialized by the V4 STA worker."""
    from documents.sources import word_issue_locations, word_file_locations
    while True:
        with session.wake:
            while session.layout_pending is None:
                session.wake.wait()
            document, cancelled, rows = session.layout_pending
            session.layout_pending = None
            if cancelled.is_set():
                continue
            session.layout_inflight = cancelled
        started = monotonic()
        positions = {}
        stale = False
        try:
            targets = position_targets(document, rows)
            if document.word_text is not None:
                items = list(targets.get(None, {}).items())
                # Return the COM thread to pending edits between small batches.
                batch_size = 2
                for begin in range(0, len(items), batch_size):
                    if cancelled.is_set():
                        break
                    batch = word_issue_locations(document.identity, document.word_text,
                                                 dict(items[begin:begin+batch_size]), repaginate=begin == 0)
                    if batch is None:
                        # An edit may finish before the watcher reads the new snapshot.
                        stale = True
                        break
                    positions.update(batch)
            else:
                snapshots = dict(document.word_sources)
                for path, selected in targets.items():
                    if cancelled.is_set():
                        break
                    if path:
                        try:
                            positions.update(word_file_locations(path, selected, cancelled, snapshots.get(path)))
                        except Exception as exc:
                            log_error('FILE_LAYOUT_FAILED',exc)
        except Exception as exc:
            log_error('LAYOUT_PIPELINE_FAILED',exc)
        LOG.info('LAYOUT_METRICS requested=%s resolved=%s elapsed_s=%.3f cancelled=%s',
                 len(rows),len(positions),monotonic()-started,cancelled.is_set())
        with session.wake:
            if session.layout_inflight is cancelled:
                session.layout_inflight = None
            # A stale result must never alter a new document or model generation.
            if cancelled.is_set() or session.cancel_ai is not cancelled or session.doc != document:
                continue
            if stale:
                session.changed()
                continue
            # Expire provisional coordinates if Word could not confirm them.
            expired = session.layout.keys() & (set(rows) - positions.keys())
            for row in expired:
                del session.layout[row]
            session.layout.update(positions)
            if positions or expired:
                session.refresh_context(document)
            session.changed()
