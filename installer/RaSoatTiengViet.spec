# C?u h?nh PyInstaller ?? ??ng g?i b?n EXE Windows.
from pathlib import Path

# X?c ??nh th? m?c m? ngu?n v? bi?u t??ng.
# Spec nằm trong installer/, gốc dự án ở thư mục cha / Spec lives in installer/; project root is its parent.
root = Path(SPECPATH).parent
icon = root / "assets" / "RaSoatTiengViet.ico"
# Worker chạy bằng Python ngoài nên cần mã nguồn .py thật / The worker runs under an external Python, so ship real .py files.
worker_files = ["ai/__init__.py", "ai/spelling_worker.py", "checker/__init__.py", "checker/runtime_options.py",
                "checker/model_batching.py", "language/__init__.py", "language/vietnamese_words.py",
                "common/__init__.py", "common/paths.py"]
preview_package = Path("rust/correction-preview-rs/python/correction_preview_rs")
preview_native = root / preview_package / "_native.pyd"
preview_binaries = []
preview_data = []
if preview_native.is_file():
    preview_binaries.append((str(preview_native), str(preview_package)))
    preview_data.append((str(root / preview_package / "__init__.py"), str(preview_package)))
# Ph?n t?ch th? vi?n v? gom t?i nguy?n giao di?n c?ng m? ch?y m? h?nh.
analysis = Analysis(
    [str(root / "app.py")],
    pathex=[str(root)],
    binaries=preview_binaries,
    datas=[(str(root / "ui" / name), "ui") for name in
           ("index.html", "styles.css", "ui.js", "updater.css", "updater.js", "format.css", "format.js", "logo.png")] + [
           *[(str(path), "rules") for path in sorted((root / "rules").glob("*.json"))],
           (str(icon), "assets"), (str(root / "data"), "data"),
           *[(str(root / name), str(Path(name).parent)) for name in worker_files],
           (str(root / "updater" / "apply_update.ps1"), "updater"),
           *preview_data],
    hiddenimports=["webview.platforms.winforms", "webview.platforms.edgechromium"],
    excludes=[],
    noarchive=False,
)
# T?o kho m?-?un Python t? k?t qu? ph?n t?ch.
archive = PYZ(analysis.pure)
# ??ng g?i ?ng d?ng giao di?n th?nh m?t t?p EXE.
exe = EXE(
    archive, analysis.scripts, analysis.binaries, analysis.datas, [],
    name="RaSoatTiengViet",
    icon=str(icon),
    console=False,
    upx=False,
)
