"""Chạy mô hình GGUF bằng llama.cpp thay cho Ollama / Serve GGUF models with llama.cpp instead of Ollama.

Tên mô hình dạng "llamacpp:<tên tệp>" được chuyển từ yêu cầu kiểu Ollama /api/generate
sang llama-server /v1/chat/completions, nên phần rà soát không cần đổi.
Model names "llamacpp:<file stem>" translate Ollama-style /api/generate payloads to
llama-server /v1/chat/completions, so the scanning code stays unchanged.

Cấu hình / Configuration:
  RSV_LLAMACPP_SERVER  đường dẫn llama-server.exe (mặc định APP_DIR/tools/llama.cpp/llama-server.exe)
  RSV_LLAMACPP_MODELS  thư mục chứa *.gguf (mặc định APP_DIR/models/gguf)
  RSV_LLAMACPP_ARGS    tham số thêm, ví dụ "-ngl 99" để dùng GPU / extra args, e.g. "-ngl 99" for GPU
"""
from pathlib import Path
from threading import Lock
from urllib.request import ProxyHandler, Request, build_opener
import atexit
import json
import os
import socket
import subprocess
import time

from common.paths import APP_DIR
from checker.runtime_options import options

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
            self.port = _free_port()
            self.process = subprocess.Popen(
                [str(server_path()), "-m", str(path), "--host", "127.0.0.1", "--port", str(self.port),
                 "-c", "8192", "-t", str(options().cpu_threads), "-np", "1", "--no-webui",
                 "--reasoning", "off", "--log-disable", *os.environ.get("RSV_LLAMACPP_ARGS", "").split()],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                env=self._env(),
            )
            self.model = model
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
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
    def _env():
        # Thư mục CUDA cạnh llama-server (bố cục Ollama) để nạp được GPU / CUDA folders beside llama-server (Ollama layout).
        folder = server_path().parent
        extra = [str(path) for path in sorted(folder.glob("cuda_v*")) if path.is_dir()]
        return {**os.environ, "PATH": os.pathsep.join([*extra, os.environ.get("PATH", "")])}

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
