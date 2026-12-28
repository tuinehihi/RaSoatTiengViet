"""Dựng mô hình section và đoạn văn kèm định dạng hiệu lực / Build sections and blocks with effective formatting."""
from dataclasses import dataclass, field
import re

from standards.effective_format import FormatResolver, to_mm
from standards.ooxml_package import MC, R, Package, child_value, is_on, number, q

# Vỏ bọc trong suốt quanh đoạn hoặc chữ / Transparent wrappers around blocks or runs.
WRAPPERS = {q(name) for name in ("sdt", "sdtContent", "ins", "moveTo", "customXml", "smartTag", "hyperlink", "fldSimple", "dir", "bdo")}
PAGE_FIELD = re.compile(r"(?<![A-Z])PAGE(?![A-Z])", re.IGNORECASE)


@dataclass(frozen=True)
class Run:
    text: str
    format: dict
    hyperlink: bool = False
    symbol: bool = False
    node: object = field(default=None, repr=False, compare=False)

    @property
    def fonts(self):
        """Phông thật sự dùng: ASCII và chữ có dấu có thể khác nhau / ASCII and accented letters may use different fonts."""
        letters = [char for char in self.text if not char.isspace()]
        return {self.format["ascii" if char < "\x80" else "hansi"] for char in letters}


@dataclass(frozen=True)
class Block:
    number: int
    section: int
    runs: tuple
    format: dict
    cell: tuple | None = None  # (bảng, hàng, cột) / (table, row, column)
    has_drawing: bool = False
    uncertain: bool = False
    node: object = field(default=None, repr=False, compare=False)

    @property
    def id(self):
        return f"p-{self.number}"

    @property
    def text(self):
        """Chữ hiển thị, gồm nhãn đánh số mẫu / Visible text with a sample of the automatic label."""
        body = "".join(run.text for run in self.runs)
        return f"{self.format['label']} {body}" if self.format["label"] and body.strip() else body

    def values(self, name):
        """Các giá trị khác nhau trên phần chữ nhìn thấy / Distinct values across the visible text."""
        found = []
        for run in self.runs:
            if run.text.strip() and run.format[name] not in found:
                found.append(run.format[name])
        return found

    def uniform(self, name):
        """Giá trị duy nhất, hoặc None nếu trộn lẫn / The single value, or None when mixed."""
        values = self.values(name)
        return values[0] if len(values) == 1 else None

    @property
    def case(self):
        letters = [char.isupper() or run.format["caps"] for run in self.runs for char in run.text if char.isalpha()]
        return None if not letters else "upper" if all(letters) else "lower"


@dataclass(frozen=True)
class PageNumber:
    position: str  # header | footer
    page: str  # default | first | even
    align: str | None
    format: dict
    part: str = ""
    paragraph: object = field(default=None, repr=False, compare=False)
    runs: tuple = field(default=(), repr=False, compare=False)


@dataclass(frozen=True)
class Section:
    index: int
    width_mm: float | None
    height_mm: float | None
    orientation: str
    margins: dict
    first_page_differs: bool
    number_start: int | None
    number_format: str
    page_numbers: tuple
    node: object = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class DocumentModel:
    package: Package
    sections: tuple
    blocks: tuple
    even_pages_differ: bool
    mirror_margins: bool
    notes: tuple = ()


def inspect_document(path, data=None):
    """Đọc DOCX thành mô hình chỉ đọc / Read a DOCX into a read-only model."""
    package = Package(path, data)
    resolver = FormatResolver(package)
    body = package.document.find(q("body"))
    settings = package.related("settings")

    def setting(name):
        node = settings.find(q(name)) if settings is not None else None
        return node is not None and is_on(node)

    blocks, sections, inherited = [], [], {}
    for p, cell, table_style in _walk(body):
        section = p.find(f"{q('pPr')}/{q('sectPr')}")
        blocks.append(_block(p, len(blocks) + 1, len(sections), cell, table_style, resolver))
        if section is not None:
            sections.append(_section(section, len(sections), inherited, package, resolver))
    if (last := body.find(q("sectPr"))) is not None:
        sections.append(_section(last, len(sections), inherited, package, resolver))
    notes = []
    if package.signed:
        notes.append("Tài liệu có chữ ký số. Bản hiệu chỉnh sẽ không còn giá trị xác thực của chữ ký gốc.")
    if any(True for _ in body.iter(q("ins"), q("del"), q("moveFrom"), q("moveTo"))):
        notes.append("Tài liệu còn thay đổi đang theo dõi (Track Changes). Kết quả tính theo bản đã chấp nhận.")
    if any(True for _ in body.iter(q("txbxContent"))):
        notes.append("Chữ trong hộp văn bản chưa được kiểm tra thể thức.")
    return DocumentModel(package, tuple(sections), tuple(blocks), setting("evenAndOddHeaders"),
                         setting("mirrorMargins"), tuple(notes))


def _walk(container, cell=None, table_style=None, counter=None):
    """Duyệt đoạn theo thứ tự, gồm cả ô bảng / Paragraphs in document order, table cells included."""
    counter = counter if counter is not None else [0]
    for node in container:
        if node.tag == q("p"):
            yield node, cell, table_style
        elif node.tag == q("tbl"):
            table, counter[0] = counter[0], counter[0] + 1
            style = child_value(node.find(q("tblPr")), "tblStyle") or ""
            for row, tr in enumerate(_unwrap(node, q("tr"))):
                for column, tc in enumerate(_unwrap(tr, q("tc"))):
                    yield from _walk(tc, (table, row, column), style, counter)
        elif node.tag in WRAPPERS:
            yield from _walk(node, cell, table_style, counter)


def _unwrap(container, tag):
    for node in container:
        if node.tag == tag:
            yield node
        elif node.tag in WRAPPERS:
            yield from _unwrap(node, tag)


def _runs(container, hyperlink=False):
    """Các run còn hiệu lực, bỏ phần đã xóa / Live runs, skipping deleted text."""
    for node in container:
        if node.tag == q("r"):
            yield node, hyperlink
        elif node.tag in WRAPPERS:
            yield from _runs(node, hyperlink or node.tag == q("hyperlink"))


def _run_text(r):
    text = []
    for node in r:
        if node.tag == q("t"):
            text.append(node.text or "")
        elif node.tag in (q("tab"), q("ptab")):
            text.append("\t")
        elif node.tag == q("cr") or node.tag == q("br") and node.get(q("type")) in (None, "textWrapping"):
            text.append("\n")
        elif node.tag == q("noBreakHyphen"):
            text.append("-")
    return "".join(text)


def _block(p, index, section, cell, table_style, resolver):
    style = child_value(p.find(q("pPr")), "pStyle")
    runs = []
    for r, hyperlink in _runs(p):
        symbol = r.find(q("sym")) is not None
        text = _run_text(r)
        if not text and not symbol:
            continue
        form = resolver.run(r, style, table_style)
        if not form["hidden"]:
            runs.append(Run(text, form, hyperlink, symbol, r))
    drawing = any(True for _ in p.iter(q("drawing"), q("pict")))
    uncertain = table_style is not None and resolver.conditional_table(table_style)
    return Block(index, section, tuple(runs), resolver.paragraph(p, table_style), cell, drawing, uncertain, p)


def _section(node, index, inherited, package, resolver):
    size, margin, numbers = (node.find(q(name)) for name in ("pgSz", "pgMar", "pgNumType"))

    def measure(source, name):
        value = number(source.get(q(name))) if source is not None else None
        # Lề âm nghĩa là cố định, giá trị vẫn là độ lớn / A negative margin is a fixed one; its size still counts.
        return to_mm(abs(value)) if value is not None else None

    # Section không khai báo header/footer thì dùng của section trước / Undeclared headers link to the previous section.
    relations = package.relationships(package.main)
    for position in ("header", "footer"):
        for reference in node.iterchildren(q(f"{position}Reference")):
            target = relations.get(reference.get(f"{{{R}}}id"))
            inherited[position, reference.get(q("type"), "default")] = target[1] if target else None
    page_numbers = []
    for (position, page), part in inherited.items():
        root = package.xml(part) if part else None
        if root is not None:
            page_numbers += _page_numbers(root, position, page, part, resolver)
    title = node.find(q("titlePg"))
    start = number(numbers.get(q("start"))) if numbers is not None else None
    width, height = measure(size, "w"), measure(size, "h")
    landscape = size is not None and size.get(q("orient")) == "landscape" or None not in (width, height) and width > height
    return Section(index, width, height, "landscape" if landscape else "portrait",
                   {name: measure(margin, name) for name in ("top", "bottom", "left", "right", "header", "footer", "gutter")},
                   title is not None and is_on(title), None if start is None else int(start),
                   (numbers.get(q("fmt")) if numbers is not None else None) or "decimal", tuple(page_numbers), node)


def _page_numbers(root, position, page, part, resolver):
    """Tìm trường PAGE, không nhầm với chữ số gõ tay / Find PAGE fields, never hand-typed digits."""
    for p in root.iter(q("p")):
        parents = list(p.iterancestors())
        if any(parent.tag == f"{{{MC}}}Fallback" for parent in parents):
            continue
        # Chỉ lấy trường thuộc chính đoạn này, không lấy của hộp văn bản lồng bên trong / Own fields only.
        own = [node for node in p.iter(q("instrText"), q("fldSimple")) if next(node.iterancestors(q("p"))) is p]
        source = next((node for node in own if PAGE_FIELD.search(
            node.get(q("instr")) or "" if node.tag == q("fldSimple") else node.text or "")), None)
        if source is None:
            continue
        run = source.find(f".//{q('r')}") if source.tag == q("fldSimple") else source.getparent()
        style = child_value(p.find(q("pPr")), "pStyle")
        frame = p.find(f"{q('pPr')}/{q('framePr')}")
        tabs = [node for r, _ in _runs(p) for node in r if node.tag in (q("tab"), q("ptab"))]
        align = resolver.paragraph(p)["align"]
        if frame is not None and frame.get(q("xAlign")):
            align = frame.get(q("xAlign"))
        elif any(parent.tag == q("txbxContent") for parent in parents):
            align = None
        elif tabs:
            # Canh bằng tab thì chỉ chắc chắn với ptab / Only an alignment tab is conclusive.
            align = tabs[-1].get(q("alignment")) if len(tabs) == 1 else None
        yield PageNumber(position, page, align, resolver.run(run, style) if run is not None else {}, part, p,
                         _field_runs(p, source))


def _field_runs(p, source):
    """Các run của riêng trường PAGE, không gồm chữ bên cạnh / Runs of the PAGE field only, not the text around it."""
    if source.tag == q("fldSimple"):
        return tuple(source.iter(q("r")))
    runs, begins = [r for r, _ in _runs(p)], []
    if source.getparent() not in runs:
        return ()
    at = runs.index(source.getparent())
    for index, r in enumerate(runs):
        for mark in r.iterchildren(q("fldChar")):
            if mark.get(q("fldCharType")) == "begin":
                begins.append(index)
            elif mark.get(q("fldCharType")) == "end" and begins and (begin := begins.pop()) <= at <= index:
                return tuple(runs[begin:index + 1])
    return (runs[at],)
