"""Serialize Word COM operations and keep privacy-safe diagnostic logs."""
from concurrent.futures import Future
from functools import wraps
from logging.handlers import RotatingFileHandler
from queue import PriorityQueue, Empty
from itertools import count
from time import monotonic
from threading import Lock, Thread, current_thread
import logging

LOG = logging.getLogger('word_navigation')
LOG.setLevel(logging.INFO)
LOG.propagate = False
if not LOG.handlers:
    try:
        from common.paths import APP_DIR
        folder = APP_DIR / 'logs'
        folder.mkdir(exist_ok=True)
        handler = RotatingFileHandler(folder / 'word_navigation.log', maxBytes=2_000_000, backupCount=3, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s | %(levelname)s | %(threadName)s | %(message)s'))
        LOG.addHandler(handler)
    except OSError:
        LOG.addHandler(logging.NullHandler())


def log_error(code, exc):
    # Do not write source text, document paths or COM exception descriptions.
    LOG.warning('%s type=%s hresult=%s', code, type(exc).__name__, getattr(exc, 'hresult', None))


class WordWorker:
    """One STA thread owns all COM calls; no COM objects leave this thread."""
    def __init__(self):
        self.queue = PriorityQueue()
        self.sequence = count()
        self.lock = Lock()
        self.thread = None

    def run(self):
        # Initialize the apartment once; individual calls may nest CoInitializeEx.
        pythoncom = None
        try:
            import pythoncom
            pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        except Exception as exc:
            log_error('STA_INIT', exc)
        while True:
            # Pump STA messages between requests, including when idle.
            try:
                if pythoncom is not None:
                    pythoncom.PumpWaitingMessages()
            except Exception as exc:
                log_error("STA_PUMP", exc)
            try:
                _, _, func, args, kwargs, future = self.queue.get(timeout=0.05)
            except Empty:
                continue
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(func(*args, **kwargs))
                except BaseException as exc:
                    future.set_exception(exc)

    def call(self, func, args, kwargs, priority):
        if current_thread() is self.thread:
            return func(*args, **kwargs)
        with self.lock:
            if self.thread is None:
                self.thread = Thread(target=self.run, name='WordCOM-STA', daemon=True)
                self.thread.start()
        future = Future()
        self.queue.put((priority, next(self.sequence), func, args, kwargs, future))
        return future.result()


WORKER = WordWorker()


def serialized_word(func=None, *, priority=10):
    def decorate(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            return WORKER.call(fn, args, kwargs, priority)
        return wrapper
    return decorate(func) if func else decorate
