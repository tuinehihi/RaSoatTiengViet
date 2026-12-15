"""Offset-preserving Vietnamese lexical segmentation with an offline lexicon."""
import re
from functools import lru_cache
from unicodedata import normalize
from typing import NamedTuple

class Word(NamedTuple):
    text: str
    start: int
    end: int

from common.paths import RESOURCE_DIR
# Từ vựng đi kèm ứng dụng / Bundled lexicon folder.
ROOT = RESOURCE_DIR / 'data'
# Small domain seed; extend with one validated phrase per line.
SEED = '''quản lý
điều hành
tham gia
tổ chức
kinh tế
nhiệm vụ
cán bộ
chính trị
hành chính
lãnh đạo
cầm quyền
phương thức
trách nhiệm
thực hiện
hoàn thành
bảo đảm
đảm bảo
kiểm tra
giám sát
quyền lực
chính tả
ngữ nghĩa
văn bản
hồ sơ
cơ quan
đơn vị
đầu tư
kinh doanh
thành lập
phát triển
nguồn lực
nhân dân
quân đội
kỷ luật
nghị quyết
kết luận
quy định
chấp hành
trung ương
công tác
công nghệ
chuyển đổi số
trí tuệ nhân tạo
xung đột lợi ích
bộ máy
quốc phòng
an ninh
độc lập
dân tộc
xã hội
công việc
vấn đề
yêu cầu
chủ trì
đề xuất
kiến nghị'''

def load_lexicon():
    phrases = SEED.splitlines()
    path = ROOT / 'vietnamese_lexicon.txt'
    if path.is_file():
        try:
            phrases += normalize('NFC',path.read_text(encoding='utf-8-sig')).splitlines()
        except (OSError,UnicodeError):
            # Keep the bundled seed if the optional local lexicon is unreadable.
            pass
    return frozenset(tuple(line.casefold().split()) for line in phrases
                     if 2 <= len(line.split()) <= 6 and all(w.isalpha() for w in line.split()))

LEXICON = load_lexicon()

@lru_cache(maxsize=512)
def words(text):
    """Longest lexical match; never join across punctuation or lose offsets."""
    units = list(re.finditer(r'\w+|[^\w\s]', text))
    result, i = [], 0
    while i < len(units):
        end = i + 1
        for j in range(min(len(units), i+6), i+1, -1):
            group = units[i:j]
            if tuple(m.group().casefold() for m in group) in LEXICON and all(
                    text[a.end():b.start()].isspace() for a,b in zip(group, group[1:])):
                end = j
                break
        a,b = units[i].start(), units[end-1].end()
        result.append(Word(text[a:b], a, b))
        i = end
    return tuple(result)


def safe_cut(text, target, limit):
    """Prefer word and clause boundaries; hard cut only an oversized token."""
    boundaries = [w.end for w in words(text[:limit+100]) if 0 < w.end <= limit
                  and (w.end == len(text) or text[w.end:w.end+1].isspace())]
    clauses = [p for p in boundaries if p >= target//2 and text[p-1] in ';:!?…']
    if clauses:
        return min(clauses, key=lambda p: abs(p-target))
    return min(boundaries, key=lambda p: abs(p-target)) if boundaries else limit


def lexical_span(text, start, end):
    """Expand a span to complete known lexical units without changing source."""
    for word in words(text):
        if word.start < start < word.end:
            start = word.start
        if word.start < end < word.end:
            end = word.end
    return start, end
