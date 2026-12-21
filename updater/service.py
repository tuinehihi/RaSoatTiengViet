"""Luồng cập nhật cho giao diện / Update workflow driven by the UI.

Các pha / Phases: idle → checking → latest | available | error
                  available → downloading → applying (ứng dụng đóng, script thay tệp / app closes, script swaps files).
"""
from pathlib import Path
import json
import os
import shutil
import subprocess
import threading
import time

from common.paths import APP_DIR, FROZEN, RESOURCE_DIR
from updater import github
from updater.manifest import INSTALLED_NAME, is_newer, load_manifest, pending, read_installed, removals, write_installed
from updater.version import APP_VERSION, EXE_NAME

SCRIPT_NAME = "apply_update.ps1"
# DETACHED_PROCESS can make Windows PowerShell exit before it reads the script.
_NO_WINDOW = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
# Phần bắt buộc của bản này và phần đã bỏ, để nhắc khi cài chưa đủ (không cần mạng).
# Parts this version needs and parts it retired, for an offline reminder after a partial update.
REQUIRED = ("tools/llama.cpp/llama-server.exe", "models/nrl-spell-onnx/config.json", "models/gguf")
RETIRED = ("models/bartpho", "models/vit5-vi-correction-VLSP2026-UNETI")


def local_notice(app_dir):
    """Nhắc khi thiếu phần cần hoặc còn phần thừa / Remind when parts are missing or retired ones remain."""
    app_dir = Path(app_dir)
    missing = [path for path in REQUIRED if not (app_dir / path).exists()
               or (app_dir / path).is_dir() and not any((app_dir / path).glob("*.gguf"))]
    retired = [path for path in RETIRED if (app_dir / path).exists()]
    if missing or retired:
        return "Bản cài chưa đầy đủ thành phần. Bấm Kiểm tra để tải phần còn thiếu và xóa phần không dùng."
    return ""


def size_text(size):
    # Hiển thị dung lượng dễ đọc / Human-readable size.
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class Updater:
    def __init__(self, app_dir=APP_DIR, frozen=FROZEN, client=github, launcher=subprocess.Popen):
        self._app_dir = Path(app_dir)
        self._frozen = frozen
        self._client = client
        self._launch = launcher
        self._lock = threading.Lock()
        self._plan = None
        notice = local_notice(self._app_dir) if frozen else ""
        self._state = {"phase": "idle", "message": notice, "current": APP_VERSION, "latest": "",
                       "notes": "", "total": 0, "done": 0}

    @property
    def installed_path(self):
        return self._app_dir / INSTALLED_NAME

    def state(self):
        with self._lock:
            return dict(self._state)

    def _set(self, **values):
        with self._lock:
            self._state.update(values)

    # --- Kiểm tra / Check -------------------------------------------------
    def check(self, wait=False, automatic=False):
        with self._lock:
            phase = self._state["phase"]
            if phase in ("checking", "downloading", "applying") or (automatic and phase == "available"):
                return False
            previous = dict(self._state) if automatic else None
            self._state.update(phase="checking", message="Đang kiểm tra bản mới…", done=0, total=0)
        worker = threading.Thread(target=self._check, args=(previous,), daemon=True)
        worker.start()
        if wait:
            worker.join()
        return True

    def _check(self, previous=None):
        try:
            release = self._client.latest_release()
            data = self._client.fetch_manifest(release)
            version, components = load_manifest(data)
            installed = read_installed(self.installed_path, APP_VERSION)
            # A manual EXE patch can leave an older app entry in components.json.
            installed["app"] = APP_VERSION
            todo = pending(components, installed)
            # Thư mục đã bỏ mà máy vẫn còn / Retired folders still on disk.
            gone = [target for target in removals(data) if (self._app_dir / target).exists()]
        except Exception as exc:
            if previous is not None:
                self._set(**previous)
                return
            # 404: kho chưa có Release nào / 404: the repository has no release yet.
            if getattr(exc, "code", None) == 404:
                self._set(phase="latest", message=f"Chưa có bản phát hành nào; đang dùng {APP_VERSION}.")
            else:
                self._set(phase="error", message=f"Không kiểm tra được bản mới: {exc}")
            return
        if not todo and not gone:
            self._plan = None
            self._set(phase="latest", latest=version, message=f"Đang dùng bản mới nhất ({APP_VERSION}).")
            return
        self._plan = (version, todo, gone)
        total = sum(item.size for item in todo)
        names = ", ".join(item.name for item in todo)
        work = [f"cần tải {size_text(total)} ({names})"] if todo else []
        if gone:
            work.append(f"xóa {len(gone)} thư mục không dùng ({', '.join(gone)})")
        # Cùng phiên bản nhưng thiếu/thừa thành phần / Same version, components still to fix.
        head = f"Có bản {version}" if is_newer(version, APP_VERSION) else f"Bản {version} cần bổ sung"
        self._set(phase="available", latest=version, newer=is_newer(version, APP_VERSION),
                  total=total, notes=str(release.get("body") or "")[:2000],
                  message=f"{head}: {'; '.join(work)}.")

    # --- Tải và áp dụng / Download and apply ------------------------------
    def start(self, on_ready, wait=False):
        if self.state()["phase"] != "available" or not self._plan:
            return False
        if not self._frozen:
            self._set(message="Chỉ cập nhật được bản đã cài đặt (EXE), không phải khi chạy từ mã nguồn.")
            return False
        self._set(phase="downloading", done=0, message="Đang tải bản cập nhật…")
        worker = threading.Thread(target=self._download, args=(on_ready,), daemon=True)
        worker.start()
        if wait:
            worker.join()
        return True

    def _download(self, on_ready):
        version, todo, gone = self._plan
        folder = self._app_dir / "updates" / version
        folder.mkdir(parents=True, exist_ok=True)  # cả khi chỉ xóa / also when only removing
        finished = 0
        steps = []
        try:
            for item in todo:
                def progress(done, base=finished):
                    self._set(done=base + done)
                path = self._client.download(item, folder, progress)
                finished += item.size
                steps.append({"name": item.name, "kind": item.kind, "since": item.since,
                              "source": str(path), "target": str(self._app_dir / Path(item.target))})
            plan = self._write_plan(folder, steps, [str(self._app_dir / Path(target)) for target in gone])
            self._set(phase="applying", done=finished, message="Đang khởi động trình cập nhật…")
            ready = folder / "updater.ready"
            ready.unlink(missing_ok=True)
            process = self._launch(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                 "-File", str(folder / SCRIPT_NAME), "-PlanPath", str(plan)],
                creationflags=_NO_WINDOW, close_fds=True,
                env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            # A successful Popen alone does not mean PowerShell ran the script.
            deadline = time.monotonic() + 30
            while not ready.is_file():
                if process.poll() is not None:
                    raise RuntimeError("Trình cập nhật đã thoát trước khi sẵn sàng. Hãy thử lại.")
                if time.monotonic() >= deadline:
                    process.kill()
                    process.wait()
                    raise TimeoutError("Trình cập nhật không phản hồi. Hãy thử lại.")
                time.sleep(0.1)
        except Exception as exc:
            self._set(phase="error", message=f"Chưa cập nhật được: {exc}")
            return
        on_ready()

    def _write_plan(self, folder, steps, remove=()):
        # Ghi mốc phiên bản trước khi thay tệp / Record the baseline before files change.
        installed = read_installed(self.installed_path, APP_VERSION)
        write_installed(self.installed_path, installed)
        # Chép script ra ngoài _MEIPASS vì thư mục đó mất khi EXE thoát.
        # Copy the script out of _MEIPASS, which is removed when the EXE exits.
        shutil.copyfile(RESOURCE_DIR / "updater" / SCRIPT_NAME, folder / SCRIPT_NAME)
        plan = folder / "plan.json"
        plan.write_text(json.dumps({
            "pid": os.getpid(), "ready": str(folder / "updater.ready"),
            "app_dir": str(self._app_dir), "exe": EXE_NAME,
            "installed": str(self.installed_path), "cleanup": str(folder),
            "log": str(self._app_dir / "logs" / "update.log"), "steps": steps, "remove": list(remove),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return plan
