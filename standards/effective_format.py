"""Tính định dạng hiệu lực sau kế thừa / Resolve effective formatting after inheritance.

Thứ tự: docDefaults → table style → paragraph style → character style → định dạng trực tiếp; numbering chèn
ngay trước lớp khai báo nó. Giá trị None nghĩa là không xác định được từ XML, không phải là sai.
Order: docDefaults → table style → paragraph style → character style → direct; numbering is applied just before
the layer that declares it. None means "cannot be determined from the XML", never "wrong".
"""
import re

from standards.ooxml_package import A, child_value, is_on, number, q

TWIPS_PER_MM = 1440 / 25.4
ALIGN = {"start": "left", "end": "right", "both": "justify"}
TOGGLES = {"b": "bold", "i": "italic", "caps": "caps"}
# Dạng số mẫu để nhận diện nhãn tự động như "Điều 1." / Sample digits used to rebuild automatic labels.
SAMPLE = {"decimal": "1", "decimalZero": "01", "upperRoman": "I", "lowerRoman": "i", "upperLetter": "A", "lowerLetter": "a"}


def to_mm(twips):
    return None if twips is None else round(twips / TWIPS_PER_MM, 2)


class FormatResolver:
    def __init__(self, package):
        styles = package.related("styles")
        self.styles, self.default_style = {}, {}
        self.doc_ppr = self.doc_rpr = None
        if styles is not None:
            self.doc_ppr = styles.find(f"{q('docDefaults')}/{q('pPrDefault')}/{q('pPr')}")
            self.doc_rpr = styles.find(f"{q('docDefaults')}/{q('rPrDefault')}/{q('rPr')}")
            for style in styles.iterchildren(q("style")):
                kind, style_id = style.get(q("type"), "paragraph"), style.get(q("styleId"))
                self.styles[kind, style_id] = style
                if style.get(q("default"), "0") in ("1", "true", "on"):
                    self.default_style[kind] = style_id
        numbering = package.related("numbering")
        self.nums, self.abstracts = {}, {}
        if numbering is not None:
            self.nums = {node.get(q("numId")): node for node in numbering.iterchildren(q("num"))}
            self.abstracts = {node.get(q("abstractNumId")): node for node in numbering.iterchildren(q("abstractNum"))}
        self.theme = {}
        theme = package.related("theme")
        if theme is not None:
            for kind in ("major", "minor"):
                latin = theme.find(f".//{{{A}}}{kind}Font/{{{A}}}latin")
                if latin is not None and latin.get("typeface"):
                    self.theme[kind] = latin.get("typeface")

    # --- Chuỗi style / Style chains ---

    def chain(self, kind, style_id):
        """Từ style gốc tới style đang dùng / From the base style to the used style."""
        if (kind, style_id) not in self.styles:
            style_id = self.default_style.get(kind)
        found, seen = [], set()
        while (kind, style_id) in self.styles and style_id not in seen:
            seen.add(style_id)
            style = self.styles[kind, style_id]
            found.append(style)
            style_id = child_value(style, "basedOn")
        return found[::-1]

    def conditional_table(self, table_style):
        """Style bảng có định dạng riêng theo hàng hoặc cột / The table style formats some rows or columns differently."""
        # shortcut: chỉ đánh dấu không chắc, chưa tính theo tblLook, nâng cấp khi văn bản thật cần tới.
        return any(part.find(q(name)) is not None for style in self.chain("table", table_style)
                   for part in style.iterchildren(q("tblStylePr")) for name in ("pPr", "rPr"))

    # --- Numbering ---

    def level(self, num_id, level, styles=()):
        """Cấp numbering đang dùng, gồm phần ghi đè / The numbering level in use, including overrides."""
        num = self.nums.get(num_id)
        if num is None:
            return None
        abstract = self.abstracts.get(child_value(num, "abstractNumId"))
        link = child_value(abstract, "numStyleLink")
        if link and (style := self.styles.get(("numbering", link))) is not None:
            linked = self.nums.get(child_value(style.find(f"{q('pPr')}/{q('numPr')}"), "numId"))
            abstract = self.abstracts.get(child_value(linked, "abstractNumId"))
        levels = list(abstract.iterchildren(q("lvl"))) if abstract is not None else []
        if level is None:
            # Style khai báo numId mà không có cấp thì tìm theo pStyle / Match by pStyle when no level is given.
            names = {style.get(q("styleId")) for style in styles}
            level = next((node.get(q("ilvl")) for node in levels if child_value(node, "pStyle") in names), "0")
        for override in num.iterchildren(q("lvlOverride")):
            if override.get(q("ilvl")) == level and (node := override.find(q("lvl"))) is not None:
                return node, levels
        node = next((node for node in levels if node.get(q("ilvl")) == level), None)
        return (node, levels) if node is not None else None

    @staticmethod
    def label(node, levels):
        """Nhãn mẫu và kiểu số, ví dụ ("Điều 1.", "decimal") / Sample label and number format."""
        formats = {item.get(q("ilvl")): child_value(item, "numFmt") or "decimal" for item in levels}
        own = child_value(node, "numFmt") or "decimal"
        formats[node.get(q("ilvl"))] = own
        if own == "bullet":
            return "-", own
        if own == "none":
            return "", own
        text = child_value(node, "lvlText") or ""
        return re.sub(r"%([1-9])", lambda m: SAMPLE.get(formats.get(str(int(m[1]) - 1)), "1"), text), own

    # --- Đoạn văn / Paragraphs ---

    def paragraph(self, p, table_style=None):
        direct = p.find(q("pPr"))
        styles = self.chain("paragraph", child_value(direct, "pStyle"))
        tables = self.chain("table", table_style) if table_style is not None else []
        layers = [self.doc_ppr, *(style.find(q("pPr")) for style in tables + styles), direct]
        layers = [layer for layer in layers if layer is not None]
        num_id = level = source = None
        for layer in layers:
            node = layer.find(q("numPr"))
            if node is not None:
                if (value := child_value(node, "numId")) is not None:
                    num_id, source = value, layer
                if (value := child_value(node, "ilvl")) is not None:
                    level = value
        numbered = self.level(num_id, level, styles) if num_id not in (None, "0") else None
        props = {}
        for layer in layers:
            if numbered and layer is source and (base := numbered[0].find(q("pPr"))) is not None:
                _merge_paragraph(props, base)
            _merge_paragraph(props, layer)
        result = _paragraph_result(props)
        result["label"], result["number_format"] = self.label(*numbered) if numbered else ("", None)
        result["style"] = styles[-1].get(q("styleId")) if styles else None
        return result

    # --- Chữ / Runs ---

    def run(self, r, paragraph_style=None, table_style=None):
        direct = r.find(q("rPr"))
        groups = [self.chain("table", table_style) if table_style is not None else [],
                  self.chain("paragraph", paragraph_style), self.chain("character", child_value(direct, "rStyle"))]
        groups = [[part for style in group if (part := style.find(q("rPr"))) is not None] for group in groups]
        state = {"ascii": "Times New Roman", "hAnsi": "Times New Roman", "sz": "20", "color": "auto", "vanish": False}
        for layer in (self.doc_rpr, *(part for group in groups for part in group), direct):
            if layer is not None:
                self._merge_run(state, layer)
        size = number(state["sz"])
        color = state["color"].upper()
        result = {"size_pt": None if size is None else size / 2, "color": "000000" if color == "AUTO" else color,
                  "ascii": state["ascii"], "hansi": state["hAnsi"], "hidden": state["vanish"]}
        for tag, name in TOGGLES.items():
            result[name] = self._toggle(tag, groups, direct)
        return result

    def _toggle(self, tag, groups, direct):
        """Đậm, nghiêng, in hoa: trực tiếp là tuyệt đối, giữa các loại style là XOR / Direct wins; style kinds XOR."""
        if direct is not None and (node := direct.find(q(tag))) is not None:
            return is_on(node)
        if self.doc_rpr is not None and (node := self.doc_rpr.find(q(tag))) is not None and is_on(node):
            return True
        value = False
        for group in groups:
            nodes = [node for part in group if (node := part.find(q(tag))) is not None]
            value ^= bool(nodes) and is_on(nodes[-1])
        return value

    def _merge_run(self, state, layer):
        fonts = layer.find(q("rFonts"))
        if fonts is not None:
            for name in ("ascii", "hAnsi"):
                theme = fonts.get(q(f"{name}Theme"))
                if theme:
                    # Theme có ưu tiên cao hơn tên phông trong cùng phần tử / A theme beats a literal name here.
                    state[name] = self.theme.get(theme[:5]) if theme.endswith(("Ascii", "HAnsi")) else None
                elif fonts.get(q(name)):
                    state[name] = fonts.get(q(name))
        for name in ("sz", "color"):
            if (value := child_value(layer, name)) is not None:
                state[name] = value
        if (node := layer.find(q("vanish"))) is not None:
            state["vanish"] = is_on(node)


def _merge_paragraph(props, ppr):
    """Gộp từng thuộc tính, vì w:ind và w:spacing kế thừa theo từng attribute / Merge attribute by attribute."""
    if (value := child_value(ppr, "jc")) is not None:
        props["jc"] = value
    for tag in ("ind", "spacing"):
        node = ppr.find(q(tag))
        if node is None:
            continue
        values = {name.rsplit("}", 1)[-1]: value for name, value in node.attrib.items()}
        # Thụt vào và thụt treo loại trừ nhau / First-line and hanging indents replace each other.
        if {"firstLine", "firstLineChars"} & values.keys():
            props.pop("hanging", None), props.pop("hangingChars", None)
        if {"hanging", "hangingChars"} & values.keys():
            props.pop("firstLine", None), props.pop("firstLineChars", None)
        props.update(values)
    if (border := ppr.find(q("pBdr"))) is not None:
        bottom = border.find(q("bottom"))
        props["border_bottom"] = bottom is not None and bottom.get(q("val")) not in (None, "nil", "none")
    if (node := ppr.find(q("contextualSpacing"))) is not None:
        props["contextual"] = is_on(node)


def _paragraph_result(props):
    chars = number(props.get("firstLineChars")) or number(props.get("hangingChars"))
    first = number(props["firstLine"]) if "firstLine" in props else -(number(props.get("hanging", 0)) or 0)
    rule = props.get("lineRule", "auto")
    line = number(props.get("line", 240))

    def gap(side):
        # Giãn tự động hoặc theo dòng thì không quy ra pt được / Auto or line-based gaps have no fixed pt value.
        auto = props.get(f"{side}Autospacing", "0") not in ("0", "false", "off")
        value = number(props.get(side, 0))
        return None if auto or number(props.get(f"{side}Lines")) or value is None else value / 20

    return {
        "align": ALIGN.get(props.get("jc"), props.get("jc", "left")),
        "indent_first_mm": None if chars else to_mm(first),
        "line_rule": rule,
        "line_spacing": round(line / 240, 3) if rule == "auto" and line is not None else None,
        "line_pt": line / 20 if rule != "auto" and line is not None else None,
        "before_pt": gap("before"), "after_pt": gap("after"),
        "contextual": props.get("contextual", False), "border_bottom": props.get("border_bottom", False),
    }
