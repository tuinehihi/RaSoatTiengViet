"""File extraction and compatibility imports for document sources."""
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree
from zipfile import ZipFile
from documents.document_types import APP_DIR, Part, Document, paragraphs
from word_com.word_mapping import clean, word_span, word_bounds, WordTextIndex, relocate_word_target
from word_com.word_access import (jump_to_word, read_live_word, word_file_locations, word_issue_locations,
                         read_legacy_word, read_only_word, navigate_word_range, caret_token,
                         active_word_document, visible_word_document, word_range_information)
from word_com.word_runtime import log_error

def read_docx(path):
    """Extract Word XML as a fallback when COM is unavailable."""
    with ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    root = ElementTree.fromstring(xml)
    match = re.match(r"\{([^}]+)\}", root.tag)
    if not match:
        raise ValueError("Không nhận diện được nội dung Word trong tệp.")
    ns = "{" + match[1] + "}"
    body = root.find(ns + "body")
    if body is None:
        raise ValueError("Tệp Word không có phần nội dung chính.")

    def walk(node, blocks):
        tag = node.tag.removeprefix(ns)
        if tag in {"del", "moveFrom", "txbxContent", "drawing", "pict"}:
            return
        if blocks and tag == "p":
            yield clean("".join(walk(node, False)))
        elif not blocks and tag == "t":
            yield node.text or ""
        elif not blocks and tag in {"tab", "br", "cr"}:
            yield " "
        else:
            for child in node:
                yield from walk(child, blocks)

    parts = tuple(
        Part(f"Đoạn {number}", text, paragraph=number)
        for number, text in enumerate(walk(body, True), 1) if text
    )
    return Document(path.name, str(path), parts)


def find_tesseract():
    portable = APP_DIR / "models" / "tesseract"
    if (portable / "tesseract.exe").is_file() and (portable / "tessdata" / "vie.traineddata").is_file():
        return str(portable / "tesseract.exe")
    candidates = [
        shutil.which("tesseract"),
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR/tesseract.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(candidate)
    raise RuntimeError("Cần tesseract.exe và tessdata/vie.traineddata trong models/tesseract hoặc trong bản cài hệ thống.")


def ocr_page(pdf, index, tesseract):
    page = pdf[index]
    bitmap = None
    image = None
    try:
        bitmap = page.render(scale=2.8)
        image = bitmap.to_pil()
        with tempfile.TemporaryDirectory(prefix="rasoat-ocr-") as directory:
            image_path = Path(directory) / "trang.png"
            image.save(image_path)
            command = [tesseract, str(image_path), "stdout", "-l", "vie"]
            tessdata = Path(tesseract).parent / "tessdata"
            if (tessdata / "vie.traineddata").is_file():
                command.extend(["--tessdata-dir", str(tessdata)])
            result = subprocess.run(
                command, capture_output=True, timeout=120, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        if result.returncode:
            raise RuntimeError("Tesseract không đọc được trang. Hãy kiểm tra gói ngôn ngữ vie.")
        return result.stdout.decode("utf-8", errors="replace")
    finally:
        if image is not None:
            image.close()
        if bitmap is not None:
            bitmap.close()
        page.close()


def read_pdf(path, use_ocr=False):
    """Extract text and optionally OCR image-only PDF pages."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("Thiếu pypdf. Hãy chạy bằng MoUngDung.py.") from exc
    parts, skipped, recognized = [], [], []
    ocr_pdf = tesseract = None
    ocr_warning = None
    try:
        with path.open("rb") as stream:
            reader = PdfReader(stream)
            if reader.is_encrypted and not reader.decrypt(""):
                raise ValueError("PDF được bảo vệ bằng mật khẩu. Hãy nạp bản có thể mở trực tiếp.")
            for number, page in enumerate(reader.pages, 1):
                text = page.extract_text() or ""
                if sum(letter.isalpha() for letter in text) < 8:
                    if use_ocr and ocr_warning is None:
                        try:
                            if ocr_pdf is None:
                                import pypdfium2
                                tesseract = find_tesseract()
                                ocr_pdf = pypdfium2.PdfDocument(path)
                            ocr_text = ocr_page(ocr_pdf, number - 1, tesseract)
                            if any(letter.isalpha() for letter in ocr_text):
                                text = ocr_text
                                recognized.append(str(number))
                        except (ImportError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                            ocr_warning = "OCR chưa hoàn tất. " + str(exc)
                    if not any(letter.isalpha() for letter in text):
                        skipped.append(str(number))
                        continue
                parts.extend(pdf_parts(text, number))
    finally:
        if ocr_pdf is not None:
            ocr_pdf.close()
    notes = []
    if skipped:
        notes.append("Trang không đọc được chữ: " + ", ".join(skipped) + ". Có thể là trang trống hoặc ảnh quét.")
    if recognized:
        notes.append("Trang dùng OCR: " + ", ".join(recognized) + ". Đối chiếu lại ảnh gốc khi cần.")
    if ocr_warning:
        notes.append(ocr_warning)
    return Document(path.name, str(path), tuple(parts), tuple(notes))


def pdf_parts(text, page):
    """Giữ dòng trích xuất của từng khối, kể cả khi một câu đi qua nhiều dòng."""
    blocks, lines, offset = [], [], 0
    for number, raw in enumerate(text.splitlines() + [""], 1):
        if line := clean(raw):
            offset += bool(lines)
            lines.append((offset, number, line))
            offset += len(line)
        elif lines:
            paragraph = len(blocks) + 1
            blocks.append(Part(f"Trang {page} · Đoạn {paragraph}",
                               " ".join(text for _, _, text in lines), paragraph=paragraph,
                               page=page, lines=tuple((start, index) for start, index, _ in lines)))
            lines, offset = [], 0
    return blocks


def read_file(path, use_ocr=False):
    """Dispatch source extraction by extension."""
    path = Path(path).resolve()
    suffix = path.suffix.lower()
    if suffix in {".docx", ".docm", ".doc"}:
        # Use the same text source for scanning and navigation whenever possible.
        try:
            return read_legacy_word(path)
        except Exception as exc:
            log_error('WORD_FILE_COM_READ_FAILED', exc)
            if suffix == '.doc':
                raise
            document = read_docx(path)
            return replace(document, notes=document.notes + ('Đọc XML dự phòng; vị trí Word cần xác minh theo ngữ cảnh.',))
    if suffix == ".pdf":
        return read_pdf(path, use_ocr)
    raise ValueError("Chọn tệp DOCX, DOCM, DOC hoặc PDF.")
