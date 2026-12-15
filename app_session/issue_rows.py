"""Build UI rows and resolve validated issue offsets."""
from collections import defaultdict
from checker.engine import added_word_spans, correction_preview
from word_com.word_mapping import verified_offset

def make_row(part, edit, layout):
    """Prepare the issue preview and location metadata."""
    excerpt = part.text
    offset = issue_anchor(part, edit)
    page, line = layout.get((part, edit), (part.page, None))
    if part.lines:
        line = next((number for start, number in reversed(part.lines) if start <= offset), None)
    display = f"Trang {page or '—'} · Đoạn {part.paragraph or '—'} · Dòng {line or '—'}"
    if part.filename:
        display = f"{part.filename} · {display}"
    evidence = {"semantic": "Đã kiểm định ngữ nghĩa", "semantic_window": "Đã kiểm định trên câu và ngữ cảnh gần", "rule": "Quy tắc xác định",
                "structural": "Kiểm tra cấu trúc", "unverified": "Chưa kiểm định ngữ cảnh"}.get(edit.evidence, "")
    reason = f"[{evidence}] {edit.reason}" if evidence else edit.reason
    return {
        "location": part.location, "position": display, "anchor": offset,
        "paragraph": part.paragraph, "filepath": part.filepath,
        "can_navigate": bool(part.paragraph and offset >= 0 and part.page is None), "kind": edit.kind, "original": edit.original,
        "suggestion": edit.suggestion, "reason": reason, "evidence": edit.evidence,
        "confidence_rank": {"semantic": 4, "semantic_window": 3, "rule": 2, "structural": 1, "unverified": 0}.get(edit.evidence, 0), "excerpt": excerpt,
        "preview": correction_preview(excerpt, edit), "start": edit.start,
    }


def issue_key(location, kind, original, suggestion, excerpt, anchor):
    return location, kind, original, suggestion, excerpt, anchor


def issue_anchor(part, edit):
    """Translate a verified segment offset into a paragraph offset."""
    start = verified_offset(part.text, edit.original, edit.start)
    return part.offset + start if start is not None else -1


def model_issue_key(part, edit):
    return issue_key(part.location, edit.kind, edit.original, edit.suggestion, part.text, issue_anchor(part, edit))


def position_targets(document, rows):
    """Build full-paragraph targets for batched layout lookup."""
    expected = {(part.filepath, part.paragraph, part.location): part.text for part in document.parts}
    targets = defaultdict(dict)
    for part, edit in rows:
        start = issue_anchor(part, edit)
        original = edit.original
        if start < 0:
            continue
        if edit.kind == "thua_tu":
            removed = added_word_spans(edit.suggestion, original)
            if len(removed) == 1:
                left, right = removed[0]
                start, original = start + left, original[left:right]
        if part.paragraph and start >= 0:
            excerpt = expected.get((part.filepath, part.paragraph, part.location))
            if excerpt is not None:
                targets[part.filepath][part, edit] = part.paragraph, start, original, excerpt
    return targets


def row_key(row):
    return issue_key(row["location"], row["kind"], row["original"], row["suggestion"], row["excerpt"], row["anchor"])


