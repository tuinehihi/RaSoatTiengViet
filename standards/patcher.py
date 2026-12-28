"""Sửa định dạng ngay trong XML của bản sao trong bộ nhớ / Patch formatting inside the XML of an in-memory copy.

Chỉ thêm định dạng trực tiếp vào đúng đoạn, chữ hoặc section có lỗi; không đụng style, chữ và các phần khác.
Only direct formatting on the faulty block, run or section is written; styles, text and other parts stay untouched.
"""
from copy import copy, deepcopy
from io import BytesIO
from zipfile import ZipFile

from lxml import etree

from standards.effective_format import TWIPS_PER_MM
from standards.measure import SYMBOL_FONTS, allowed
from standards.ooxml_package import Package, PackageError, q

# Word yêu cầu các phần tử con đúng thứ tự này / Word requires children in this schema order.
PPR = {q(name): rank for rank, name in enumerate((
    "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs "
    "suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd "
    "snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc textDirection textAlignment "
    "textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange").split())}
RPR = {q(name): rank for rank, name in enumerate((
    "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid vanish "
    "webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang "
    "eastAsianLayout specVanish oMath rPrChange").split())}
JC = {"justify": "both", "center": "center", "left": "left", "right": "right"}
# Những gì bộ sửa được phép đổi; mọi thứ khác phải giữ nguyên / All the patcher may change; the rest must stay equal.
EDITABLE = {"rPr": ("rFonts", "b", "bCs", "i", "iCs", "color", "sz", "szCs"),
            "pPr": ("spacing", "ind", "contextualSpacing", "jc"), "sectPr": ("pgMar",)}


def patch(model, rules, tolerance, issues):
    """Sửa trên cây XML của model và trả về nội dung DOCX mới / Patch the model's own trees and return new DOCX bytes.

    model phải được đọc riêng cho lần sửa này vì cây XML bị thay đổi.
    The model must be read just for this call, because its trees are modified.
    """
    parts, blocks = set(), {block.id: block for block in model.blocks}
    for issue in issues:
        rule, place = rules[issue.rule_id], issue.location
        if "block_id" in place:
            _block(blocks[place["block_id"]], rule, tolerance, issue)
        elif issue.role == "section":
            _margin(model.sections[place["section"]], issue)
        elif issue.role == "page_number":
            _page_number(model.sections[place["section"]], issue)
        parts.add(place["part"])
    data = _rebuild(model.package, parts)
    check_content(model.package, data)
    return data


# --- Ghi XML / Writing XML ---

def _put(parent, name, order, **attributes):
    """Tạo hoặc cập nhật phần tử đúng vị trí; None là xóa thuộc tính / Upsert in schema order; None drops an attribute."""
    node = parent.find(q(name))
    if node is None:
        node = parent.makeelement(q(name), nsmap=parent.nsmap)
        rank = order[q(name)]
        parent.insert(next((at for at, child in enumerate(parent) if order.get(child.tag, 99) > rank), len(parent)), node)
    for key, value in attributes.items():
        if value is None:
            node.attrib.pop(q(key), None)
        else:
            node.set(q(key), str(value))
    return node


def _properties(node, name):
    """rPr của run hoặc pPr của đoạn, luôn là phần tử đầu / Properties are always the first child."""
    found = node.find(q(name))
    if found is None:
        found = node.makeelement(q(name), nsmap=node.nsmap)
        node.insert(0, found)
    return found


def _write_run(rpr, name, value):
    if name == "size_pt":
        for tag in ("sz", "szCs"):
            _put(rpr, tag, RPR, val=round(value * 2))
    elif name in ("bold", "italic"):
        for tag in ("b", "bCs") if name == "bold" else ("i", "iCs"):
            _put(rpr, tag, RPR, val=None if value else 0)
    elif name == "color":
        _put(rpr, "color", RPR, val=value, themeColor=None, themeTint=None, themeShade=None)
    else:
        _put(rpr, "rFonts", RPR, ascii=value, hAnsi=value, cs=value, asciiTheme=None, hAnsiTheme=None, cstheme=None)


def _write_paragraph(p, name, value):
    ppr = _properties(p, "pPr")
    if name == "align":
        _put(ppr, "jc", PPR, val=JC[value])
    elif name == "indent_first_mm":
        _put(ppr, "ind", PPR, firstLine=round(value * TWIPS_PER_MM), firstLineChars=None, hanging=None, hangingChars=None)
    elif name == "line_spacing":
        _put(ppr, "spacing", PPR, line=round(value * 240), lineRule="auto")
    else:
        _put(ppr, "spacing", PPR, after=round(value * 20), afterAutospacing=None, afterLines=None)


# --- Từng loại lỗi / Each kind of issue ---

def _block(block, rule, tolerance, issue):
    name, value = issue.property, issue.suggested
    if name in ("align", "indent_first_mm", "line_spacing", "paragraph_gap_pt"):
        _write_paragraph(block.node, name, value)
        if name == "paragraph_gap_pt" and block.format["contextual"]:
            # Word bỏ khoảng cách giữa hai đoạn cùng style khi bật cờ này / This flag drops the gap we just set.
            _put(block.node.find(q("pPr")), "contextualSpacing", PPR, val=0)
        return
    check, exceptions = rule["checks"][name], rule.get("exceptions", ())
    visible = [run for run in block.runs if run.text.strip()]
    wrong = [run for run in visible if _wrong(run, name, check, exceptions, tolerance, issue.expected.get("equals"))]
    for run in wrong:
        _write_run(_properties(run.node, "rPr"), name, value)
    if block.format["label"] and len(wrong) == len(visible):
        # Nhãn đánh số tự động lấy định dạng của dấu đoạn / Automatic labels follow the paragraph mark.
        ppr = _properties(block.node, "pPr")
        _write_run(_put(ppr, "rPr", PPR), name, value)


def _wrong(run, name, check, exceptions, tolerance, reference):
    """Chỉ sửa phần chữ sai, giữ nguyên phần đã đúng / Touch only the runs that are wrong."""
    if name == "font":
        if any(font and SYMBOL_FONTS.search(font) for font in run.fonts):
            return False
        return any(font and not allowed(name, check, font, tolerance) for font in run.fonts)
    if name == "color" and run.hyperlink and "hyperlink" in exceptions:
        return False
    return not allowed(name, check, run.format[name], tolerance, reference)


def _margin(section, issue):
    side = issue.property.removeprefix("margin_").removesuffix("_mm")
    node = section.node.find(q("pgMar"))
    # Lề âm là lề cố định của Word, giữ nguyên dấu / A negative margin is a fixed one; keep its sign.
    sign = -1 if node.get(q(side)).startswith("-") else 1
    node.set(q(side), str(sign * round(issue.suggested * TWIPS_PER_MM)))


def _page_number(section, issue):
    for number in section.page_numbers:
        if number.part != issue.location["part"] or number.page == "first":
            continue
        if issue.property != "align":
            for r in number.runs:
                _write_run(_properties(r, "rPr"), issue.property, issue.suggested)
            continue
        frame = number.paragraph.find(f"{q('pPr')}/{q('framePr')}")
        if frame is not None and frame.get(q("xAlign")):
            frame.set(q("xAlign"), issue.suggested)
        elif not any(True for _ in number.paragraph.iter(q("tab"), q("ptab"))):
            _write_paragraph(number.paragraph, "align", issue.suggested)
        # Số trang canh bằng tab thì để người dùng tự sửa; kiểm tra lại sẽ báo chưa sửa được.
        # Tab-aligned numbers are left to the user; the re-check reports them as not fixed.


# --- Đóng gói và bảo toàn / Packaging and preservation ---

def _rebuild(package, parts):
    """Chép nguyên mọi phần, chỉ thay các phần đã sửa / Copy every entry, replacing only the patched parts."""
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for info in package.archive.infolist():
            content = package.archive.read(info)
            if info.filename in parts:
                content = etree.tostring(package.xml(info.filename).getroottree(), xml_declaration=True,
                                         encoding="UTF-8", standalone=True)
            archive.writestr(copy(info), content)
    return buffer.getvalue()


def _skeleton(root):
    """XML sau khi bỏ những thuộc tính được phép đổi / The XML without the properties that may change."""
    root = deepcopy(root)
    for holder, names in EDITABLE.items():
        for node in list(root.iter(q(holder))):
            for name in names:
                for child in node.findall(q(name)):
                    node.remove(child)
    for frame in root.iter(q("framePr")):
        frame.attrib.pop(q("xAlign"), None)
    for holder in ("rPr", "pPr"):
        for node in list(root.iter(q(holder))):
            if not len(node) and not node.attrib:
                node.getparent().remove(node)
    return etree.tostring(root, method="c14n")


def check_content(source, data):
    """Chặn lưu nếu có gì ngoài định dạng bị đổi / Refuse the result if anything but formatting changed."""
    before, after = Package(source.path, source.data), Package(source.path, data)
    same = [info.filename for info in before.archive.infolist()] == [info.filename for info in after.archive.infolist()]
    for name in before.names if same else ():
        if before.archive.read(name) != after.archive.read(name) and _skeleton(before.xml(name)) != _skeleton(after.xml(name)):
            same = False
    if not same:
        raise PackageError("Bản hiệu chỉnh làm thay đổi nội dung ngoài định dạng nên đã bị hủy.")
