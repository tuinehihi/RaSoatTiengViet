"""Supported files and local storage for confirmed spelling corrections."""

from collections import defaultdict
from contextlib import closing
from dataclasses import replace
from difflib import SequenceMatcher
from pathlib import Path
import re
import sqlite3

from documents.sources import Document, clean, read_file


SUPPORTED = {".docx", ".docm", ".doc", ".pdf"}
# Bản sao thể thức do chương trình tạo, bỏ qua khi quét thư mục / Copies made by the formatting fixer.
FIXED_COPY = re.compile(r"_hieuchinh(_\d+)?$", re.IGNORECASE)


class FileSelection:
    def __init__(self, paths=(), folder=None):
        self.paths = tuple(dict.fromkeys(Path(path).resolve() for path in paths))
        self.folder = Path(folder).resolve() if folder else None

    @property
    def name(self):
        if self.folder:
            return self.folder.name or str(self.folder)
        return self.paths[0].name if len(self.paths) == 1 else f"{len(self.paths)} tệp đã chọn"

    def entries(self):
        candidates = self.folder.rglob("*") if self.folder else self.paths
        return sorted(
            (path for path in candidates if path.suffix.lower() in SUPPORTED
             and not path.name.startswith("~$") and (not self.folder or path.is_file() and not FIXED_COPY.search(path.stem))),
            key=lambda path: str(path).casefold(),
        )

    def read(self, ocr, cache):
        """Cache extraction and retain per-file Word snapshots."""
        entries = self.entries()
        parts, notes, word_sources = [], [], []
        qualified = self.folder or len(self.paths) > 1
        labels = defaultdict(int)
        for path in entries:
            labels[path.name.casefold()] += 1
        for stale in cache.keys() - set(entries):
            del cache[stale]
        for path in entries:
            label = str(path.relative_to(self.folder)) if self.folder else path.name
            if not self.folder and labels[path.name.casefold()] > 1:
                label = str(path)
            try:
                stamp = stamp_of(path), ocr
                if path not in cache or cache[path][0] != stamp:
                    source = read_file(path, ocr)
                    if stamp_of(path) != stamp[0]:
                        raise RuntimeError("Tệp đang thay đổi, sẽ đọc lại.")
                    cache[path] = stamp, source
                source = cache[path][1]
            except Exception as exc:
                notes.append(f"{label} · {exc}")
                continue
            if source.word_text is not None:
                word_sources.append((str(path), source.word_text))
            parts.extend(replace(part, location=f"{label} · {part.location}" if qualified else part.location,
                                 filename=label if qualified else None,
                                 filepath=str(path) if path.suffix.lower() != ".pdf" else None)
                         for part in source.parts)
            notes.extend(f"{label} · {note}" if qualified else note for note in source.notes)
        if not entries:
            notes.append("Không tìm thấy tệp Word hoặc PDF được hỗ trợ.")
        name = f"{self.name} · {len(entries)} tệp" if self.folder else self.name
        identity = str(self.folder) if self.folder else "\n".join(map(str, self.paths))
        return Document(name, identity, tuple(parts), tuple(notes), word_sources=tuple(word_sources))


def stamp_of(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


class Corrections:
    def __init__(self, path):
        self.path = path

    def entries(self):
        if not self.path.exists():
            return ()
        with closing(sqlite3.connect(self.path, timeout=1)) as database:
            if not database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='corrections'").fetchone():
                return ()
            return tuple(database.execute("SELECT original, replacement FROM corrections ORDER BY original"))

    def accepted(self):
        if not self.path.exists():
            return ()
        with closing(sqlite3.connect(self.path, timeout=1)) as database:
            if not database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accepted'").fetchone():
                return ()
            return tuple(row[0] for row in database.execute("SELECT term FROM accepted ORDER BY term"))

    def accept(self, term):
        with closing(sqlite3.connect(self.path, timeout=1)) as database, database:
            database.execute("CREATE TABLE IF NOT EXISTS accepted (term TEXT PRIMARY KEY)")
            database.execute("INSERT OR IGNORE INTO accepted VALUES (?)", (term,))

    def save(self, pairs):
        if not pairs:
            return
        with closing(sqlite3.connect(self.path, timeout=1)) as database, database:
            database.execute(
                "CREATE TABLE IF NOT EXISTS corrections (original TEXT, replacement TEXT, "
                "PRIMARY KEY (original, replacement))"
            )
            database.executemany("INSERT OR IGNORE INTO corrections VALUES (?, ?)", sorted(pairs))

    def change(self, table, old, new):
        """Sửa hoặc xóa một mục, đối chiếu khóa cũ trong cùng giao dịch."""
        statements = {
            "accepted": ("DELETE FROM accepted WHERE term = ?", "INSERT INTO accepted VALUES (?)", 1),
            "corrections": ("DELETE FROM corrections WHERE original = ? AND replacement = ?",
                            "INSERT INTO corrections VALUES (?, ?)", 2),
        }
        if not isinstance(table, str) or table not in statements or not self.path.exists():
            return False
        delete, insert, size = statements[table]
        if not isinstance(old, list) or len(old) != size or not all(isinstance(s, str) for s in old):
            return False
        if new is not None:
            if not isinstance(new, list) or len(new) != size or not all(isinstance(s, str) for s in new):
                return False
            new = [clean(s) for s in new]
            if not all(new) or size == 2 and new[0] == new[1]:
                return False
        try:
            with closing(sqlite3.connect(self.path, timeout=1)) as database, database:
                if not database.execute(delete, old).rowcount:
                    return False
                if new is not None:
                    database.execute(insert, new)
        except (sqlite3.IntegrityError, sqlite3.OperationalError):
            return False
        return True


def correction_candidate(part, edit):
    if edit.kind != "chinh_ta" or len(edit.original) > 100 or len(edit.suggestion) > 100:
        return None
    start = edit.start
    if start is None:
        if part.text.count(edit.original) != 1:
            return None
        start = part.text.index(edit.original)
    left, right = part.text[:start], part.text[start + len(edit.original):]
    left = " ".join(left.split()[-3:]) + (" " if left.endswith(" ") else "")
    right = (" " if right.startswith(" ") else "") + " ".join(right.split()[:3])
    return part.location, left, edit.original, edit.suggestion, right


def match_corrections(document, candidates, confirmed):
    """Check whether a tracked spelling correction was applied."""
    text_by_location = defaultdict(list)
    for part in document.parts:
        text_by_location[part.location].append(part.text)
    matches = set()
    for candidate in candidates:
        location, left, old, new, right = candidate
        texts = text_by_location[location]
        has_old = any(contains(text, left + old + right) for text in texts)
        has_new = any(contains(text, left + new + right) for text in texts)
        if (has_new, has_old) == (confirmed, not confirmed):
            matches.add(candidate)
    return matches


def contains(text, phrase):
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) is not None


def accepted_original(excerpt, original, start=None):
    if start is None and excerpt.count(original) == 1:
        start = excerpt.index(original)
    if start is not None:
        end = start + len(original)
        for match in re.finditer(r"[^\W_]+(?:[./_-][^\W_]+)+", excerpt):
            if match.start() <= start and end <= match.end():
                return match.group()
    return original


def is_accepted_issue(excerpt, original, suggestion, kind, terms, start=None):
    if not terms:
        return False
    if original in terms or (kind == "chinh_ta" and accepted_original(excerpt, original, start) in terms):
        return True
    if kind != "chinh_ta":
        return False
    if start is not None:
        end = start + len(original)
        if any(left.start() <= start and end <= left.end()
               for term in terms if term in excerpt
               for left in re.finditer(r"(?<!\w)" + re.escape(term) + r"(?!\w)", excerpt)):
            return True
    ranges = [
        match.span() for term in terms if term in original
        for match in re.finditer(r"(?<!\w)" + re.escape(term) + r"(?!\w)", original)
    ]
    if not ranges:
        return False
    edits = SequenceMatcher(a=original, b=suggestion, autojunk=False).get_opcodes()
    return all(
        any(left <= start and end <= right and (start != end or left < start < right)
            for left, right in ranges)
        for operation, start, end, _, _ in edits if operation != "equal"
    )
