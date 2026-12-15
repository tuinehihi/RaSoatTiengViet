"""Bounded prefetch for independent local inference and downstream review."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from language.grammar_checks import LOG


def batches(pending, count, budget=1350):
    """Build bounded batches in priority order."""
    batch, size = [], 0
    for text in pending:
        if batch and (len(batch) >= count or size+len(text) > budget):
            yield batch
            batch, size = [], 0
        batch.append(text)
        size += len(text)
    if batch:
        yield batch


def prefetch(groups, detect, cancelled, enabled=True):
    """One producer, one pending batch; never run two requests on one model."""
    if not enabled:
        for group in groups:
            if cancelled.is_set():
                return
            yield group, detect(group)
        return
    iterator = iter(groups)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='Detect') as pool:
        group = next(iterator, None)
        future = pool.submit(detect, group) if group and not cancelled.is_set() else None
        try:
            while future is not None and not cancelled.is_set():
                result = future.result()
                if cancelled.is_set():
                    return
                current = group
                group = next(iterator, None)
                future = pool.submit(detect, group) if group else None
                yield current, result
        finally:
            if future is not None:
                future.cancel()


class ScanStats:
    """Privacy-safe timing and work counters, not model confidence."""
    def __init__(self, model, total, cached):
        self.model, self.total, self.cached = model, total, cached
        self.start = monotonic()
        self.detect_seconds = self.review_seconds = 0.0
        self.reviewed = self.reused = 0

    def finish(self, cancelled):
        LOG.info('SCAN_METRICS model=%s segments=%d cache_hits=%d review_new=%d review_reused=%d detect_s=%.3f review_s=%.3f wall_s=%.3f cancelled=%s',
                 self.model, self.total, self.cached, self.reviewed, self.reused,
                 self.detect_seconds, self.review_seconds, monotonic()-self.start, cancelled)
