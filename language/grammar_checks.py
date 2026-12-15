"""Conservative, source-bound checks for word insertion and deletion."""
import logging
import re
from dataclasses import replace
from logging.handlers import RotatingFileHandler

TOKEN = re.compile(r'\w+|[^\w\s]', re.UNICODE)
WORD = re.compile(r'\w+', re.UNICODE)
CLAUSE = re.compile(r'[;.!?…]+(?=\s|$)')
REDUPLICATION = {'nhà', 'người', 'ngày', 'đêm', 'đời', 'lớp', 'nơi', 'ngành', 'lần', 'dần'}
PROTECTED = {'không', 'chưa', 'chẳng', 'đừng', 'chớ', 'phải', 'cấm', 'chỉ', 'mọi', 'mỗi', 'được'}
POLICY_VERSION = 'grammar-v6.0'
LOG = logging.getLogger('proofreading')
LOG.setLevel(logging.INFO)
LOG.propagate = False
if not LOG.handlers:
    try:
        from common.paths import APP_DIR
        folder = APP_DIR / 'logs'
        folder.mkdir(exist_ok=True)
        handler = RotatingFileHandler(folder / 'proofreading.log', maxBytes=2_000_000,
                                      backupCount=3, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s | %(levelname)s | %(threadName)s | %(message)s'))
        LOG.addHandler(handler)
    except OSError:
        LOG.addHandler(logging.NullHandler())


def reject(code, edit=None):
    # Never log document text or generated text.
    LOG.info('REJECT code=%s kind=%s offset=%s', code,
             getattr(edit, 'kind', '-'), getattr(edit, 'start', None))
    return None


def tokens(text):
    return list(TOKEN.finditer(text))


def single_delta(short, long):
    """Find one contiguous added token run, preserving every other token exactly."""
    a, b = [m.group() for m in tokens(short)], [m.group() for m in tokens(long)]
    n = len(b) - len(a)
    if not 0 < n <= 8:
        return None
    # Prefix/suffix bounds avoid quadratic comparisons for long paragraphs.
    prefix = 0
    while prefix < len(a) and a[prefix] == b[prefix]:
        prefix += 1
    suffix = 0
    while suffix < len(a) and a[-1-suffix] == b[-1-suffix]:
        suffix += 1
    # Prefer the last equivalent deletion for adjacent repeated words.
    for i in range(prefix, len(a)-suffix-1, -1):
        if all(x.isalpha() for x in b[i:i+n]):
            return i, i+n
    return None


def changed_spans(short, long):
    """Exact spans of the inserted tokens, including punctuation-safe alignment."""
    delta = single_delta(short, long)
    if not delta:
        return ()
    a, b = delta
    matches = tokens(long)
    return ((matches[a].start(), matches[b-1].end()),)


def word_values(text):
    return [m.group().casefold() for m in WORD.finditer(text)]


def duplicate_insertion(before, inserted, after):
    """Reject new tandem repetitions or copied adjacent context, ignoring punctuation."""
    left, add, right = map(word_values, (before, inserted, after))
    left, right = left[-48:], right[:48]
    if not add:
        return True
    # A model may copy the next phrase into a short, incomplete anchor.
    if left[-len(add):] == add or right[:len(add)] == add:
        return True
    for n in range(2, len(add)+1):
        if add[:n] == right[:n] or add[-n:] == left[-n:]:
            return True
    # Detect new adjacent repeated blocks that touch the inserted run.
    merged = left + add + right
    old = left + right
    lo, hi = len(left), len(left)+len(add)
    for size in range(1, min(12, len(merged)//2)+1):
        for i in range(max(0, lo-2*size+1), min(hi, len(merged)-2*size+1)):
            block = merged[i:i+size]
            if block != merged[i+size:i+2*size]:
                continue
            def count(seq):
                return sum(seq[j:j+2*size] == block+block for j in range(len(seq)-2*size+1))
            if count(merged) > count(old):
                return True
    return False


def validate_grammar(text, edit):
    """Validate the actual post-edit text, not just the model's quoted fragment."""
    start = edit.start
    if (type(start) is not int or start < 0 or not edit.original or not edit.suggestion
            or text[start:start+len(edit.original)] != edit.original):
        return reject('SOURCE_SPAN', edit)
    end = start + len(edit.original)
    if ((start and text[start-1].isalnum() and edit.original[0].isalnum()) or
            (end < len(text) and text[end].isalnum() and edit.original[-1].isalnum())):
        return reject('PARTIAL_WORD', edit)
    if edit.kind == 'thieu_tu':
        spans = changed_spans(edit.original, edit.suggestion)
    elif edit.kind == 'thua_tu':
        spans = changed_spans(edit.suggestion, edit.original)
    else:
        return edit
    if not spans:
        return reject('NOT_PURE_WORD_EDIT', edit)
    a, b = spans[0]
    long = edit.suggestion if edit.kind == 'thieu_tu' else edit.original
    changed = long[a:b]
    short = edit.original if edit.kind == 'thieu_tu' else edit.suggestion
    # Only the changed run and its separating space may be removed.
    restorations = [long[:a]+long[b:]]
    if a and long[a-1].isspace():
        restorations.append(long[:a-1]+long[b:])
    if b < len(long) and long[b].isspace():
        restorations.append(long[:a]+long[b+1:])
    if short not in restorations:
        return reject('PUNCTUATION_OR_SPACING_CHANGED', edit)
    if edit.kind == "thua_tu" and changed.casefold() in REDUPLICATION:
        return reject("POSSIBLE_REDUPLICATION", edit)
    if set(word_values(changed)) & PROTECTED:
        return reject('PROTECTED_MEANING', edit)
    if edit.kind == 'thieu_tu':
        if duplicate_insertion(text[:start]+long[:a], changed, long[b:]+text[end:]):
            return reject('DUPLICATED_CONTEXT', edit)
    # Check the complete replacement, including whitespace at the boundaries.
    updated = text[:start] + edit.suggestion + text[end:]
    short, long = (text, updated) if edit.kind == 'thieu_tu' else (updated, text)
    if not single_delta(short, long):
        return reject('FULL_TEXT_DELTA', edit)
    return edit


def expand_insertion(text, edit):
    """Show an intact clause around an insertion, never invent source text."""
    if edit.kind != 'thieu_tu':
        return edit
    start, end = edit.start, edit.start + len(edit.original)
    lo, hi = 0, len(text)
    for boundary in CLAUSE.finditer(text):
        if boundary.end() <= start:
            lo = boundary.end()
        elif boundary.start() >= end:
            hi = boundary.start()
            break
    while lo < start and text[lo].isspace():
        lo += 1
    while hi > end and text[hi-1].isspace():
        hi -= 1
    # Keep a complete clause; suppress very long anchors rather than cut a phrase.
    if hi-lo > 420:
        return reject('ANCHOR_TOO_LONG', edit)
    return replace(edit, original=text[lo:hi], suggestion=text[lo:start]+edit.suggestion+text[end:hi], start=lo)


MISSING_RULES = ((r'\bmột những\b', 'một trong những'),
                 (r'\bthành lập chức kinh tế\b', 'thành lập tổ chức kinh tế'),
                 (r'\btheo đúng cầu của\b', 'theo đúng yêu cầu của'),
                 (r'\bchịu nhiệm trước\b', 'chịu trách nhiệm trước'),
                 (r'\bchấp hành nghiêm quy của\b', 'chấp hành nghiêm quy định của'))

def conservative_accept(text, edit):
    """Offline fallback: accept only narrowly defined, context-supported patterns."""
    if not validate_grammar(text, edit):
        return False
    if edit.kind == 'thua_tu':
        # Only an immediate repeated word/phrase, without punctuation between copies.
        short, long = edit.suggestion, edit.original
        a, b = changed_spans(short, long)[0]
        repeated = long[a:b]
        left, right = long[:a], long[b:]
        return bool(re.search(r'(?<!\w)'+re.escape(repeated)+r'\s+$', left, re.I)
                    or re.match(r'^\s+'+re.escape(repeated)+r'(?!\w)', right, re.I))
    corrected = text[:edit.start]+edit.suggestion+text[edit.start+len(edit.original):]
    for pattern, replacement in MISSING_RULES:
        for match in re.finditer(pattern, text, re.I):
            if text[:match.start()]+replacement+text[match.end():] == corrected:
                return True
    return False


def paragraph_edit(part, parent, edit):
    """Revalidate with the full paragraph, preserving segment-local coordinates."""
    if edit.start is None or parent[part.offset:part.offset+len(part.text)] != part.text:
        return reject('PARENT_MISMATCH', edit)
    absolute = replace(edit, start=part.offset+edit.start)
    if not validate_grammar(parent, absolute):
        return None
    if edit.kind == 'thieu_tu':
        expanded = expand_insertion(parent, absolute)
        if expanded is None or expanded.start < part.offset or (
                expanded.start+len(expanded.original) > part.offset+len(part.text)):
            return reject('ANCHOR_CLIPPED', absolute)
    return absolute


def context_hints(parts, parents):
    """Use neighboring source text only when the segment's context is unambiguous."""
    groups = {}
    for part in parts:
        parent = parents.get((part.filepath, part.location, part.paragraph), '')
        start, end = part.offset, part.offset+len(part.text)
        pair = (parent[max(0, start-240):start], parent[end:end+240])
        groups.setdefault(part.text, set()).add(pair)
    return {text: next(iter(pairs)) if len(pairs) == 1 else ('', '')
            for text, pairs in groups.items()}
