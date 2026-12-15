# Kh?i ??ng ?ng d?ng t? m? ngu?n v? chu?n b? m?i tr??ng Python tr?n Windows.
"""Prepare the Windows environment and open Rà soát tiếng Việt."""

import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback


# ???ng d?n ??n m?i tr??ng ?o v? c?c g?i c?i th? vi?n.
# Gốc dự án nằm trên thư mục tools / Project root is the parent of tools/.
APP_DIR = Path(__file__).resolve().parents[1]
ENV_DIR = APP_DIR / ".venv"
PYTHON = ENV_DIR / "Scripts" / "python.exe"
PYTHONW = PYTHON.with_name("pythonw.exe")
REQUIREMENTS = APP_DIR / "requirements.txt"
WHEELS = APP_DIR / "wheels"


# T?m Python 3.13 ?? c?i ?? t?o m?i tr??ng ?o.
def environment_command():
    if sys.version_info[:2] == (3, 13):
        executable = Path(sys.executable)
        console_python = executable.with_name("python.exe")
        return [str(console_python if console_python.is_file() else executable)]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        installed = Path(local) / "Programs" / "Python" / "Python313" / "python.exe"
        if installed.is_file():
            return [str(installed)]
    if launcher := shutil.which("py"):
        return [launcher, "-3.13"]
    raise RuntimeError("Cần Python 3.13 để tạo môi trường cho ứng dụng.")


# Ch?y l?nh thi?t l?p, thu ??u ra v? b?o l?i khi l?nh th?t b?i.
def run_command(arguments, *, check=True):
    result = subprocess.run(
        arguments, cwd=APP_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace",
    )
    if check and result.returncode:
        raise RuntimeError(result.stdout.strip() or f"Lệnh kết thúc với mã {result.returncode}.")
    return result


# T?o m?i tr??ng khi c?n, ki?m tra th? vi?n r?i m? ?ng d?ng b?ng pythonw.
def main():
    if not PYTHON.is_file() or not PYTHONW.is_file():
        print("Đang chuẩn bị môi trường Python…", flush=True)
        run_command([*environment_command(), "-m", "venv", str(ENV_DIR)])

    check_imports = "import win32com.client, pypdf, pypdfium2, PIL, webview"
    if run_command([str(PYTHON), "-B", "-c", check_imports], check=False).returncode:
        print("Đang cài thư viện cho ứng dụng…", flush=True)
        install = [str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check"]
        if WHEELS.is_dir():
            install.extend(("--no-index", "--find-links", str(WHEELS)))
        run_command([*install, "-r", str(REQUIREMENTS)])
        run_command([str(PYTHON), "-B", "-c", check_imports])

    subprocess.Popen(
        [str(PYTHONW), "-B", str(APP_DIR / "app.py")],
        cwd=APP_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


if __name__ == "__main__":
    if sys.stdout is not None:
        sys.stdout.reconfigure(errors="replace")
    try:
        main()
    except (OSError, RuntimeError) as exc:
        log = APP_DIR / "LoiKhoiDong.log"
        try:
            log.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            message = str(exc)
        else:
            message = f"{str(exc).splitlines()[-1]}\n\nChi tiết trong {log.name}."
        ctypes.windll.user32.MessageBoxW(None, message, "Rà soát tiếng Việt", 0x10)
        sys.exit(1)
