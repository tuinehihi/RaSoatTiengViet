"""Đo từng thuộc tính của một đoạn và so với quy tắc / Measure one block property against one check.

Kết quả "review" dùng khi XML không đủ để kết luận / "review" means the XML alone cannot settle it.
"""
from dataclasses import dataclass
import re
from unicodedata import normalize

RUN_PROPERTIES = {"size_pt", "bold", "italic"}
SYMBOL_FONTS = re.compile(r"symbol|wingdings|webdings", re.IGNORECASE)
# Điều và khoản thường chỉ đậm phần tiêu đề rồi viết tiếp nội dung / Only the heading part may be bold here.
INLINE_HEADINGS = {"article", "clause_title"}


# Đoạn ngắn hơn mức này chắc chắn chỉ có một dòng ở cỡ 13-14 / Shorter blocks always fit on one line at 13-14 pt.
ONE_LINE = 50


@dataclass(frozen=True)
class Outcome:
    status: str  # pass | fail | review | not_applicable
    observed: object = None
    message: str = ""


@dataclass(frozen=True)
class Context:
    """Vị trí của đoạn trong văn bản / Where the block sits in the document."""
    blocks: tuple
    matches: tuple
    index: int
    tolerance: dict
    reference: float | None = None  # cỡ chữ lời văn cho same_as / body size for same_as

    @property
    def block(self):
        return self.blocks[self.index]

    @property
    def match(self):
        return self.matches[self.index]

    def neighbour(self, step):
        """Đoạn liền kề trong cùng ô hoặc cùng phần thân / Adjacent block in the same cell or body."""
        index = self.index + step
        if 0 <= index < len(self.blocks) and self.blocks[index].cell == self.block.cell:
            return index
        return None


def allowed(name, check, value, tolerance, reference=None):
    """Giá trị có hợp lệ không / Whether a value satisfies the check."""
    slack = tolerance.get("mm", 0) if name.endswith("_mm") else tolerance.get("pt", 0) if name.endswith("_pt") else 0

    def same(expected):
        if type(expected) in (int, float) and type(value) in (int, float):
            return abs(expected - value) <= slack + 1e-6
        return expected.casefold() == value.casefold() if name == "font" else expected == value

    if "same_as" in check:
        return same(reference)
    if "equals" in check:
        return same(check["equals"])
    if "values" in check:
        return any(same(item) for item in check["values"])
    return check.get("min", value) - slack - 1e-6 <= value <= check.get("max", value) + slack + 1e-6


def plain(text):
    return " ".join(normalize("NFC", text).split())


def measure_block(name, check, context):
    """Đo một thuộc tính của đoạn / Measure one property of a block."""
    if "same_as" in check and context.reference is None:
        return Outcome("not_applicable", message="Không có lời văn để so sánh")
    if name in RUN_PROPERTIES:
        return _runs(name, check, context)
    if name in MEASURES:
        return MEASURES[name](name, check, context)
    if name == "case":
        # Dòng không có chữ cái thì không có hoa thường / No letters means no case to check.
        if context.block.case is None:
            return Outcome("not_applicable")
        outcome = _single(name, check, context.block.case, context)
        if outcome.status == "fail" and context.match.role == "recipient" and context.block.case == "upper":
            return Outcome("review", "upper", "Có thể là tên viết tắt")
        return outcome
    return _single(name, check, context.block.format.get(name), context)


def _single(name, check, value, context, message="Không đo được giá trị này từ tệp Word"):
    if value is None:
        return Outcome("review", message=message)
    return Outcome("pass" if allowed(name, check, value, context.tolerance, context.reference) else "fail", value)


def _runs(name, check, context):
    values = context.block.values(name)
    if not values:
        return Outcome("not_applicable")
    observed = values[0] if len(values) == 1 else values
    if None in values:
        return Outcome("review", observed, "Không đo được giá trị này từ tệp Word")
    good = [allowed(name, check, value, context.tolerance, context.reference) for value in values]
    if all(good):
        return Outcome("pass", observed)
    if name == "bold" and any(good) and context.match.variant in INLINE_HEADINGS:
        return Outcome("review", observed, "Tiêu đề và nội dung nằm chung một đoạn")
    return Outcome("fail", observed)


def _align(name, check, context):
    value = context.block.format["align"]
    # Một dòng canh đều hay canh trái nhìn như nhau / A single justified line looks left-aligned.
    if {value, check.get("equals")} == {"left", "justify"} and len(plain(context.block.text)) <= ONE_LINE:
        return Outcome("pass", value)
    return _single(name, check, value, context)


def _indent(name, check, context):
    block, value = context.block, context.block.format["indent_first_mm"]
    outcome = _single(name, check, value, context)
    if outcome.status == "fail" and (block.format["label"] or block.runs and block.runs[0].text.startswith(("\t", "  "))):
        return Outcome("review", value, "Đoạn đánh số tự động hoặc thụt bằng tab, dấu cách")
    return outcome


def _line_spacing(name, check, context):
    form = context.block.format
    if form["line_rule"] != "auto":
        rule = "Exactly" if form["line_rule"] == "exact" else "At least"
        return Outcome("review", f"{rule} {form['line_pt']} pt", "Giãn dòng theo pt không so trực tiếp được với số dòng")
    return _single(name, check, form["line_spacing"], context)


def _gap(first, second, name, check, context):
    """Khoảng cách giữa hai đoạn / Gap between two blocks.

    Word có thể cộng hoặc lấy số lớn hơn tùy chế độ tương thích, nên chỉ kết luận khi cả hai cách cho cùng kết quả.
    Word may add the two values or keep the larger one, so conclude only when both readings agree.
    """
    after, before = context.blocks[first].format, context.blocks[second].format
    same_style = after["style"] == before["style"]
    left = 0 if after["contextual"] and same_style else after["after_pt"]
    right = 0 if before["contextual"] and same_style else before["before_pt"]
    if left is None or right is None:
        return Outcome("review", message="Khoảng cách tự động của Word không quy ra pt được")
    readings = {max(left, right), left + right}
    results = {allowed(name, check, value, context.tolerance) for value in readings}
    if len(results) > 1:
        return Outcome("review", max(left, right), "Khoảng cách phụ thuộc chế độ tương thích của Word")
    return Outcome("pass" if results == {True} else "fail", max(left, right))


def _gap_after(name, check, context):
    after = context.neighbour(1)
    if after is None or context.matches[after].role not in ("paragraph", "list", "heading"):
        return Outcome("not_applicable")
    return _gap(context.index, after, name, check, context)


def _gap_before(name, check, context):
    before = context.neighbour(-1)
    return Outcome("not_applicable") if before is None else _gap(before, context.index, name, check, context)


def _text(name, check, context):
    text = plain(context.block.text)
    return Outcome("pass" if allowed(name, check, text, context.tolerance) else "fail", text)


def _pattern(name, check, context):
    text = plain(context.block.text)
    if re.search(check["equals"], text):
        return Outcome("pass", text)
    role = context.match.role
    # Bản thảo chờ điền số, ngày thì chưa phải lỗi / A draft waiting for its number or date is not wrong yet.
    unfilled = (role == "document_number" and not re.search(r"\d", re.split(r"[/-]", text)[0])
                or role == "issue_place_date" and not re.search(r"ngày \d+ tháng \d+ năm \d+", text))
    return Outcome("review", text, "Chưa điền đủ số hoặc ngày tháng") if unfilled else Outcome("fail", text)


def _line_below(name, check, context):
    after = context.neighbour(1)
    if after is not None and context.matches[after].role == context.match.role:
        return Outcome("not_applicable")  # chỉ dòng cuối của thành phần cần đường kẻ / only the last line needs it
    if context.block.format["border_bottom"]:
        return Outcome("pass", True)
    # Đường kẻ thường là hình neo ở đoạn khác cùng bảng / The rule is often a shape anchored in a nearby block.
    cell = context.block.cell
    near = [block for index, block in enumerate(context.blocks) if block.has_drawing
            and (abs(index - context.index) <= 3 or cell and block.cell and block.cell[0] == cell[0])]
    if near:
        return Outcome("review", message="Có hình vẽ gần đó, cần xem trong Word có phải đường kẻ không")
    return Outcome("fail", False)


def _line_ratio(name, check, context):
    if context.block.format["border_bottom"]:
        return Outcome("review", message="Độ dài đường kẻ không đo được từ tệp Word")
    return Outcome("not_applicable")


def _position(name, check, context):
    cell = context.block.cell
    if cell is None:
        return Outcome("review", message="Vị trí hiển thị cần xem trong Word")
    last = max(block.cell[2] for block in context.blocks if block.cell and block.cell[:2] == cell[:2])
    if cell[1] == 0 and cell[2] == last and last > 0:
        return Outcome("pass", "top_right")
    return Outcome("review", message="Vị trí hiển thị cần xem trong Word")


def _number_format(name, check, context):
    match = re.match(r"\D*?\b([IVXLC]+|\d+)\b", re.sub(r"^\S+( mục)?", "", plain(context.block.text), flags=re.IGNORECASE))
    if match is None:
        labels = [item for item in context.matches if (item.role, item.variant) == ("appendix", "label")]
        if context.match.role == "appendix" and len(labels) < 2:
            return Outcome("not_applicable")
        return Outcome("fail", message="Chưa có số thứ tự")
    value = "decimal" if match[1].isdigit() else "upperRoman"
    return Outcome("pass" if value == check["equals"] else "fail", value)


MEASURES = {"align": _align, "indent_first_mm": _indent, "line_spacing": _line_spacing, "paragraph_gap_pt": _gap_after,
            "gap_before_pt": _gap_before, "text": _text, "pattern": _pattern, "line_below": _line_below,
            "line_ratio": _line_ratio, "position": _position, "number_format": _number_format}


def measure_typeface(name, check, block, exceptions, role, tolerance):
    """Phông và màu, bỏ qua các ngoại lệ đã khai báo / Font and color, honouring declared exceptions."""
    if name == "color" and "urgency_mark" in exceptions and role == "urgency_mark":
        return Outcome("not_applicable")
    values = set()
    for run in block.runs:
        if not run.text.strip() or name == "color" and run.hyperlink and "hyperlink" in exceptions:
            continue
        found = {run.format["color"]} if name == "color" else run.fonts
        values |= {value for value in found if not ("symbol_font" in exceptions and name == "font" and value
                                                    and SYMBOL_FONTS.search(value))}
    if not values:
        return Outcome("not_applicable")
    observed = sorted(value for value in values if value)
    observed = observed[0] if len(observed) == 1 else observed
    if not all(allowed(name, check, value, tolerance) for value in values if value):
        return Outcome("fail", observed)
    return Outcome("review", observed or None, "Phông theo theme không xác định được") if None in values else Outcome("pass", observed)
