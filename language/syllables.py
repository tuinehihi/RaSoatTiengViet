"""Kiểm tra âm tiết tiếng Việt hợp lệ để lọc trước câu đáng ngờ.
Vietnamese syllable validity, used to prefilter sentences before the spelling model.

Một câu chỉ gửi vào mô hình khi có ít nhất một âm tiết sai cấu trúc (âm đầu, vần, thanh)
hoặc từ trong danh sách hay viết sai. Câu toàn âm tiết hợp lệ được giữ nguyên.
A sentence goes to the model only when some syllable is malformed (onset, rhyme, tone)
or appears in the commonly-misspelt list; otherwise it is kept unchanged.
"""
from functools import lru_cache
from unicodedata import normalize
import re

# Dấu thanh (dạng NFD) / Tone marks in NFD form.
TONES = {"̀": "huyen", "́": "sac", "̃": "nga", "̉": "hoi", "̣": "nang"}
ONSETS = ("ngh", "ch", "gh", "gi", "kh", "ng", "nh", "ph", "qu", "th", "tr",
          "b", "c", "d", "đ", "g", "h", "k", "l", "m", "n", "p", "r", "s", "t", "v", "x", "")
# Vần không thanh, gồm cả âm đệm o/u / Toneless rhymes, including the o/u medial.
RHYMES = set("""
a ai ao au ay am an ang anh ac ach ap at
ăm ăn ăng ăc ăp ăt
âu ây âm ân âng âc âp ât
e eo em en eng ec ep et
ê êu êm ên ênh êch êp êt
i ia iu im in inh ich ip it
iêu iêm iên iêng iêc iêp iêt
yêu yêm yên yêt y
o oi om on ong oc op ot oong ooc
ô ôi ôm ôn ông ôc ôp ôt
ơ ơi ơm ơn ơp ơt
u ua ui um un ung uc up ut
uôi uôm uôn uông uôc uôt
ư ưa ưi ưu ưm ưn ưng ưc ưt
ươ ươi ươu ươm ươn ương ươc ươp ươt
oa oai oay oam oan oang oanh oac oach oap oat
oăm oăn oăng oăc oăt
oe oeo oem oen oet
uê uên uênh uêch uêt uơ
uân uâng uây uât
uy uya uyu uyn uynh uych uyt uyp uyên uyêt
""".split())
STOP_CODAS = ("ch", "c", "p", "t")
# Âm đầu đi với nguyên âm trước / Onsets restricted by the following vowel.
FRONT = "ieêy"


def _split_tone(syllable):
    tone, letters = "ngang", []
    for char in normalize("NFD", syllable):
        if char in TONES:
            tone = TONES[char]
        else:
            letters.append(char)
    return normalize("NFC", "".join(letters)), tone


def _onset_ok(onset, rhyme):
    first = rhyme[:1]
    if onset in ("k", "gh", "ngh"):
        return first in FRONT
    if onset in ("c", "g", "ng"):
        return first not in FRONT or (onset == "g" and first == "i")  # gì, gìn
    if onset == "qu":
        return not rhyme.startswith(("u", "o"))  # qua = qu + a
    if onset == "q":
        return False
    return True


@lru_cache(maxsize=65536)
def valid_syllable(word):
    """True khi chuỗi chữ là một âm tiết tiếng Việt viết đúng / True for a well-formed syllable."""
    base, tone = _split_tone(word.casefold())
    if not base or not re.fullmatch(r"[a-zăâđêôơư]+", base):
        return False
    for onset in ONSETS:
        if not base.startswith(onset):
            continue
        rhyme = base[len(onset):]
        if onset == "gi" and not rhyme:
            rhyme = "i"  # "gì"
        if rhyme not in RHYMES or not _onset_ok(onset, rhyme):
            continue
        if rhyme.endswith(STOP_CODAS) and tone not in ("sac", "nang"):
            continue
        return True
    return False


_TOKEN = re.compile(r"\w+")
_VIETNAMESE = re.compile(r"[à-ỹđ]")  # dùng sau casefold, không re.I (vì "i" khớp "İ") / used after casefold; no re.I ("i" matches "İ")


@lru_cache(maxsize=1)
def known_syllables():
    """Âm tiết thường gặp, lấy từ từ vựng BARTpho / Common syllables taken from the BARTpho vocabulary."""
    from common.paths import RESOURCE_DIR
    try:
        lines = (RESOURCE_DIR / "data" / "vietnamese_syllables.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return frozenset()
    return frozenset(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def suspicious(text, extra_valid=frozenset()):
    """Câu có âm tiết đáng ngờ? Bỏ qua số, viết tắt in hoa, từ nước ngoài và từ người dùng đã xác nhận.
    Does the sentence hold a doubtful syllable? Numbers, acronyms, foreign words and accepted words are skipped."""
    known = known_syllables()
    for match in _TOKEN.finditer(text):
        token = match.group()
        word = token.casefold()
        if any(char.isdigit() for char in token) or "_" in token or (len(token) > 1 and token.isupper()):
            continue
        if word in extra_valid:
            continue
        valid = valid_syllable(word)
        if not valid and not _VIETNAMESE.search(word):
            continue  # từ nước ngoài không dấu / foreign word without Vietnamese letters
        if not valid or (known and word not in known):
            return True
    return False
