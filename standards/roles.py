"""Nhận diện thành phần thể thức bằng cấu trúc, mẫu chữ và vị trí / Classify document components without AI.

Chỗ không chắc trả về "unknown" hoặc độ tin cậy thấp để các bước sau chỉ cảnh báo, không tự sửa.
Uncertain blocks become "unknown" or get a low confidence, so later steps warn instead of fixing.
"""
from dataclasses import dataclass
import re
from unicodedata import normalize

# NĐ30 Điều 7, bỏ công văn vì không có dòng tên loại / Decree 30 Article 7, minus official letters.
DOCUMENT_TYPES = frozenset("""nghi quyet|quyet dinh|chi thi|quy che|quy dinh|thong cao|thong bao|huong dan|chuong trinh|ke hoach
|phuong an|de an|du an|bao cao|bien ban|to trinh|hop dong|cong dien|ban ghi nho|ban thoa thuan|giay uy quyen|giay moi
|giay gioi thieu|giay nghi phep|phieu gui|phieu chuyen|phieu bao|thu cong""".replace("\n", "").split("|"))
MARKS = {"hoa toc": "urgency_mark", "thuong khan": "urgency_mark", "khan": "urgency_mark",
         "tuyet mat": "security_mark", "toi mat": "security_mark", "mat": "security_mark",
         "xem xong tra lai": "circulation_mark", "luu hanh noi bo": "circulation_mark"}
FRONT = re.compile(r"mat tran to quoc|mttq")
MILITARY = re.compile(r"bo quoc phong|bo tu lenh|quan khu|quan doan|quan chung|binh chung|su doan|lu doan|trung doan|tieu doan"
                      r"|bo chi huy quan su|ban chi huy quan su|bo doi bien phong|truong si quan|truong quan su")
RANKS = re.compile(r"((dai|thuong|trung|thieu) (ta|uy|tuong)|chuan uy)")
AUTHORITY = re.compile(r"(TM|KT|TL|TUQ|Q|T/M|K/T|T/L)(\s*\.\s*|\s+)\S")
NAME = re.compile(r"((TS|ThS|PGS|GS)\.?\s*)*[^\W\d_]+( [^\W\d_]+){1,5}")
DRAFTER = re.compile(r"[A-ZĐ]{1,6}[.\- ]*(\(\d{1,4}\)|\d{1,4})")  # ví dụ PL.(300), Đ-10
APPENDIX = re.compile(r"phụ lục(\s+([ivxlc]+|\d+|[a-z]))?\s*[.:]?", re.IGNORECASE)
ANCHORS = (
    ("national_header", re.compile(r"cong hoa xa hoi chu nghia viet nam")),
    ("party_header", re.compile(r"dang cong san viet nam")),
    ("motto", re.compile(r"doc lap\W+tu do\W+hanh phuc")),
    ("document_number", re.compile(r"so\s*:?\s*[\d.…_ ]*\s*[-/].*")),
    ("issue_place_date", re.compile(r".{1,60}, ?ngay\b.*\bthang\b.*\bnam\b.*")),
    ("letter_subject", re.compile(r"v/v\b.*")),
    ("addressee", re.compile(r"kinh gui\b.*")),
    ("legal_basis", re.compile(r"can cu\b.*")),
)
HEAD = {"national_header", "party_header", "motto", "document_number", "issue_place_date", "letter_subject"}


@dataclass(frozen=True)
class RoleMatch:
    role: str
    confidence: float
    variant: str | None = None
    reason: str = ""


def fold(text):
    """Bỏ dấu và khoảng trắng thừa để so khớp cả khi gõ sai dấu / Accent-insensitive text for matching."""
    text = normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join("".join(char for char in text if not "\u0300" <= char <= "\u036f").split())


def anchor(text):
    folded = fold(text)
    return next((role for role, pattern in ANCHORS if pattern.fullmatch(folded)), None)


def _is_name(text):
    return bool(NAME.fullmatch(text)) and all(word[0].isupper() for word in text.split())


def classify(blocks):
    """Trả về một RoleMatch cho mỗi đoạn, cùng thứ tự / Return one RoleMatch per block, in order."""
    return _Classifier(blocks).run()


def document_kind(matches):
    """Gợi ý loại văn bản; người dùng vẫn là người chọn / Suggested kind; the user still decides."""
    roles = {match.role for match in matches}
    return "named" if "document_type" in roles else "letter" if roles & {"letter_subject", "addressee"} else None


def suggest_profile(blocks, matches):
    """Gợi ý hệ thống văn bản để cảnh báo chọn nhầm chuẩn / Suggested system, used to warn about a wrong choice."""
    roles = {match.role for match in matches}
    if "party_header" in roles:
        return "hd05"
    if "national_header" not in roles:
        return None
    agency = " ".join(fold(block.text) for block, match in zip(blocks, matches, strict=True) if match.role.startswith("agency"))
    return "qd207" if FRONT.search(agency) else "tt68" if MILITARY.search(agency) else "nd30"


class _Classifier:
    def __init__(self, blocks):
        self.blocks = blocks
        self.text = [normalize("NFC", block.text.strip()) for block in blocks]
        self.found = {index: RoleMatch("empty", 1.0) for index, text in enumerate(self.text) if not text}
        # Dòng chỉ có "-----" hoặc "*" là dấu phân cách / Lines without letters or digits are separators.
        self.found |= {index: RoleMatch("separator", 1.0) for index, text in enumerate(self.text)
                       if text and not any(char.isalnum() for char in text)}
        self.live = [index for index in range(len(blocks)) if index not in self.found]
        self.previous = dict(zip(self.live[1:], self.live))
        self.tail = len(blocks)  # từ "Nơi nhận" trở đi / from the recipient label onwards
        self.layout = set()  # bảng dùng để dàn trang / tables used for page layout

    def run(self):
        self._head()
        self._tail()
        self._appendices()
        self._body()
        return tuple(self.found[index] for index in range(len(self.blocks)))

    # --- Tiện ích / Helpers ---

    def put(self, index, role, confidence, variant=None, reason=""):
        if index not in self.found:
            self.found[index] = RoleMatch(role, confidence, variant, reason)
            return True
        return False

    def at(self, role):
        return next((index for index in sorted(self.found) if self.found[index].role == role), None)

    def following(self, index):
        return [item for item in self.live if item > index]

    def table(self, index):
        cell = self.blocks[index].cell
        return cell[0] if cell else None

    def same_cell(self, left, right):
        return self.blocks[left].cell == self.blocks[right].cell

    def center(self, index):
        return self.blocks[index].format["align"] == "center"

    def upper(self, index):
        return self.blocks[index].case == "upper"

    def bold(self, index):
        return self.blocks[index].uniform("bold") is True

    # --- Phần đầu / Document head ---

    def _head(self):
        kind = None
        start = None
        for index in self.live[:60]:
            role = anchor(self.text[index])
            if role in ("addressee", "legal_basis") or re.match(r"Điều \d", self.text[index]):
                start = index if start is None else start
                break
            if role is None and fold(self.text[index]).rstrip(":") in DOCUMENT_TYPES and (self.upper(index) or self.center(index)):
                kind = start = index
                break
        for index in self.live[:60]:
            if start is not None and index >= start:
                break
            role = self._merged(index) or anchor(self.text[index])
            if role in HEAD and self.at(role) is None:
                self.put(index, role, 1.0)
            elif role == "merged":
                self.put(index, "unknown", 1.0, reason="Nhiều thành phần nằm trong một đoạn")
        anchors = [index for index in self.found if self.found[index].role in HEAD]
        self.head_end = start if start is not None else max(anchors, default=-1) + 1
        self.layout |= {self.table(index) for index in anchors} - {None}
        for index in self.live:
            if index < self.head_end and (role := MARKS.get(fold(self.text[index]))):
                self.put(index, role, 0.9)
        self._agency()
        if kind is not None:
            self.put(kind, "document_type", 1.0 if self.upper(kind) and self.center(kind) else 0.9)
            self._subject(kind)
        # Phần đầu còn sót thì không đoán / Never guess what is left in the head.
        for index in self.live:
            if index < self.head_end:
                self.put(index, "unknown", 1.0, reason="Chưa rõ thành phần ở phần đầu văn bản")

    def _merged(self, index):
        """Phần đầu dàn bằng tab hoặc xuống dòng trong một đoạn / Several components inside one paragraph."""
        pieces = [piece for piece in re.split(r"[\t\n]+", self.text[index]) if piece.strip()]
        roles = [anchor(piece) for piece in pieces]
        tabbed = "\t" in self.text[index] and len(pieces) > 1 and any(roles)
        return "merged" if tabbed or len({role for role in roles if role in HEAD}) > 1 else None

    def _agency(self):
        national = self.at("national_header")
        national = national if national is not None else self.at("party_header")
        number = self.at("document_number")
        cell = self.blocks[national].cell if national is not None else None
        limit = min(self.head_end, number if number is not None else self.head_end)
        lines = [index for index in self.live if index < limit and index not in self.found and self.upper(index)
                 and (cell is None or self.blocks[index].cell and self.blocks[index].cell[0] == cell[0]
                      and self.blocks[index].cell[2] != cell[2])]
        if not lines:
            return
        sure = 0.95 if cell else 0.6
        issuers = 0
        while issuers < len(lines) and self.bold(lines[-1 - issuers]):
            issuers += 1
        if len(lines) > 1 and issuers in (0, len(lines)):
            # Không có ranh giới đậm và không đậm: dòng cuối có thể là cơ quan ban hành / No bold boundary to rely on.
            issuers, sure = 1, 0.6
        issuers = max(issuers, 1)
        for index in lines[:-issuers]:
            self.put(index, "agency_parent", sure)
        for index in lines[-issuers:]:
            self.put(index, "agency_issuer", sure)

    def _subject(self, kind):
        taken = 0
        for index in self.following(kind):
            if (taken == 4 or anchor(self.text[index]) or not self.center(index) or not self.same_cell(kind, index)
                    or taken and self.upper(index)):
                break
            confidence = 0.6 if self.upper(index) else 0.95 if self.bold(index) else 0.8
            taken += self.put(index, "subject", confidence)

    # --- Nơi nhận và chữ ký / Recipients and signature ---

    def _tail(self):
        tail = [index for index in self.live if index >= self.head_end and fold(self.text[index]).startswith("noi nhan")]
        self.tail = tail[0] if tail else self.tail
        labels = [index for index in tail if fold(self.text[index]).rstrip(" :") == "noi nhan"]
        label = labels[0] if labels else None
        if label is not None:
            self.put(label, "recipient", 1.0, "label")
            table = self.table(label)
            self.layout |= {table} - {None}
            for index in self.following(label):
                listed = re.match(r"[-–+]|Lưu\b|Như\b", self.text[index])
                if not self.same_cell(label, index) or table is None and not listed:
                    break
                if DRAFTER.fullmatch(self.text[index]):
                    self.put(index, "drafter_code", 0.9)
                else:
                    self.put(index, "recipient", 0.95 if listed else 0.7, "list")
            if table is not None:
                column = self.blocks[label].cell[2]
                self._signature([index for index in self.live if self.table(index) == table
                                 and self.blocks[index].cell[2] != column], 0.95)
                return
        # Không có bảng ký: chỉ nhận khi có chữ viết tắt quyền hạn / Without a signature table, require TM., KT., ...
        first = next((index for index in reversed(self.live) if index >= self.head_end and index not in self.found
                      and self.table(index) is None and self.upper(index) and AUTHORITY.match(self.text[index])), None)
        if first is not None:
            self._signature([first, *(index for index in self.following(first)[:6] if self.table(index) is None)], 0.6)

    def _signature(self, lines, sure):
        for index in lines:
            text = self.text[index]
            if "\n" in text or "\t" in text or anchor(text) or APPENDIX.fullmatch(text):
                continue
            if self.upper(index):
                role = "signer_authority" if AUTHORITY.match(text) else "signer_role"
            elif RANKS.fullmatch(fold(text)):
                role = "signer_rank"
            elif _is_name(text):
                role = "signer_name"
            else:
                continue
            self.put(index, role, sure)

    # --- Phụ lục / Appendices ---

    def _appendices(self):
        for index in self.live:
            if index < self.head_end or not APPENDIX.fullmatch(self.text[index]) or self.table(index) is not None:
                continue
            if not self.put(index, "appendix", 0.95 if self.center(index) else 0.6, "label"):
                continue
            for item in self.following(index)[:5]:
                if re.match(r"\(?\s*(ban hành )?kèm theo", self.text[item], re.IGNORECASE):
                    self.put(item, "appendix", 0.95, "reference")
                    break
                if not (self.upper(item) and self.center(item)):
                    break
                self.put(item, "appendix", 0.9, "title")

    # --- Nội dung / Body ---

    def _body(self):
        appendix = min((index for index, match in self.found.items() if match.role == "appendix"), default=len(self.blocks))
        titled = None  # nhãn đang chờ tiêu đề ở dòng dưới / label whose title is on the next line
        for index in self.live:
            if index in self.found:
                titled = None
                continue
            role, confidence, variant = self._body_role(index, titled)
            # Vùng ký dàn bằng tab hoặc dấu cách thì không đoán / Never guess in a tab-aligned signature area.
            if self.tail <= index < appendix and role != "table":
                role, confidence, variant = "unknown", 1.0, None
            self.put(index, role, confidence, variant)
            titled = variant[:-6] if variant in ("part_label", "section_label") and confidence == 1.0 else None

    def _body_role(self, index, titled):
        text, folded = self.text[index], fold(self.text[index])
        if self.table(index) is not None:
            # Bảng dữ liệu giữ nguyên định dạng riêng / Data tables keep their own formatting.
            return ("unknown", 1.0, None) if self.table(index) in self.layout else ("table", 1.0, None)
        if titled and self.upper(index):
            return "heading", 0.95, f"{titled}_title"
        for pattern, variant in ((r"(phan|chuong) ([ivxlc]+|\d+|thu \w+)", "part_label"), (r"(muc|tieu muc) ([ivxlc]+|\d+)", "section_label")):
            if match := re.match(pattern + r"\b[.:]?", folded):
                if match.end() == len(folded):
                    return "heading", 1.0, variant
                if self.center(index):
                    return "heading", 0.6, variant  # nhãn và tiêu đề chung một dòng / label and title share a line
        if re.match(r"Điều \d+", text, re.IGNORECASE) and (self.bold(index) or re.match(r"Điều \d+\.", text)):
            return "heading", 0.95 if re.match(r"Điều \d+\.", text) else 0.6, "article"
        role = anchor(text)
        if role == "addressee":
            return role, 1.0, None
        if role == "legal_basis" and self._before_first_article(index):
            return role, 0.95, None
        before = self.found[self.previous[index]].role if index in self.previous else None
        if folded.startswith("theo de nghi") and before == "legal_basis":
            return "legal_basis", 0.8, None
        if text.startswith(("-", "+", "–")):
            return ("addressee", 0.9, None) if before == "addressee" else ("list", 0.9, None)
        if re.match(r"[IVXLC]+(\.\s|\s*[-–]\s*\S)", text) and (self.bold(index) or self.upper(index)):
            return "heading", 0.9, "roman_section"
        if re.match(r"\d+(\.\d+)*(\.?\s|\s*[-–]\s)", text) and self.bold(index) and len(text) <= 150:
            return "heading", 0.85, "clause_title"
        if re.match(r"(bang|hinh|bieu|bieu do|so do) \d", folded) and len(text) <= 200:
            return "caption", 0.9, None
        if self.upper(index) or self.center(index) and len(text) <= 150 or _is_name(text):
            return "unknown", 1.0, None
        return "paragraph", 0.9, None

    def _before_first_article(self, index):
        """Căn cứ chỉ nằm trước phần nội dung / Legal bases only come before the main text."""
        return not any(match.role in ("heading", "paragraph") for item, match in self.found.items() if item < index)
