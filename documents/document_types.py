"""Shared immutable document and paragraph snapshots."""
from dataclasses import dataclass, field
from word_com.word_mapping import clean
# Giữ tên APP_DIR cho các module cũ / Re-export for existing imports.
from common.paths import APP_DIR

@dataclass(frozen=True)
class Part:
    location: str
    text: str
    paragraph: int | None = None
    offset: int = 0
    page: int | None = None
    lines: tuple[tuple[int, int], ...] = ()
    filename: str | None = None
    filepath: str | None = None


@dataclass(frozen=True)
class Document:
    name: str
    identity: str
    parts: tuple[Part, ...]
    notes: tuple[str, ...] = ()
    caret_token: tuple[str, int] | None = field(default=None, compare=False)
    word_text: str | None = None
    word_sources: tuple[tuple[str, str], ...] = ()


def paragraphs(text):
    """Split main-story text into normalized paragraphs without renumbering blanks."""
    return tuple(
        Part(f"Đoạn {number}", normalized, paragraph=number)
        for number, line in enumerate(text.split("\r"), 1)
        if (normalized := clean(line.replace("\x07", " ")))
    )




