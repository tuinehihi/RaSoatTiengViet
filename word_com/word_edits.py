"""Apply only reviewed, non-overlapping edits to verified Word ranges."""
from collections import defaultdict
import re
from unicodedata import normalize

from word_com.word_access import source_document, same_identity, word_com
from word_com.word_com_ranges import content_text, range_text, resolve_com_range
from word_com.word_mapping import WordTextIndex, normalize_with_map, width
from word_com.word_runtime import serialized_word, log_error


def edit_groups(document, rows, applied, files):
    """Translate original anchors through earlier unsaved changes in file mode."""
    parts = {(p.filepath, p.paragraph, p.location): p.text for p in document.parts}
    history = defaultdict(list)
    for row in applied:
        history[row["filepath"], row["paragraph"], row["location"]].append(row)
    groups = defaultdict(list)
    for row in rows:
        path, number, location = key = row["filepath"], row["paragraph"], row["location"]
        text = parts.get(key)
        start, old, new = row["anchor"], row["original"], row["suggestion"]
        if (not row["can_navigate"] or not number or (files and not path) or not text
                or not old or (old == new and row["kind"] != "trinh_bay") or start < 0 or text[start:start+len(old)] != old
                or any(ord(c) < 32 for c in new)):
            continue
        offset = start
        for previous in sorted(history[key], key=lambda r: -r["anchor"]):
            a = previous["anchor"]
            b = a + len(previous["original"])
            if a < start + len(old) and start < b:
                break
            text = text[:a] + previous["suggestion"] + text[b:]
            if b <= start:
                offset += len(previous["suggestion"]) - (b-a)
        else:
            groups[path if files else document.identity].append(
                ((number, offset, old, text), new, row["issue_id"]))
    return groups


def _replacement_span(raw, old, new):
    """Map a normalized change back to UTF-16 without rewriting retained breaks."""
    if old == new:
        # Hai vế giống nhau nghĩa là chỉ bỏ dấu cách thừa / Equal sides mean: drop the extra spaces only.
        run = re.search(r"[ \u00a0]{2,}", raw)
        if run is None or normalize_with_map(raw)[0] != old:
            return None
        start = width(raw[:run.start()])
        return start, start + width(run.group()), " "
    if normalize("NFC", raw) == old:
        return 0, width(raw), new
    # Only accept spacing differences, never tabs, fields or structural marks.
    if any(c == '\u00ad' or (c.isspace() and c not in ' \v\u00a0\u202f') or
           (ord(c) < 32 and c != '\v') for c in raw):
        return None
    text, spans = normalize_with_map(raw)
    if text != old or not spans:
        return None
    left = 0
    while left < min(len(old), len(new)) and old[left] == new[left]:
        left += 1
    right, stop = len(old), len(new)
    while right > left and stop > left and old[right-1] == new[stop-1]:
        right -= 1
        stop -= 1
    # A composed character can share a raw span with its neighbour.
    for i in (left, right):
        if 0 < i < len(spans) and spans[i-1][1] != spans[i][0]:
            return None
    start = spans[left-1][1] if left else 0
    end = spans[right-1][1] if right else 0
    return start, end, new[left:stop]


def replace_ranges(doc, edits, valid, completed):
    if doc.ReadOnly or int(doc.ProtectionType) != -1:
        return "Tài liệu chỉ đọc hoặc được bảo vệ."
    snapshot = content_text(doc)
    index = WordTextIndex(snapshot, int(doc.Content.Start))
    # Work backwards so edits cannot shift any earlier range.
    limit = None
    pending = []
    for target, new, issue_id in sorted(edits, key=lambda e: e[0][:2], reverse=True):
        paragraph, offset, old, _ = target
        if limit and (paragraph, offset + len(old)) > limit:
            continue
        if not valid():
            break
        rng = resolve_com_range(doc, index, target)
        if rng is None:
            continue
        raw = range_text(rng)
        if rng.End-rng.Start != width(raw) or rng.Fields.Count or rng.InlineShapes.Count:
            continue
        change = _replacement_span(raw, old, new)
        if change is None:
            continue
        pending.append((rng, raw, change, issue_id))
        limit = paragraph, offset
    if content_text(doc) != snapshot:
        return "Văn bản đã thay đổi. Hãy rà lại."
    for rng, raw, (start, end, new), issue_id in pending:
        if not valid() or range_text(rng) != raw:
            break
        dest = rng if start == 0 and end == width(raw) else doc.Range(rng.Start + start, rng.Start + end)
        dest.Text = new
        completed.add(issue_id)
    return ""


@serialized_word(priority=0)
def apply_groups(groups, files, valid):
    completed = set()
    warning = ""
    for identity, edits in groups.items():
        if not valid():
            break
        try:
            with word_com() as client:
                doc = source_document(client, identity, files)
                if doc is None or not same_identity(str(doc.FullName), identity):
                    warning = "Không tìm thấy tài liệu Word."
                    continue
                warning = replace_ranges(doc, edits, valid, completed) or warning
                doc = None
        except Exception as exc:
            log_error("WORD_APPLY_FAILED", exc)
            warning = "Không sửa được trong Word. Hãy kiểm tra tài liệu và thử lại."
    return completed, warning
