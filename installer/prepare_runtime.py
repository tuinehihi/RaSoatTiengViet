# Chu?n b? Python nh?ng v? c?c th? vi?n m? h?nh cho b? c?i Windows x64.
"""Run with the project's Windows x64 venv to stage the offline model worker."""

import argparse
from hashlib import file_digest
from importlib.metadata import distribution
import os
from pathlib import Path
import shutil
from zipfile import ZipFile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


# Sao ch?p c?c th? vi?n c?n d?ng v? truy v?t c?c ph? thu?c tr?c ti?p ho?c gi?n ti?p.
def copy_packages(runtime):
    pending = ["torch", "transformers", "sentencepiece", "optimum-onnx", "onnxruntime"]
    copied = set()
    site_packages = runtime / "Lib" / "site-packages"
    while pending:
        name = canonicalize_name(pending.pop())
        if name in copied:
            continue
        package = distribution(name)
        for requirement in map(Requirement, package.requires or ()):
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                pending.append(requirement.name)
        for entry in package.files or ():
            if ".." in entry.parts or "__pycache__" in entry.parts:
                continue
            if entry.suffix in {".pyc", ".lib", ".pdb"} or entry.parts[:2] in {
                ("torch", "include"), ("torch", "share"), ("torch", "test"),
            }:
                continue
            source = package.locate_file(entry)
            if source.is_file():
                destination = site_packages / entry
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
        copied.add(name)
    print("Worker dependencies:", ", ".join(sorted(copied)), flush=True)


# X?c minh g?i Python nh?ng, gi?i n?n v? b? sung th? vi?n c?n thi?t.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--embed-zip", type=Path, required=True)
    args = parser.parse_args()
    runtime = args.destination.resolve()
    runtime.mkdir(parents=True, exist_ok=True)
    # X?c minh SHA-256 c?a g?i t?i v? tr??c khi gi?i n?n.
    with args.embed_zip.open("rb") as source:
        digest = file_digest(source, "sha256").hexdigest()
    if digest != "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38":
        raise RuntimeError("Unexpected SHA-256 for the CPython 3.13.17 x64 embeddable archive.")
    with ZipFile(args.embed_zip) as archive:
        archive.extractall(runtime)
    # Ch? ra v? tr? th? vi?n cho tr?nh th?ng d?ch Python nh?ng.
    (runtime / "python313._pth").write_text(
        "\n".join([".", "python313.zip", r"Lib\site-packages", "import site", ""]), encoding="utf-8",
    )
    copy_packages(runtime)
    # Ch?p DLL Visual C++ cho m?i tr??ng nh?ng.
    redist = Path(os.environ["WINDIR"]) / "System32"
    for name in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
                 "msvcp140_codecvt_ids.dll", "vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll"):
        source = redist / name
        if source.is_file():
            shutil.copy2(source, runtime / name)


if __name__ == "__main__":
    main()
