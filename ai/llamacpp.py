"""Chạy mô hình GGUF bằng llama.cpp thay cho Ollama / Serve GGUF models with llama.cpp instead of Ollama.

Tên mô hình dạng "llamacpp:<tên tệp>" được chuyển từ yêu cầu kiểu Ollama /api/generate
sang llama-server /v1/chat/completions, nên phần rà soát không cần đổi.
Model names "llamacpp:<file stem>" translate Ollama-style /api/generate payloads to
llama-server /v1/chat/completions, so the scanning code stays unchanged.

Cấu hình / Configuration:
  RSV_LLAMACPP_SERVER  đường dẫn llama-server.exe (mặc định APP_DIR/tools/llama.cpp/llama-server.exe)
  RSV_LLAMACPP_MODELS  thư mục chứa *.gguf (mặc định APP_DIR/models/gguf)
  RSV_LLAMACPP_ARGS    tham số thêm; có "-ngl" thì bỏ chế độ tự chọn GPU/CPU / extra args; "-ngl" overrides GPU/CPU auto
"""
from pathlib import Path
from threading import BoundedSemaphore, Lock
from urllib.request import ProxyHandler, Request, build_opener
import atexit
import json
import os
import socket
import subprocess
import time

from common.paths import APP_DIR
from checker.runtime_options import options
from language.grammar_checks import LOG

PREFIX = "llamacpp:"
_NO_WINDOW = 0x08000000
_opener = build_opener(ProxyHandler({}))


def server_path():
    return Path(os.environ.get("RSV_LLAMACPP_SERVER") or APP_DIR / "tools" / "llama.cpp" / "llama-server.exe")


def model_files():
    """Các tệp GGUF dùng được, bỏ tệp embedding / Usable GGUF files, embeddings excluded."""
    folder = Path(os.environ.get("RSV_LLAMACPP_MODELS") or APP_DIR / "models" / "gguf")
    if not server_path().is_file() or not folder.is_dir():
        return {}
    return {PREFIX + path.stem: path for path in sorted(folder.glob("*.gguf"))
            if "embed" not in path.stem.lower() and "mmproj" not in path.stem.lower()}


def default_model():
    """Qwen3.5-4B nếu có, không thì GGUF đầu tiên / Qwen3.5-4B if present, else the first GGUF."""
    names = list(model_files())
    return next((name for name in names if "qwen3.5-4b" in name.lower()), names[0] if names else None)


def gpu_available():
    """Có driver NVIDIA và thư viện CUDA cạnh llama-server / NVIDIA driver plus bundled CUDA backend."""
    driver = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvcuda.dll"
    return driver.is_file() and any(server_path().parent.glob("cuda_v*/ggml-cuda.dll"))


def is_llamacpp(model):
    return isinstance(model, str) and model.startswith(PREFIX)


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class LlamaServer:
    """Một tiến trình llama-server cho mô hình đang chọn / One llama-server process for the selected model."""

    def __init__(self):
        self.lock = Lock()
        self.process = None
        self.model = None
        self.port = None
        self.device = None
        self.slots = BoundedSemaphore(1)

    def _call(self, path, payload=None, timeout=10):
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                          headers={"Content-Type": "application/json"})
        with _opener.open(request, timeout=timeout) as response:
            return json.load(response)

    def ensure(self, model):
        # Khởi động hoặc đổi mô hình khi cần / Start or switch the model on demand.
        with self.lock:
            if self.process and self.process.poll() is None and self.model == model:
                return
            self.stop_locked()
            path = model_files().get(model)
            if not path:
                raise RuntimeError(f"Không thấy mô hình llama.cpp {model!r}.")
            extra = os.environ.get("RSV_LLAMACPP_ARGS", "").split()
            # Tự chọn: thử GPU trước, lỗi thì chạy CPU / Adaptive: try GPU first, fall back to CPU.
            if any(arg in extra for arg in ("-ngl", "--gpu-layers", "--n-gpu-layers")):
                attempts = [("custom", [])]
            elif gpu_available():
                # GPU chạy 2 yêu cầu cùng lúc, chung 8192 token / The GPU serves 2 requests sharing the 8192-token context.
                attempts = [("gpu", ["-ngl", "99", "-np", "2", "-kvu"]), ("cpu", ["-ngl", "0"])]
            else:
                attempts = [("cpu", ["-ngl", "0"])]
            for device, layers in attempts:
                try:
                    self._start_locked(model, path, [*layers, *extra], gpu=device != "cpu")
                    LOG.info("LLAMACPP_DEVICE model=%s device=%s", model, device)
                    self.device = device
                    self.slots = BoundedSemaphore(2 if device == "gpu" else 1)
                    return
                except RuntimeError as exc:
                    error = exc
                    LOG.warning("LLAMACPP_START_FAILED device=%s error=%s", device, exc)
            raise error

    def _start_locked(self, model, path, extra, gpu):
        self.port = _free_port()
        self.process = subprocess.Popen(
            [str(server_path()), "-m", str(path), "--host", "127.0.0.1", "--port", str(self.port),
             "-c", "8192", "-t", str(options().cpu_threads), "-np", "1", "--no-webui",
             "--reasoning", "off", "--log-disable", *extra],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
            env=self._env(gpu),
        )
        self.model = model
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.stop_locked()
                raise RuntimeError("llama-server dừng khi nạp mô hình.")
            try:
                if self._call("/health", timeout=2).get("status") == "ok":
                    return
            except OSError:
                pass
            time.sleep(0.5)
        self.stop_locked()
        raise RuntimeError("llama-server nạp mô hình quá lâu.")

    @staticmethod
    def _env(gpu):
        # GPU: chỉ rõ ggml-cuda.dll, vì llama-server không tự dò thư mục con cuda_v*.
        # GPU: point at ggml-cuda.dll; llama-server does not scan the cuda_v* subfolders itself.
        env = {key: value for key, value in os.environ.items() if key != "GGML_BACKEND_PATH"}
        backend = next(iter(sorted(server_path().parent.glob("cuda_v*/ggml-cuda.dll"))), None)
        if gpu and backend:
            env["GGML_BACKEND_PATH"] = str(backend)
            env["PATH"] = os.pathsep.join([str(backend.parent), os.environ.get("PATH", "")])
        return env

    def generate(self, payload, timeout):
        """Nhận payload /api/generate của Ollama, trả dạng Ollama / Ollama-shaped in and out."""
        self.ensure(payload["model"])
        settings = payload.get("options", {})
        request = {
            "messages": [{"role": "system", "content": payload.get("system", "")},
                         {"role": "user", "content": payload["prompt"]}],
            "temperature": settings.get("temperature", 0),
            "max_tokens": settings.get("num_predict", 1024),
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if isinstance(payload.get("format"), dict):
            request["response_format"] = {"type": "json_schema", "json_schema": {"schema": payload["format"]}}
        # Chờ ngoài thời hạn của yêu cầu / Queue outside the request timeout.
        with self.slots:
            answer = self._call("/v1/chat/completions", request, timeout=timeout)
        choice = answer["choices"][0]
        return {"response": choice["message"]["content"], "done": True,
                "done_reason": "length" if choice.get("finish_reason") == "length" else "stop"}

    def stop_locked(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None
        self.model = None

    def close(self):
        with self.lock:
            self.stop_locked()


SERVER = LlamaServer()
atexit.register(SERVER.close)
