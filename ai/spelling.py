"""Run installed spelling models outside the WebView2 process."""

import ctypes
from contextlib import suppress
import json
import os
from queue import Empty, Queue
import subprocess
import sys
from threading import Lock, Thread, Timer
from time import monotonic
from language.grammar_checks import LOG
from checker.runtime_options import options


BARTPHO_MODEL = "bartpho"
SPELL_MODELS = {
    "protonx": ("ProtonX TC v1.4", "protonx-tc-v1.4"),
    # ViT5 sửa chính tả ONNX INT8 của NRL / NRL ViT5 spell model (ONNX INT8).
    "nrl": ("NRL ViT5 ONNX INT8", "nrl-spell-onnx"),
    "nom": ("Nôm ONNX INT8", "nom-onnx"),
    BARTPHO_MODEL: ("BARTpho tiếng Việt", "bartpho"),
    "ollama": ("Ollama", None),
}
# Thứ tự mặc định và dự phòng / Default model first, then fallbacks in order.
FALLBACK_ORDER = ("protonx", "nrl", "nom")
VIT5_MODEL = "vit5"
VIT5_LABEL = "ViT5 Correction VLSP2026"
LOCAL_MODELS = {**SPELL_MODELS, VIT5_MODEL: (VIT5_LABEL, "vit5-vi-correction-VLSP2026-UNETI")}
_spawn_lock = Lock()
MODEL_IDLE_SECONDS = options().idle_seconds


class LocalCorrector:
    def __init__(self, app_dir, worker):
        self.app_dir = app_dir
        self.worker = worker
        self.last_limits = {}
        self.last_device = None
        self.process = None
        self.replies = None
        self.lock = Lock()
        self.idle_timer = None
        self.idle_deadline = None
        self.release_requested = False

    def close(self):
        with self.lock:
            self.close_locked()

    def close_locked(self):
        if self.idle_timer is not None:
            self.idle_timer.cancel()
            self.idle_timer = None
        self.idle_deadline = None
        process, self.process = self.process, None
        self.replies = None
        if process is not None:
            with suppress(OSError, subprocess.TimeoutExpired):
                if process.poll() is None:
                    process.kill()
                process.stdin.close()
                process.wait(timeout=5)

    def release(self):
        """Nhả RAM sau lô hiện tại khi người dùng dừng rà."""
        with self.lock:
            if self.idle_deadline is not None:
                self.close_locked()
            else:
                self.release_requested = True

    def schedule_idle_check(self, delay):
        def expire():
            with self.lock:
                if self.idle_timer is not timer:
                    return
                self.idle_timer = None
                if self.idle_deadline is not None:
                    remaining = self.idle_deadline - monotonic()
                    if remaining > 0:
                        self.schedule_idle_check(remaining)
                    else:
                        self.close_locked()

        timer = Timer(delay, expire)
        timer.daemon = True
        self.idle_timer = timer
        timer.start()

    def start(self):
        python = self.app_dir / "runtime" / "python.exe"
        if not python.is_file():
            python = self.app_dir / ".venv" / "Scripts" / "python.exe"
        if not python.is_file():
            raise RuntimeError("Thiếu môi trường chạy mô hình cục bộ. Hãy dùng bộ cài hoặc xem Hướng dẫn.")
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
        with _spawn_lock:
            if getattr(sys, "frozen", False):
                set_dll_dir = ctypes.windll.kernel32.SetDllDirectoryW
                set_dll_dir(None)
            try:
                process = subprocess.Popen(
                    [str(python), "-I", "-B", "-u", "-X", "utf8", str(self.worker)],
                    cwd=self.app_dir, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, encoding="utf-8", env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            finally:
                if getattr(sys, "frozen", False):
                    set_dll_dir(sys._MEIPASS)
        self.process = process
        self.replies = replies = Queue()

        def read_replies():
            with process.stdout:
                for line in process.stdout:
                    replies.put(line)
            replies.put(None)

        Thread(target=read_replies, daemon=True).start()

    def correct(self, model, texts, cancelled):
        self.last_limits = {}
        label, folder = LOCAL_MODELS[model]
        path = self.app_dir / "models" / folder
        if not (path / "config.json").is_file():
            raise RuntimeError(f"Không tìm thấy {label} trong models/{folder}.")
        try:
            with self.lock:
                if cancelled.is_set():
                    return None
                if self.process is None or self.process.poll() is not None:
                    self.close_locked()
                    self.start()
                self.idle_deadline = None
                self.release_requested = False
                self.process.stdin.write(json.dumps([model, str(path), texts], ensure_ascii=False) + "\n")
                self.process.stdin.flush()
                replies = self.replies
            deadline = monotonic() + 120
            while monotonic() < deadline:
                try:
                    line = replies.get(timeout=0.2)
                except Empty:
                    continue
                if line is None:
                    raise RuntimeError("Tiến trình mô hình đã thoát.")
                reply = json.loads(line)
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                with self.lock:
                    if self.replies is replies:
                        if self.release_requested:
                            self.close_locked()
                        else:
                            self.idle_deadline = monotonic() + MODEL_IDLE_SECONDS
                            if self.idle_timer is None:
                                self.schedule_idle_check(MODEL_IDLE_SECONDS)
                device = reply.get("device")
                if device in ("cpu", "cuda") and device != self.last_device:
                    LOG.info("MODEL_DEVICE model=%s device=%s", model, device)
                    self.last_device = device
                # The worker sends counts only; no source content enters the log.
                limits = reply.get("limits", {})
                if isinstance(limits, dict):
                    counts = [limits.get(key, 0) for key in ("input_limit", "output_limit")]
                    if all(type(value) is int and value >= 0 for value in counts):
                        self.last_limits = dict(zip(("input_limit", "output_limit"), counts))
                    if any(self.last_limits.values()):
                        LOG.warning("MODEL_TOKEN_LIMIT model=%s input_skipped=%s output_skipped=%s", model, *counts)
                return reply["texts"]
            raise RuntimeError("Mô hình chưa phản hồi sau 120 giây.")
        except (OSError, ValueError, RuntimeError) as exc:
            self.close()
            if cancelled.is_set():
                return None
            raise RuntimeError(f"{label} gặp lỗi. {exc}") from exc


class ParallelCorrector:
    """Chia câu cho nhiều tiến trình mô hình chạy song song (thử nghiệm, RSV_SCAN_PARALLEL).
    Split sentences across several model processes running in parallel (experimental, RSV_SCAN_PARALLEL)."""

    def __init__(self, app_dir, worker, count):
        self.workers = [LocalCorrector(app_dir, worker) for _ in range(count)]
        self.last_limits = {}

    def correct(self, model, texts, cancelled):
        from concurrent.futures import ThreadPoolExecutor

        if len(texts) < 2:
            result = self.workers[0].correct(model, texts, cancelled)
            self.last_limits = self.workers[0].last_limits
            return result
        # Chia xen kẽ theo độ dài để các tiến trình xong cùng lúc / Deal by length so workers finish together.
        count = min(len(self.workers), len(texts))
        order = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
        shares = [order[start::count] for start in range(count)]
        chunks = [[texts[i] for i in share] for share in shares]
        with ThreadPoolExecutor(len(chunks)) as pool:
            parts = list(pool.map(lambda pair: pair[0].correct(model, pair[1], cancelled),
                                  zip(self.workers, chunks)))
        self.last_limits = {key: sum(worker.last_limits.get(key, 0) for worker in self.workers[:len(chunks)])
                            for key in ("input_limit", "output_limit")}
        if any(part is None for part in parts):
            return None
        merged = dict(pair for share, part in zip(shares, parts) for pair in zip(share, part, strict=True))
        return [merged[i] for i in range(len(texts))]

    def release(self):
        for worker in self.workers:
            worker.release()

    def close(self):
        for worker in self.workers:
            worker.close()


def installed(app_dir, model):
    """Mô hình cục bộ đã có tệp chưa / Whether a local model's files are present."""
    folder = LOCAL_MODELS.get(model, (None, None))[1]
    return bool(folder) and (app_dir / "models" / folder / "config.json").is_file()


def default_spell_model(app_dir):
    """Mô hình đầu tiên có sẵn theo thứ tự dự phòng / First installed model in fallback order."""
    return next((model for model in FALLBACK_ORDER if installed(app_dir, model)), "ollama")


class FallbackCorrector:
    """Lỗi thì chuyển sang mô hình dự phòng kế tiếp (ProtonX → NRL → Nôm).
    On failure switch to the next fallback model (ProtonX → NRL → Nôm)."""

    def __init__(self, app_dir, inner):
        self.app_dir = app_dir
        self.inner = inner
        self.failed = set()  # mô hình đã lỗi trong phiên / models that failed this session
        self.active = None

    @property
    def last_limits(self):
        return self.inner.last_limits

    def chain(self, model):
        rest = [name for name in FALLBACK_ORDER if name != model]
        return [model, *rest] if model in FALLBACK_ORDER else [model]

    def correct(self, model, texts, cancelled):
        candidates = [name for name in self.chain(model) if name not in self.failed]
        error = None
        for name in candidates or [model]:
            if name != model and not installed(self.app_dir, name):
                continue
            try:
                result = self.inner.correct(name, texts, cancelled)
                self.active = name
                return result
            except RuntimeError as exc:
                if cancelled.is_set():
                    return None
                LOG.warning("SPELL_FALLBACK model=%s error=%s", name, type(exc).__name__)
                self.failed.add(name)
                error = exc
        raise error or RuntimeError("Không có mô hình chính tả nào dùng được.")

    def release(self):
        self.inner.release()

    def close(self):
        self.inner.close()


def make_corrector(app_dir, worker):
    """Song song theo RSV_SCAN_PARALLEL (mặc định 2), có dự phòng mô hình.
    Parallel per RSV_SCAN_PARALLEL (default 2), with model fallback."""
    count = options().scan_parallel
    inner = ParallelCorrector(app_dir, worker, count) if count > 1 else LocalCorrector(app_dir, worker)
    return FallbackCorrector(app_dir, inner)
