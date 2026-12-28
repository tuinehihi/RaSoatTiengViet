"""Quy tắc chạy không cần mô hình: cặp lỗi thường gặp và cách trình bày.
Model-free checks: common misspelling pairs and text layout.
"""
from collections import defaultdict
from functools import lru_cache
import json
import re

from common.paths import RESOURCE_DIR
from language.grammar_checks import LOG
from language.language_quality import edit_identity
from language.vietnamese_words import LEXICON

LAYOUT = "trinh_bay"
# Viết tắt thường đứng trước dấu chấm / Abbreviations commonly followed by a period.
ABBREVIATIONS = frozenset("tr ths pgs gs ts tp tt tx nxb sđt đc bs ks ncs cn vv ng q p kg km cm mm".split())
# Từ 4 dấu cách trở lên thường là căn chỉnh cố ý / Four or more spaces are usually deliberate alignment.
_SPACE_RUN = re.compile(r"(?<!\S)(\S+)[ \u00a0]{2,3}(?=([^\W_]\S*))")
_PUNCTUATION = re.compile(r"(\w+|[)\]”%])( ?)([,;:!?])(?![,;:!?.])( ?)(?=(\w*))")
_PERIOD_GAP = re.compile(r"(\w+|[)\]”]) \.(?=\s|$)")
_PERIOD_JOIN = re.compile(r"(\w+)\.(?=(\w+))")
_OPENING = re.compile(r"[(\[] (?=(\w+))")
_CLOSING = re.compile(r"(\w+|[.…”]) (?=([)\]]))")
_REPEATED = re.compile(r"(?<=\w)([,;:!?])\1+(?!\w)")
_CAPITAL = re.compile(r"(\w+)[.!?] (?=(\w+))")


@lru_cache(maxsize=1)
def _rules():
    """Đọc cặp lỗi và từ ghép lân cận / Load misspelling pairs and neighbouring compounds."""
    try:
        data = json.loads((RESOURCE_DIR / "data" / "vietnamese_rules.json").read_text(encoding="utf-8"))
        pairs = {tuple(wrong.casefold().split()): (right, level) for wrong, right, level in data["pairs"]}
        compounds = {tuple(phrase.split()) for phrase in data["neighbours"]}
    except (OSError, ValueError, KeyError, TypeError):
        LOG.warning("TEXT_RULES_UNAVAILABLE")
        return {}, frozenset(), 0
    compounds |= {phrase[i:i + 2] for phrase in LEXICON for i in range(len(phrase) - 1)}
    return pairs, frozenset(compounds), max(map(len, pairs), default=0)


def _match_case(original, suggestion):
    if len(original) > 1 and original.isupper():
        return suggestion.upper()
    return suggestion[0].upper() + suggestion[1:] if original[0].isupper() else suggestion


def dictionary_edits(text, edit_type, level):
    """Tìm cặp lỗi, bỏ qua khi một nửa cụm thuộc từ ghép bên cạnh ("công văn ban hành").
    Find misspelling pairs, skipping phrases that straddle two neighbouring compounds."""
    pairs, compounds, longest = _rules()
    tokens = list(re.finditer(r"\w+", text))
    words = [token.group().casefold() for token in tokens]
    joined = [text[a.end():b.start()].isspace() for a, b in zip(tokens, tokens[1:])] + [False]
    i = 0
    while i < len(tokens):
        for n in range(min(longest, len(tokens) - i), 0, -1):
            found = pairs.get(tuple(words[i:i + n]))
            if found is None or not all(joined[i:i + n - 1]):
                continue
            end = i + n
            before = i and joined[i - 1] and (words[i - 1], words[i]) in compounds
            after = joined[end - 1] and (words[end - 1], words[end]) in compounds
            start, stop = tokens[i].start(), tokens[end - 1].end()
            if found[1] == level and not before and not after and not _in_address(text, start, stop):
                original = text[start:stop]
                yield edit_type("chinh_ta", original, _match_case(original, found[0]),
                                "Cặp lỗi thường gặp trong từ điển.", start, "rule" if level == "sure" else "")
            i = end - 1
            break
        i += 1


def _in_address(text, start, end):
    """Vị trí nằm trong địa chỉ web, email hoặc đường dẫn / Inside a URL, e-mail or file path."""
    left = max(text.rfind(c, 0, start) for c in " \t\n") + 1
    token = re.match(r"\S*", text[left:]).group()
    if left + len(token) < end:
        token = text[left:end]
    return any(mark in token.casefold() for mark in ("://", "www.", "@", "\\"))


def _abbreviation(word):
    return len(word) == 1 or word.casefold() in ABBREVIATIONS or word.isupper() or any(c.isdigit() for c in word)


def layout_edits(text, edit_type):
    """Gộp các lỗi dùng chung một từ để áp dụng được cùng lúc ("( mới )").
    Join edits sharing a word so that they can be applied together."""
    groups = []
    for edit in sorted(_layout_matches(text, edit_type), key=lambda e: e.start):
        end = edit.start + len(edit.original)
        if groups and edit.start < groups[-1][0]:
            groups[-1][0] = max(groups[-1][0], end)
            groups[-1][1].append(edit)
        else:
            groups.append([end, [edit]])
    for end, edits in groups:
        if len(edits) == 1:
            yield edits[0]
            continue
        start = edits[0].start
        fixed = text[start:end]
        for _, at, old, new in sorted(map(edit_identity, edits), key=lambda e: -e[1]):
            fixed = fixed[:at - start] + new + fixed[at - start + len(old):]
        reasons = " ".join(dict.fromkeys(edit.reason for edit in edits))
        yield edit_type(LAYOUT, text[start:end], fixed, reasons, start, "rule")


def _layout_matches(text, edit_type):
    """Dấu câu, khoảng trắng quanh dấu câu và viết hoa đầu câu / Punctuation, spacing and sentence case."""
    def edit(start, original, suggestion, reason):
        # Dấu gạch dưới: tên mã hoặc ô trống biểu mẫu / Underscore: code names or form blanks.
        if "_" not in original and not _in_address(text, start, start + len(original)):
            yield edit_type(LAYOUT, original, suggestion, reason, start, "rule")

    for m in _PUNCTUATION.finditer(text):
        word, gap, mark, after, tail = m.groups()
        # Tỷ lệ "1 : 500" viết cách là hợp lệ / A spaced ratio is valid.
        if mark == ":" and gap and word.isdigit() and tail[:1].isdigit():
            continue
        missing = not after and tail[:1].isalpha()
        if missing:
            yield from edit(m.start(), word + gap + mark + tail, word + mark + " " + tail,
                            "Dấu cách phải đặt sau dấu câu, không đặt trước." if gap else "Thiếu dấu cách sau dấu câu.")
        elif gap:
            yield from edit(m.start(), word + gap + mark, word + mark, "Thừa dấu cách trước dấu câu.")
    for m in _PERIOD_GAP.finditer(text):
        yield from edit(m.start(), m.group(), m[1] + ".", "Thừa dấu cách trước dấu chấm.")
    for m in _PERIOD_JOIN.finditer(text):
        if m[1][-1].islower() and m[2][0].isupper() and not _abbreviation(m[1]):
            yield from edit(m.start(), m.group() + m[2], m.group() + " " + m[2], "Thiếu dấu cách sau dấu chấm.")
    for m in _OPENING.finditer(text):
        yield from edit(m.start(), m.group() + m[1], m.group()[0] + m[1], "Thừa dấu cách sau dấu mở ngoặc.")
    for m in _CLOSING.finditer(text):
        yield from edit(m.start(), m.group() + m[2], m[1] + m[2], "Thừa dấu cách trước dấu đóng ngoặc.")
    for m in _REPEATED.finditer(text):
        yield from edit(m.start(), m.group(), m[1], "Dấu câu bị lặp.")
    for m in _CAPITAL.finditer(text):
        if m[2][0].islower() and not _abbreviation(m[1]) and text[:m.start()][-1:] != ".":
            yield from edit(m.end(), m[2], m[2][0].upper() + m[2][1:], "Chữ đầu câu cần viết hoa.")


def spacing_edits(raw, text, edit_type):
    """Tìm 2-3 dấu cách liền nhau trong văn bản Word gốc; `text` đã gộp khoảng trắng nên hai vế giống nhau.
    Find doubled spaces in raw Word text; `text` is already collapsed, so both sides look identical."""
    from word_com.word_mapping import normalize_with_map, width
    if "  " not in raw.replace("\u00a0", " "):
        return
    normalized, spans = normalize_with_map(raw)
    if normalized != text:
        return
    starts = {span[0]: i for i, span in enumerate(spans)}
    for m in _SPACE_RUN.finditer(raw):
        start = starts.get(width(raw[:m.start()]))
        stop = starts.get(width(raw[:m.start(2)]))
        if start is None or stop is None:
            continue
        shown = text[start:stop] + re.match(r"\S*", text[stop:]).group()
        yield edit_type(LAYOUT, shown, shown, "Có nhiều dấu cách liền nhau, chỉ cần một.", start, "rule")


@lru_cache(maxsize=4096)
def _paragraph_edits(text, raw, edit_type, dictionary, layout):
    edits = list(dictionary_edits(text, edit_type, "sure")) if dictionary else []
    if layout:
        edits += layout_edits(text, edit_type)
        edits += spacing_edits(raw, text, edit_type) if raw else ()
    return tuple(edits)


def rule_rows(document, edit_type, dictionary, layout):
    """Quét cả tài liệu; PDF bỏ kiểm trình bày vì khoảng trắng do trích xuất tạo ra.
    Scan the document; PDFs skip layout checks because extraction invents spacing."""
    if not dictionary and not layout:
        return []
    raw_text = {path: text.split("\r") for path, text in document.word_sources}
    if document.word_text is not None:
        raw_text[None] = document.word_text.split("\r")
    rows = []
    for part in document.parts:
        lines = raw_text.get(part.filepath, ())
        raw = lines[part.paragraph - 1] if part.paragraph and part.paragraph <= len(lines) else ""
        rows += [(part, edit) for edit in
                 _paragraph_edits(part.text, raw, edit_type, dictionary, layout and part.page is None)]
    return rows


def merge_rules(model_rows, rows):
    """Gộp với kết quả mô hình: trùng tác dụng thì giữ dòng quy tắc, mâu thuẫn thì nhường mô hình.
    Merge with model rows: keep the rule when both agree, yield to the model when they conflict."""
    paragraphs = defaultdict(list)
    for index, (part, edit) in enumerate(model_rows):
        start = part.offset + (edit.start or 0)
        paragraphs[part.filepath, part.location, part.paragraph].append((start, start + len(edit.original), edit, index))
    replaced, added = set(), []
    for part, rule in rows:
        begin = part.offset + rule.start
        end = begin + len(rule.original)
        near = [item for item in paragraphs[part.filepath, part.location, part.paragraph]
                if item[0] < end and begin < item[1]]
        if rule.kind == LAYOUT:
            # Mô hình cũng có thể sửa viết hoa / The model may already fix the same capital.
            if any(item[:2] == (begin, end) and item[2].suggestion == rule.suggestion for item in near):
                continue
        elif near:
            if any(a < begin or b > end or edit.kind != rule.kind for a, b, edit, _ in near):
                continue
            merged = rule.original
            for a, b, edit, _ in sorted(near, key=lambda item: -item[0]):
                merged = merged[:a - begin] + edit.suggestion + merged[b - begin:]
            if merged != rule.suggestion:
                continue
            replaced.update(item[3] for item in near)
        added.append((part, rule))
    return [row for index, row in enumerate(model_rows) if index not in replaced] + added
