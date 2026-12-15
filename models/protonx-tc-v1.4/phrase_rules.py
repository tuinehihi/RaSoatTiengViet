"""Fixed-phrase rules run after the correction model (no retraining).

Forms and tables repeat phrases that can only be written one way: the national motto, province names,
company words, form labels and dates written in words. OCR often drops or swaps their diacritics, and
the model sometimes misses them on uppercase lines. These rules put the right diacritics back.

Safety rules:
- Only diacritics change (tone, hat, horn, đ). Letters change only on long fixed phrases (5+ syllables),
  at most 1 letter per 12, and on phrases marked "letters" in the JSON: one letter added, dropped or
  swapped in one word, the other words already right, and only in a safe context ("name": every word
  capitalized, as in Vịt Nam / Biệt Nam / ViệtNam → Việt Nam; "label": at the start of a line and
  followed by ':' or nothing, as in "H và tên:" → "Họ và tên:"). Case follows the input.
- Phrases marked "label" (họ tên) are changed only in that label position.
- "misreads" lists exact OCR misreadings of a phrase further off than one letter (Vật Nam); they are changed only in the
  phrase's "letters" context (every word capitalized for "name", label position for "label").
- "letters": "word" (xây dựng) fixes one word up to 2 letters off when it starts with the same letter, the other words are
  exactly right and the word is not in the phrase's "not" list of real look-alikes (xây dực, XÂY DỰCIG → xây dựng).
- Groups or phrases with "after" (bố đẻ, mẹ đẻ) are changed only after one of those words on the same line
  ("Quan hệ với người được khai sinh: Mẻ đẹ") or when the phrase is alone on its line; other spellings with the same letters
  (bộ đề, mẹ để) are then not protected, because the context settles the meaning.
- A "/" inside a phrase (nơi thường trú/tạm trú) is put back when OCR dropped it and the phrase is a label followed by ':'.
- "frame": true (Độc lập - Tự do - Hạnh phúc): the phrase's hyphen-separated parts, still separated by hyphens; when all
  parts but one have the right letters, the odd part (1-3 words, at most 3 letters or half its length away) is replaced
  whole, so a word OCR merged, dropped or replaced is put back (Độc lập - Tuyền - Hạnh phúc, Độc lập - Tự - Hạnh phúc,
  Độc lập - Tự do - Hạnh phủ).
- A phrase is matched only on whole words with the same letters once diacritics are removed.
- A word whose diacritics are already right is left alone; old and new tone placement (hoà / hòa) are
  both accepted.
- Names (group "proper") are changed only when every word starts with a capital letter.
- "allow" lists valid spellings that share the same letters (chữ ký / chu kỳ); those are never changed.
- Dates in words are changed only inside a full "ngày … tháng …" / "tháng … năm …" pattern whose
  day, month and year parse to valid numbers.

keep_names(source, output) is a separate guard run on the model output before the rules: an uppercase word of the input
that is already a valid Vietnamese syllable (a rare given name) is put back when the model replaced it with a word 2+ letters away
(PHÁT, XUÂN). The models invent common words for rare uppercase names and words they have barely seen.
keep_numbers(source, output) puts back a 4+ character number whose digits the model swapped in place
(503217/11/09/0031 → …/2031). keep_source runs both.

Usage (conda env t5):
    python phrase_rules.py --text "CONG HOA XA HOI CHU NGHIA VIET NAM" --text "ngay mung nam thang sau nam 2025"
    python phrase_rules.py --audit data/experiments/forms-v1/03_11_2025_ready_to_train.csv  # changes on clean labels = false alarms

In code:
    from phrase_rules import PhraseRules
    rules = PhraseRules()
    fixed = rules.apply(model_output)
    fixed, changes = rules.explain(model_output)
    fixed, kept = keep_source(source_line, model_output)  # names and numbers; before the rules
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

RULES_PATH = Path(__file__).with_name('phrase_rules.json')
TONE_MARKS = {'̀': 'f', '́': 's', '̉': 'r', '̃': 'x', '̣': 'j'}

# Letter without any diacritic, one character for one character, so positions stay aligned.
BASE = {}
for _code in list(range(0xC0, 0x250)) + list(range(0x1E00, 0x1F00)):
    _decomposed = unicodedata.normalize('NFD', chr(_code))
    if len(_decomposed) > 1 and _decomposed[0].isascii() and _decomposed[0].isalpha():
        BASE[_code] = _decomposed[0]
BASE.update({ord('đ'): 'd', ord('Đ'): 'D', ord('ð'): 'd', ord('Ð'): 'D'})

WORD = re.compile(r'[^\W\d_]+')
SEPARATOR = r'[\s\-‐-―]+'
DATE_TOKEN = re.compile(r'[^\W_]+|[.…_]{2,}|…')

DIGIT = {'khong': 0, 'mot': 1, 'hai': 2, 'ba': 3, 'bon': 4, 'tu': 4, 'nam': 5, 'lam': 5,
         'sau': 6, 'bay': 7, 'tam': 8, 'chin': 9}
NUMBER_WORDS = set(DIGIT) | {'muoi', 'tram', 'nghin', 'ngan', 'linh', 'le'}
MONTH_WORDS = {'gieng': 1, 'chap': 12}
SPELLING = {'khong': 'không', 'mot': 'một', 'hai': 'hai', 'ba': 'ba', 'bon': 'bốn', 'tu': 'tư', 'nam': 'năm',
            'lam': 'lăm', 'sau': 'sáu', 'bay': 'bảy', 'tam': 'tám', 'chin': 'chín', 'tram': 'trăm',
            'nghin': 'nghìn', 'ngan': 'ngàn', 'linh': 'linh', 'le': 'lẻ', 'gieng': 'giêng', 'chap': 'chạp',
            'mong': 'mồng', 'mung': 'mùng', 'ngay': 'ngày', 'thang': 'tháng'}
ALSO_RIGHT = {'bay': ('bẩy',)}
# A place name right after one of these is part of a person's name (Nguyễn Nam Định, Lê Hưng Yên).
NAME_WORDS = set('''nguyen tran le pham hoang huynh phan vu vo dang bui do ho ngo duong ly dinh dao doan lam
luong mai trinh truong cao ha la thai ta chu tang van thi huu duc cong quang minh ngoc xuan kim ba
trong quoc nhu phuong hoai gia tuan anh'''.split())
# Real words one letter away from "Việt" that can stand before "Nam" (Việc Nam Kinh, Viên Nam);
# "Biệt Nam" is a misread only when not after đặc / phân / tạm … (Đặc Biệt Nam Bộ).
NOT_MISREAD = {'viec', 'vien'}
BEFORE_BIET = {'dac', 'phan', 'cach', 'khac', 'rieng', 'tam', 'tu', 'tien', 'ly', 'giet'}
SHORT_LINE_WORDS = 10  # table cells and form labels; longer lines are prose
# A Vietnamese syllable without diacritics: onset, one to three vowels, optional final consonant.
SYLLABLE = re.compile(r'(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnprstvx])?[aeiouy]{1,3}(?:ch|ng|nh|[cmnpt])?')
# keep_names: a word is put back only when the model's word is at least this many letters away and at least half as long.
# On the existing validation, benchmark v4, ProtonX and test_phrases predictions of long-v1, forms-v1 and phrases-v1 it never
# made a row worse at 2 (161 rows better) or 3 (105 rows better).
NAME_GUARD_DISTANCE = 2
NGAY_BEFORE_NUMERIC_DATE = re.compile(r'(?<!\w)ngay(?=\s*:?\s*\d{1,2}\s*[/.\-]\s*\d{1,2}(?!\d))')


def strip_marks(text: str) -> str:
    """Lowercase letters without diacritics; same length as the NFC input."""
    return text.translate(BASE).lower()


def form(word: str) -> tuple[str, tuple[str, ...]]:
    """Spelling with tone placement ignored: hoà and hòa give the same form."""
    decomposed = unicodedata.normalize('NFD', word.lower())
    tones = tuple(TONE_MARKS[c] for c in decomposed if c in TONE_MARKS)
    return unicodedata.normalize('NFC', ''.join(c for c in decomposed if c not in TONE_MARKS)), tones


def match_case(source: str, canonical: str, upper: bool = False) -> str:
    """Copy the source's case. A replaced letter (NGHlA → NGHĨA, Hà → Hồ) is uppercase when the phrase is
    written in capitals (upper=True), otherwise it keeps the source case at the start of the word, lowercase after."""
    out = []
    for index, (s, c) in enumerate(zip(source, canonical)):
        if strip_marks(s) != strip_marks(c):
            out.append(c.upper() if upper or (index == 0 and s.isupper()) else c.lower())
        else:
            out.append(c.upper() if s.isupper() else c.lower())
    return ''.join(out)


def written_in_capitals(words: list[str]) -> bool:
    """True for CÔNG TY, False for Thành phố: looks at letters after the first of each word."""
    tail = [c for w in words for c in w[1:] if c.isalpha()]
    return bool(tail) and sum(c.isupper() for c in tail) > len(tail) / 2


def edit_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def cased_like(source: str, canonical: str, upper: bool) -> str:
    """Case for a word whose letters changed: all capitals, capitalized or lowercase like the source."""
    if upper or (len(source) > 1 and source.isupper()):
        return canonical.upper()
    return canonical[:1].upper() + canonical[1:] if source[:1].isupper() else canonical


def is_label(stripped: str, spans: list[tuple[int, int]]) -> bool:
    """A form label: starts the line (after numbering like "1." or "a)") and ends it or comes before ':' within 4 words."""
    line_start = stripped.rfind('\n', 0, spans[0][0]) + 1
    line_end = stripped.find('\n', spans[-1][1]) % (len(stripped) + 1)
    if any(len(w) > 1 for w in WORD.findall(stripped[line_start:spans[0][0]])):
        return False
    rest = stripped[spans[-1][1]:line_end]
    return not rest.strip() or (':' in rest and len(WORD.findall(rest.split(':')[0])) <= 4)


def in_context(stripped: str, spans: list[tuple[int, int]], after: list[str]) -> bool:
    """As the value of a label holding one of the words in `after` (Quan hệ với người được khai sinh: Bố đẻ): the label is on the
    same line, ends with ':' and has at most 8 words after that word. Or alone on its line (a table cell)."""
    line_start = stripped.rfind('\n', 0, spans[0][0]) + 1
    line_end = stripped.find('\n', spans[-1][1]) % (len(stripped) + 1)
    before = stripped[line_start:spans[0][0]]
    for a in after:
        found = list(re.finditer(r'(?<!\w)' + re.escape(a) + r'(?!\w)', before))
        if found:
            gap = before[found[-1].end():]
            if ':' in gap and len(WORD.findall(gap)) <= 8:
                return True
    return not WORD.findall(before) and not WORD.findall(stripped[spans[-1][1]:line_end])


def is_syllable(word: str) -> bool:
    return bool(SYLLABLE.fullmatch(strip_marks(word)))


def keep_names(source: str, output: str) -> tuple[str, list[dict]]:
    """Put back uppercase input words (a rare name) that the model replaced with another word (a common name). Only all-caps words of two or
    more letters that are valid syllables, replaced one for one by an uppercase word at least NAME_GUARD_DISTANCE letters
    away and at least half as long. Run it before the rules: misreads the guard puts back (VẬT NAM, XÂY DỰC) are fixed
    again by the "misreads" and "word" rules."""
    import difflib
    source, output = unicodedata.normalize('NFC', source), unicodedata.normalize('NFC', output)
    src = list(WORD.finditer(source))
    out = list(WORD.finditer(output))
    key = lambda m: strip_marks(m.group())
    matcher = difflib.SequenceMatcher(None, [key(m) for m in src], [key(m) for m in out], autojunk=False)
    edits = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != 'replace' or i2 - i1 != j2 - j1:
            continue
        for s, o in zip(src[i1:i2], out[j1:j2]):
            word, new = s.group(), o.group()
            if len(word) < 2 or not word.isupper() or not new.isupper() or not is_syllable(word):
                continue
            distance = edit_distance(strip_marks(word), strip_marks(new))
            if distance >= NAME_GUARD_DISTANCE and 2 * distance >= max(len(word), len(new)):
                edits.append((o.start(), o.end(), word, new))
    for start, end, word, _ in reversed(edits):
        output = output[:start] + word + output[end:]
    return output, [{'old': new, 'new': word, 'rule': 'keep_name'} for _, _, word, new in edits]


NUMBER = re.compile(r'(?<![^\W_])\d(?:[\d./,:\-]*\d)?(?![^\W_])')  # digits and separators, not touching letters
DATE = re.compile(r'(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})')


def year_fix(before: str, after: str) -> bool:
    """A real date (day/month/year, valid day and month) whose impossible year the model made valid: 10/10/0026 → 10/10/2026."""
    old, new = DATE.fullmatch(before), DATE.fullmatch(after)
    if not old or not new or old.group(1, 2, 3) != new.group(1, 2, 3):
        return False
    return 1 <= int(old.group(1)) <= 31 and 1 <= int(old.group(3)) <= 12 and not 1900 <= int(old.group(4)) <= 2100 \
        and 1900 <= int(new.group(4)) <= 2100


def keep_numbers(source: str, output: str) -> tuple[str, list[dict]]:
    """Put back a number of 4+ characters whose digits the model swapped in place, same length and separators
    (503217/11/09/0031 → …/2031, read as a date). Numbers that OCR cut short (016 → 2016, 0,00025 → 0,000025), short
    ones (2 → 4) and a real date whose impossible year became valid (10/10/0026 → 10/10/2026) are left to the model:
    those changes are usually right. On the validation, benchmark v4, ProtonX, test_phrases and test_focus predictions
    of phrases-v2 this never fired."""
    import difflib
    src, out = list(NUMBER.finditer(source)), list(NUMBER.finditer(output))
    matcher = difflib.SequenceMatcher(None, [m.group() for m in src], [m.group() for m in out], autojunk=False)
    edits = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != 'replace' or i2 - i1 != j2 - j1:
            continue
        for s, o in zip(src[i1:i2], out[j1:j2]):
            x, y = s.group(), o.group()
            if len(x) == len(y) >= 4 and all(c.isdigit() == d.isdigit() and (c.isdigit() or c == d) for c, d in zip(x, y)) and not year_fix(x, y):
                edits.append((o.start(), o.end(), x, y))
    for start, end, number, _ in reversed(edits):
        output = output[:start] + number + output[end:]
    return output, [{'old': new, 'new': number, 'rule': 'keep_number'} for _, _, number, new in edits]


def keep_source(source: str, output: str) -> tuple[str, list[dict]]:
    """keep_names then keep_numbers: run on the model output before the rules."""
    output, names = keep_names(source, output)
    output, numbers = keep_numbers(source, output)
    return output, names + numbers


def parse_number(words: list[str]) -> int | None:
    """Value of a Vietnamese number written in words (diacritics removed), below 10000."""
    value, i, n = 0, 0, len(words)
    digit = lambda k: DIGIT.get(words[k]) if k < n else None
    if digit(i) is not None and i + 1 < n and words[i + 1] in ('nghin', 'ngan'):
        value, i = digit(i) * 1000, i + 2
    if digit(i) is not None and i + 1 < n and words[i + 1] == 'tram':
        value, i = value + digit(i) * 100, i + 2
    if i < n and words[i] in ('linh', 'le'):
        if digit(i + 1) in (None, 0) or i + 2 != n:
            return None
        return value + digit(i + 1)
    if digit(i) is not None and digit(i) >= 2 and i + 1 < n and words[i + 1] == 'muoi':
        value, i = value + digit(i) * 10, i + 2
    elif i < n and words[i] == 'muoi':
        value, i = value + 10, i + 1
    if digit(i):
        value, i = value + digit(i), i + 1
    return value if i == n and n else None


def number_spelling(words: list[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Right spelling of each number word, from its neighbours: hai mươi mốt, mười một, mười lăm."""
    out = []
    for index, word in enumerate(words):
        previous = out[-1][0] if out else None
        if word == 'muoi':
            tens = index and DIGIT.get(words[index - 1], 0) >= 2
            out.append(('mươi' if tens else 'mười', ()))
        elif word == 'mot' and previous == 'mươi':
            out.append(('mốt', ('một',)))
        else:
            out.append((SPELLING[word], ALSO_RIGHT.get(word, ())))
    return out


class PhraseRules:
    def __init__(self, path: Path | str = RULES_PATH):
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        learned = data.get('learned', {})
        self.phrases = {}
        for group in data['groups']:
            for item in group['phrases']:
                text = unicodedata.normalize('NFC', item if isinstance(item, str) else item['text'])
                option = (lambda name, default=None: group.get(name, default)) if isinstance(item, str) else \
                    (lambda name, default=None: item.get(name, group.get(name, default)))
                words = WORD.findall(text)
                key = ' '.join(strip_marks(w) for w in words)
                allow = ([] if isinstance(item, str) else item.get('allow', [])) + learned.get(key, {}).get('allow', [])
                spelling = learned.get(key, {}).get('spelling')
                if spelling and tuple(map(form, spelling.split())) == tuple(map(form, words)):
                    words = spelling.split()  # most frequent tone placement in clean text (hòa / hoà)
                self.phrases[key] = {
                    'text': text, 'words': [w.lower() for w in words], 'group': group['name'],
                    'caps': [w[0].isupper() for w in WORD.findall(text)],
                    'proper': group.get('proper', False),
                    'letters': option('letters'), 'label': option('label', False),
                    'after': [strip_marks(a) for a in option('after', [])],
                    'not': set(option('not', [])),
                    'misreads': [[strip_marks(w) for w in WORD.findall(unicodedata.normalize('NFC', m))] for m in option('misreads', [])],
                    'slash': [bool(re.search('/', s)) for s in re.split(r'[^\W\d_]+', text)[1:-1]],
                    'frame': option('frame', False),
                    'allow': {tuple(form(w) for w in WORD.findall(unicodedata.normalize('NFC', a))) for a in allow},
                }
        keys = sorted(self.phrases, key=len, reverse=True)
        # Hyphens may sit between words only where the phrase itself has one (Bà Rịa - Vũng Tàu); a "/" (thường trú/tạm trú)
        # may also be a space, since OCR often drops it.
        separator = lambda k: SEPARATOR if '-' in self.phrases[k]['text'] else r'(?:\s*/\s*|\s+)' if '/' in self.phrases[k]['text'] else r'\s+'
        joined = [separator(k).join(map(re.escape, k.split())) for k in keys]
        self.separators = {k: re.compile(separator(k)) for k in keys}
        self.pattern = re.compile(r'(?<!\w)(?:' + '|'.join(joined) + r')(?!\w)')
        # Every phrase that can start at a word, to find overlapping and nested candidates
        # (HOẠT ĐỘNG ĐÓNG ĐÀU TƯ: "đóng dấu" and "đầu tư"; Tổng cộng Tỷ lệ: "tổng cộng" and "tổng công ty").
        self.by_first = {}
        for key, body in zip(keys, joined):
            self.by_first.setdefault(key.split()[0], []).append(re.compile(body + r'(?!\w)'))
        self.long_keys = [k.split() for k in keys if len(k.split()) >= 5]
        self.letter_keys = [(k.split(), self.phrases[k]) for k in keys if self.phrases[k]['letters']]
        self.misread_keys = [(m, self.phrases[k]) for k in keys for m in self.phrases[k]['misreads']]
        # Frames: for each part that may be the odd one and each length of it (1-3 words), one pattern in which the other
        # parts are spelled out (letters only) and that part is captured.
        self.frames = []
        hyphen = r'\s*[-‐-―]\s*'
        for k in keys:
            entry = self.phrases[k]
            if entry['frame']:
                parts = [p.strip() for p in re.split(hyphen, entry['text'])]
                literal = [r'\s+'.join(map(re.escape, WORD.findall(strip_marks(p)))) for p in parts]
                patterns = [(None, re.compile(r'(?<!\w)' + hyphen.join(literal) + r'(?!\w)'))]  # already right
                for odd in range(len(parts)):
                    for n in range(1, 4):
                        body = [r'([^\W\d_]+' + r'(?:\s+[^\W\d_]+)' * (n - 1) + ')' if i == odd else '(' + literal[i] + ')' for i in range(len(parts))]
                        patterns.append((odd, re.compile(r'(?<!\w)' + hyphen.join(body) + r'(?!\w)')))
                self.frames.append((patterns, parts, entry))

    def apply(self, text: str) -> str:
        return self.explain(text)[0]

    def explain(self, text: str) -> tuple[str, list[dict]]:
        original = text
        text = unicodedata.normalize('NFC', text)
        stripped = strip_marks(text)
        if len(stripped) != len(text):
            return original, []
        edits = {}  # start -> (end, new, rule)
        self._phrases(text, stripped, edits)
        self._long_phrases(text, stripped, edits)
        self._letters(text, stripped, edits)
        self._misreads(text, stripped, edits)
        self._frames(text, stripped, edits)
        self._dates(text, stripped, edits)
        if not edits:
            return original, []
        chars = list(text)
        for start in sorted(edits, reverse=True):  # from the end: a letter fix may change the length
            end, new, _ = edits[start]
            chars[start:end] = new
        changes = [{'old': text[start:edits[start][0]], 'new': edits[start][1], 'rule': edits[start][2]} for start in sorted(edits)]
        return ''.join(chars), changes

    @staticmethod
    def _edit(text, edits, start, end, canonical, accepted, rule, upper=False):
        word = text[start:end]
        if form(word) == form(canonical) or form(word) in {form(a) for a in accepted}:
            return
        if any(start < e_end and s < end for s, (e_end, _, _) in edits.items()):
            return
        new = match_case(word, canonical, upper)
        if len(new) == len(word):
            edits[start] = (end, new, rule)

    def _fix_words(self, text, spans, entry, edits, rule, stripped=None, short_line=True):
        words = [text[a:b] for a, b in spans]
        capitalized = all(w[0].isupper() for w in words)
        if entry['proper'] and not all(w[0].isupper() for w, cap in zip(words, entry['caps']) if cap):
            return
        if rule != 'long_phrase' and all(w.isascii() for w in words):
            return  # left without diacritics by the model: usually English (Ho Chi Minh City, Da Nang)
        if entry['after']:
            # Only in context (Quan hệ: Mẻ đẹ → Mẹ đẻ); there the other spellings (bộ đề, mẹ để) are not meant.
            if stripped is None or not in_context(stripped, spans, entry['after']):
                return
        elif stripped is not None:
            before = WORD.findall(stripped[:spans[0][0]])
            if entry['proper'] and before and before[-1] in NAME_WORDS:
                return
            # Short common phrases inside prose collide with other words (con dấu từ / đầu tư, Cô phẫn nộ / cổ phần):
            # there they are fixed only as a title or company name (capitalized) or as a label ("Dân tộc:").
            label = stripped[spans[-1][1]:].lstrip().startswith(':')
            if not entry['proper'] and len(spans) < 4 and not (short_line or capitalized or label):
                return
        if entry['label'] and stripped is not None and not is_label(stripped, spans):
            return  # "họ tên" only as a label, never inside text (chủ hộ tên)
        if not entry['after'] and tuple(form(w) for w in words) in entry['allow']:
            return
        upper = written_in_capitals(words)
        for (a, b), canonical in zip(spans, entry['words']):
            self._edit(text, edits, a, b, canonical, (), rule, upper)
        self._slash(text, stripped, spans, entry, edits, rule)

    @staticmethod
    def _slash(text, stripped, spans, entry, edits, rule):
        """Put back a dropped "/" (Nơi thường trú tạm trú: → Nơi thường trú/tạm trú:) when the phrase is followed by ':'."""
        if stripped is None or not any(entry['slash']) or not stripped[spans[-1][1]:].lstrip().startswith(':'):
            return
        for k, slash in enumerate(entry['slash']):
            a, b = spans[k][1], spans[k + 1][0]
            if slash and '/' not in text[a:b] and not any(a < e_end and s < b for s, (e_end, _, _) in edits.items()):
                edits[a] = (b, '/', rule)

    def _phrases(self, text, stripped, edits):
        short_line = len(WORD.findall(stripped)) <= SHORT_LINE_WORDS
        candidates = []
        for word in WORD.finditer(stripped):
            for pattern in self.by_first.get(word.group(), ()):
                match = pattern.match(stripped, word.start())
                if not match:
                    continue
                spans = [(word.start() + m.start(), word.start() + m.end()) for m in WORD.finditer(match.group())]
                entry = self.phrases.get(' '.join(stripped[a:b] for a, b in spans))
                if entry:
                    right = sum(form(text[a:b]) == form(c) for (a, b), c in zip(spans, entry['words'])) / len(spans)
                    candidates.append((match.start(), match.end(), spans, entry, right))
        # Overlapping candidates: keep the one whose words are already more often right, the longer one on a tie
        # if it contains the other; two partly overlapping phrases that are equally likely are both skipped.
        clusters = []
        for candidate in candidates:
            if clusters and candidate[0] < max(c[1] for c in clusters[-1]):
                clusters[-1].append(candidate)
            else:
                clusters.append([candidate])
        for cluster in clusters:
            cluster.sort(key=lambda c: (c[4], c[1] - c[0]), reverse=True)
            best = cluster[0]
            if any(c[4] == best[4] and not (best[0] <= c[0] and c[1] <= best[1]) for c in cluster[1:]):
                continue
            self._fix_words(text, best[2], best[3], edits, best[3]['group'], stripped, short_line)

    def _long_phrases(self, text, stripped, edits):
        """Long fixed phrases with a few wrong letters (CONG HOA XA HOl ...): same word lengths, Hamming distance."""
        spans = [(m.start(), m.end()) for m in WORD.finditer(stripped)]
        present = {stripped[a:b] for a, b in spans}
        for words in self.long_keys:
            n, letters = len(words), sum(map(len, words))
            allowed = letters // 12
            if not allowed or sum(w in present for w in words) < n - allowed:
                continue
            for i in range(len(spans) - n + 1):
                window = spans[i:i + n]
                if any(b - a != len(w) for (a, b), w in zip(window, words)):
                    continue
                key = ' '.join(words)
                separator = self.separators[key] if '/' in self.phrases[key]['text'] else re.compile(SEPARATOR)
                if any(not separator.fullmatch(stripped[window[k][1]:window[k + 1][0]]) for k in range(n - 1)):
                    continue
                wrong = sum(x != y for (a, b), w in zip(window, words) for x, y in zip(stripped[a:b], w))
                if 0 < wrong <= allowed:
                    self._fix_words(text, window, self.phrases[key], edits, 'long_phrase', stripped)

    def _letters(self, text, stripped, edits):
        """Phrases marked "letters": one word with one letter added, dropped or swapped, or two words run together."""
        if not self.letter_keys:
            return
        spans = [(m.start(), m.end()) for m in WORD.finditer(stripped)]
        free = lambda a, b: not any(a < e_end and s < b for s, (e_end, _, _) in edits.items())
        for words, entry in self.letter_keys:
            n, mode = len(words), entry['letters']
            for i in range(len(spans)):
                a, b = spans[i]
                # Run together: ViệtNam → Việt Nam (capital at both word starts, not plain ASCII like VietNam).
                if mode == 'name' and n > 1 and stripped[a:b] == ''.join(words) and not text[a:b].isascii() and free(a, b):
                    cuts, parts = [a], []
                    for w in words:
                        cuts.append(cuts[-1] + len(w))
                    parts = [text[x:y] for x, y in zip(cuts, cuts[1:])]
                    if all(p[0].isupper() for p in parts):
                        upper = written_in_capitals(parts)
                        edits[a] = (b, ' '.join(cased_like(p, c, upper) if form(p) != form(c) else p
                                                for p, c in zip(parts, entry['words'])), 'letters')
                    continue
                window = spans[i:i + n]
                separator = self.separators[' '.join(words)]
                if len(window) < n or any(not separator.fullmatch(stripped[window[k][1]:window[k + 1][0]]) for k in range(n - 1)):
                    continue
                got = [stripped[x:y] for x, y in window]
                wrong = [k for k in range(n) if got[k] != words[k]]
                if len(wrong) != 1:
                    continue
                distance = edit_distance(got[wrong[0]], words[wrong[0]])
                if distance != 1 and not (mode == 'word' and distance == 2 and len(words[wrong[0]]) >= 4):
                    continue
                source = [text[x:y] for x, y in window]
                if all(w.isascii() for w in source) or tuple(map(form, source)) in entry['allow']:
                    continue
                before = WORD.findall(stripped[stripped.rfind('\n', 0, window[0][0]) + 1:window[0][0]])
                if mode == 'name':
                    # Only the first word may be misread, from a V or B that is not a real word (Việc Nam Kinh,
                    # Viên Nam); the rest exactly right (not Việt Lâm, Thuốc Diệt Nấm, VIẾT CAM KẾT); every word
                    # capitalized; not inside a person's name.
                    if wrong[0] != 0 or got[0][0] not in 'vb' or got[0] in NOT_MISREAD:
                        continue
                    if got[0] == 'biet' and (form(source[0]) != form('biệt') or (before and before[-1] in BEFORE_BIET)):
                        continue  # Biết Nam (knows Nam), Đặc Biệt Nam Bộ
                    if any(form(w) != form(c) for w, c in zip(source[1:], entry['words'][1:])):
                        continue
                    if not all(w[0].isupper() for w in source) or (before and before[-1] in NAME_WORDS):
                        continue
                elif mode == 'label':
                    if not is_label(stripped, window):
                        continue
                elif mode == 'word':
                    # xây dực / XÂY DỰCIG → xây dựng: same first letter, the other words exactly right, not a real look-alike.
                    # Same first letter, đ and d told apart: xây được / đường / đền / đúc are real.
                    first = lambda w: 'đ' if w[:1].lower() == 'đ' else strip_marks(w[:1])
                    if first(source[wrong[0]]) != first(entry['words'][wrong[0]]) or got[wrong[0]] in entry['not']:
                        continue
                    # At most one letter longer or shorter, and not the right word run into the next (dựngvề, Xây Dự án).
                    if abs(len(got[wrong[0]]) - len(words[wrong[0]])) > 1 or got[wrong[0]].startswith(words[wrong[0]]):
                        continue
                    if any(form(w) != form(c) for k, (w, c) in enumerate(zip(source, entry['words'])) if k != wrong[0]):
                        continue
                else:
                    continue
                if not free(window[0][0], window[-1][1]):
                    continue
                upper = written_in_capitals(source)
                x, y = window[wrong[0]]
                edits[x] = (y, cased_like(source[wrong[0]], entry['words'][wrong[0]], upper), 'letters')
                for k, ((x, y), canonical) in enumerate(zip(window, entry['words'])):
                    if k != wrong[0]:
                        self._edit(text, edits, x, y, canonical, (), 'letters', upper)

    def _misreads(self, text, stripped, edits):
        """Listed OCR misreadings (Vật Nam → Việt Nam), in the phrase's "letters" context only."""
        if not self.misread_keys:
            return
        spans = [(m.start(), m.end()) for m in WORD.finditer(stripped)]
        for words, entry in self.misread_keys:
            n = len(words)
            if n != len(entry['words']):
                continue
            for i in range(len(spans) - n + 1):
                window = spans[i:i + n]
                if [stripped[x:y] for x, y in window] != words:
                    continue
                if any(not stripped[window[k][1]:window[k + 1][0]].isspace() for k in range(n - 1)):
                    continue
                source = [text[x:y] for x, y in window]
                if all(w.isascii() for w in source):
                    continue
                before = WORD.findall(stripped[stripped.rfind('\n', 0, window[0][0]) + 1:window[0][0]])
                if entry['letters'] == 'name':
                    if not all(w[0].isupper() for w in source) or (before and before[-1] in NAME_WORDS):
                        continue
                elif entry['letters'] != 'label' or not is_label(stripped, window):
                    continue
                if any(window[0][0] < e_end and s < window[-1][1] for s, (e_end, _, _) in edits.items()):
                    continue
                upper = written_in_capitals(source)
                for (x, y), word, canonical in zip(window, source, entry['words']):
                    if form(word) != form(canonical):
                        edits[x] = (y, cased_like(word, canonical, upper) if strip_marks(word) != strip_marks(canonical)
                                    else match_case(word, canonical, upper), 'misread')

    def _frames(self, text, stripped, edits):
        """Framed phrases (Độc lập - Tự do - Hạnh phúc) whose parts are all right but one: that part is replaced whole."""
        for patterns, parts, entry in self.frames:
            want = [' '.join(WORD.findall(strip_marks(p))) for p in parts]
            starts = [m.start() for m in WORD.finditer(stripped)]
            right = [m.span() for m in patterns[0][1].finditer(stripped)]
            candidates = []  # (distance, match, odd part)
            for k, pattern in patterns[1:]:
                for start in starts:
                    match = pattern.match(stripped, start)
                    if not match:
                        continue
                    got = ' '.join(stripped[match.start(k + 1):match.end(k + 1)].split())
                    joined, right_joined = got.replace(' ', ''), want[k].replace(' ', '')
                    distance = edit_distance(joined, right_joined)
                    if got == want[k] or distance > max(3, len(right_joined) // 2):
                        continue
                    # An end part cut by the line end or run into the next word (… - Hạnh / Hạnh phúcHà Nội), or a first
                    # part run into the previous word (chợĐộc lập): left alone. The middle part sits between hyphens.
                    words, right_words = got.split(), want[k].split()
                    if joined != right_joined:  # only spacing differs (Hạnhphúc, Đ ộc lập): always fixed
                        if k == len(parts) - 1 and (words == right_words[:len(words)] or (joined.startswith(right_joined))):
                            continue
                        if k == 0 and (words == right_words[-len(words):] or joined.endswith(right_joined)):
                            continue
                    candidates.append((distance, match, k))
            taken = list(right)  # never touch a phrase that is already right, nor overlap a closer candidate
            for _, match, k in sorted(candidates, key=lambda c: c[0]):
                if any(match.start() < b and a < match.end() for a, b in taken):
                    continue
                taken.append(match.span())
                spans = [match.span(g) for g in range(1, len(parts) + 1)]
                if any(match.start() < e_end and s < match.end() for s, (e_end, _, _) in edits.items()):
                    continue
                source_words = WORD.findall(text[match.start():match.end()])
                upper = written_in_capitals(source_words)
                title = not upper and len(source_words) > 1 and all(w[:1].isupper() for w in source_words)  # Độc Lập - … - Hạnh Phúc
                for index, ((a, b), canonical) in enumerate(zip(spans, parts)):
                    source = text[a:b]
                    if index == k:
                        if upper:
                            new = canonical.upper()
                        elif title:
                            new = ' '.join(w[:1].upper() + w[1:] for w in canonical.split(' '))
                        else:
                            new = (canonical[:1].upper() if source[:1].isupper() else canonical[:1].lower()) + canonical[1:]
                        edits[a] = (b, new, 'frame')
                    else:
                        for m, c in zip(WORD.finditer(source), WORD.findall(canonical)):
                            self._edit(text, edits, a + m.start(), a + m.end(), c.lower(), (), 'frame', upper)

    def _dates(self, text, stripped, edits):
        if 'ngay' not in stripped and 'thang' not in stripped:
            return
        for match in NGAY_BEFORE_NUMERIC_DATE.finditer(stripped):
            self._edit(text, edits, match.start(), match.end(), 'ngày', (), 'date')
        tokens = [(m.start(), m.end(), m.group()) for m in DATE_TOKEN.finditer(stripped)]
        i = 0
        while i < len(tokens):
            found = self._date_at(tokens, i) if tokens[i][2] in ('ngay', 'thang') else None
            if not found:
                i += 1
                continue
            end, plan = found
            for index, canonical, accepted in plan:
                a, b, _ = tokens[index]
                self._edit(text, edits, a, b, canonical, accepted, 'date')
            i = end

    @staticmethod
    def _slot(tokens, j, kind):
        """Read a day, month or year value at tokens[j]. Returns (next j, plan, filled) or None if invalid."""
        plan = []
        word = lambda k: tokens[k][2] if k < len(tokens) else ''
        blank = lambda k: k < len(tokens) and not tokens[k][2][0].isalnum()
        if kind == 'day' and word(j) in ('mong', 'mung'):
            plan.append((j, SPELLING[word(j)], ()))
            j += 1
        if word(j).isdigit():
            value = int(word(j))
            limit = {'day': (1, 31), 'month': (1, 12), 'year': (1, 2999)}[kind]
            j += 1
            if blank(j):
                return j + 1, plan, True
            return (j, plan, True) if limit[0] <= value <= limit[1] else None
        if blank(j):
            return j + 1, plan, True
        run = 0
        while word(j + run) in NUMBER_WORDS or (kind == 'month' and word(j + run) in MONTH_WORDS):
            run += 1
        if not run:
            return j, plan, False
        for size in range(run, 0, -1):
            words = [word(j + k) for k in range(size)]
            following = word(j + size)
            if kind == 'month':
                value = MONTH_WORDS[words[0]] if size == 1 and words[0] in MONTH_WORDS else parse_number(words)
                ok = value is not None and 1 <= value <= 12 and (following == 'nam' or following not in NUMBER_WORDS)
            elif kind == 'day':
                value = parse_number(words)
                ok = value is not None and 1 <= value <= 31 and following == 'thang'
            else:
                value = parse_number(words)
                ok = value is not None and 1000 <= value <= 2999 and following not in NUMBER_WORDS
            if ok:
                if words[0] in MONTH_WORDS:
                    spelled = [(SPELLING[words[0]], ())]
                else:
                    spelled = number_spelling(words)
                plan += [(j + k, canonical, accepted) for k, (canonical, accepted) in enumerate(spelled)]
                return j + size, plan, True
        return None

    def _date_at(self, tokens, i):
        word = lambda k: tokens[k][2] if k < len(tokens) else ''
        plan, filled, j = [], [], i
        if word(j) == 'ngay':
            plan.append((j, 'ngày', ()))
            slot = self._slot(tokens, j + 1, 'day')
            if not slot or word(slot[0]) != 'thang':
                return None
            j, part, ok = slot
            plan += part
            filled.append(ok)
        plan.append((j, 'tháng', ()))
        slot = self._slot(tokens, j + 1, 'month')
        if not slot:
            return None
        j, part, ok = slot
        plan += part
        filled.append(ok)
        if word(j) == 'nam':
            slot = self._slot(tokens, j + 1, 'year')
            if not slot:
                return None
            plan.append((j, 'năm', ()))
            j, part, ok = slot
            plan += part
            filled.append(ok)
            has_year = True
        else:
            has_year = False
        # "ngày … tháng …" needs a filled day and month; any empty slot needs the full ngày–tháng–năm frame.
        starts_with_day = word(i) == 'ngay'
        if not all(filled) and not (starts_with_day and has_year):
            return None
        if not starts_with_day and not (has_year and all(filled)):
            return None
        return j, plan


def main() -> int:
    import argparse
    import csv
    import sys

    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--text', action='append', help='Text to fix; repeat for several')
    parser.add_argument('--audit', type=Path, help='CSV of clean text: every change is a false alarm (or a label error)')
    parser.add_argument('--column', default='corrected_text')
    parser.add_argument('--show', type=int, default=30, help='With --audit: examples to print')
    parser.add_argument('--rules', type=Path, default=RULES_PATH)
    parser.add_argument('--learn', type=Path, nargs='+', help='Clean-text CSVs: store spellings seen at least --min-count times as allowed, and the most frequent tone placement, in the rules JSON')
    parser.add_argument('--min-count', type=int, default=3)
    parser.add_argument('--min-share', type=float, default=0.005, help='With --learn: a spelling is allowed only if seen at least this share of the right spelling')
    args = parser.parse_args()
    csv.field_size_limit(10**9)
    if args.learn:
        from collections import Counter, defaultdict
        rules = PhraseRules(args.rules)
        seen = defaultdict(Counter)
        for path in args.learn:
            with path.open(encoding='utf-8-sig', newline='') as file:
                for row in csv.DictReader(file):
                    text = unicodedata.normalize('NFC', row[args.column])
                    stripped = strip_marks(text)
                    if len(stripped) != len(text):
                        continue
                    for match in rules.pattern.finditer(stripped):
                        spans = [(match.start() + m.start(), match.start() + m.end()) for m in WORD.finditer(match.group())]
                        key = ' '.join(stripped[a:b] for a, b in spans)
                        entry = rules.phrases.get(key)
                        if not entry or (entry['proper'] and not all(text[a].isupper() for (a, _), cap in zip(spans, entry['caps']) if cap)):
                            continue
                        words = [text[a:b].lower() for a, b in spans]
                        if not all(w.isascii() for w in words):
                            seen[key][' '.join(words)] += 1
        data = json.loads(args.rules.read_text(encoding='utf-8'))
        learned = {}
        for key, entry in sorted(rules.phrases.items()):
            canonical = tuple(map(form, entry['words']))
            by_form = defaultdict(Counter)
            for spelling, count in seen[key].items():
                by_form[tuple(map(form, spelling.split()))][spelling] += count
            item = {}
            if by_form.get(canonical):
                item['spelling'] = by_form[canonical].most_common(1)[0][0]
                item['canonical_count'] = sum(by_form[canonical].values())
            # Rare spellings are label noise (đà nằng), not other words; they stay fixable.
            floor = max(args.min_count, args.min_share * item.get('canonical_count', 0))
            allow = {spellings.most_common(1)[0][0]: sum(spellings.values()) for f, spellings in by_form.items()
                     if f != canonical and sum(spellings.values()) >= floor}
            if allow:
                item['allow'] = sorted(allow, key=allow.get, reverse=True)
                item['allow_counts'] = [allow[s] for s in item['allow']]
            if item:
                learned[key] = item
        data['learned'] = learned
        data['learned_from'] = {'files': [str(p) for p in args.learn], 'column': args.column, 'min_count': args.min_count, 'min_share': args.min_share}
        args.rules.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(f'Learned allow lists for {sum("allow" in v for v in learned.values())} of {len(rules.phrases)} phrases -> {args.rules}')
        return 0
    rules = PhraseRules(args.rules)
    for text in args.text or []:
        fixed, changes = rules.explain(text)
        print(f'Vào: {text}\nRa:  {fixed}')
        for change in changes:
            print(f"     {change['old']} → {change['new']} ({change['rule']})")
    if args.audit:
        from collections import Counter, defaultdict
        rows = changed = 0
        by_change, examples = Counter(), defaultdict(list)
        with args.audit.open(encoding='utf-8-sig', newline='') as file:
            for row in csv.DictReader(file):
                rows += 1
                fixed, changes = rules.explain(row[args.column])
                if changes:
                    changed += 1
                    for c in changes:
                        name = f"{c['old'].lower()} → {c['new'].lower()} ({c['rule']})"
                        by_change[name] += 1
                        if len(examples[name]) < 2:
                            start = max(0, fixed.find(c['new']) - 60)
                            examples[name].append(row[args.column][start:start + 140])
        print(f'{changed} of {rows} clean rows changed ({100 * changed / max(rows, 1):.4f}%)')
        for change, count in by_change.most_common(args.show):
            print(f'{count:7d}  {change}')
            for example in examples[change]:
                print(f'           | {example}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
