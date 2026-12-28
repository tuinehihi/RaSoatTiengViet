"""Tạo DOCX tối giản trong bộ nhớ tạm để kiểm thử thể thức / Build minimal DOCX files for formatting tests."""
from html import escape
from zipfile import ZipFile

from standards.ooxml_package import A, R, W

RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = f'xmlns:w="{W}" xmlns:r="{R}"'
A4 = ('<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:bottom="1134" w:left="1701" w:right="851" '
      'w:header="567" w:footer="567" w:gutter="0"/>')
STYLES = ('<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>'
          '<w:sz w:val="28"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120"/></w:pPr></w:pPrDefault>'
          '</w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"/>')


def r(text, rpr=""):
    return f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def p(text="", ppr="", rpr="", raw=""):
    return f"<w:p><w:pPr>{ppr}</w:pPr>{r(text, rpr) if text else ''}{raw}</w:p>"


def center(text, rpr="<w:b/>"):
    return p(text, '<w:jc w:val="center"/>', rpr)


def table(*rows, style=""):
    """Mỗi hàng là danh sách ô, mỗi ô là chuỗi XML các đoạn / Rows of cells; each cell is paragraph XML."""
    props = f'<w:tblPr><w:tblStyle w:val="{style}"/></w:tblPr>' if style else "<w:tblPr/>"
    body = "".join("<w:tr>" + "".join(f"<w:tc>{cell}</w:tc>" for cell in row) + "</w:tr>" for row in rows)
    return f"<w:tbl>{props}{body}</w:tbl>"


def write_docx(path, body, *, section=A4, styles=STYLES, numbering="", settings="", theme="", parts=None, extra=()):
    """parts: {rId: ("header"|"footer", xml)}; extra: các tệp phụ như chữ ký số / extra files such as signatures."""
    office = R
    links = {"rStyles": ("styles", "styles.xml", f"<w:styles {NS}>{styles}</w:styles>"),
             "rNum": ("numbering", "numbering.xml", f"<w:numbering {NS}>{numbering}</w:numbering>"),
             "rSet": ("settings", "settings.xml", f"<w:settings {NS}>{settings}</w:settings>"),
             "rTheme": ("theme", "theme/theme1.xml", f'<a:theme xmlns:a="{A}">{theme}</a:theme>')}
    for key, (kind, xml) in (parts or {}).items():
        tag = "hdr" if kind == "header" else "ftr"
        links[key] = kind, f"{key}.xml", f"<w:{tag} {NS}>{xml}</w:{tag}>"
    if not theme:
        del links["rTheme"]
    # Word từ chối tệp thiếu khai báo loại nội dung / Word rejects a package without content types.
    word = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    types = "".join(f'<Override PartName="/word/{name}" ContentType="' + (
        "application/vnd.openxmlformats-officedocument.theme+xml" if kind == "theme" else f"{word}.{kind}+xml") + '"/>'
        for kind, name, _ in links.values())
    with ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         f'<Override PartName="/word/document.xml" ContentType="{word}.document.main+xml"/>{types}</Types>')
        archive.writestr("_rels/.rels", f'<Relationships xmlns="{RELS}"><Relationship Id="r1" '
                                        f'Type="{office}/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{RELS}">' + "".join(
            f'<Relationship Id="{key}" Type="{office}/{kind}" Target="{name}"/>'
            for key, (kind, name, _) in links.items()) + "</Relationships>")
        archive.writestr("word/document.xml",
                         f"<w:document {NS}><w:body>{body}<w:sectPr>{section}</w:sectPr></w:body></w:document>")
        for _, name, xml in links.values():
            archive.writestr(f"word/{name}", xml)
        for name in extra:
            archive.writestr(name, "<x/>")
    return path


def decision_body():
    """Quyết định đúng bố cục thường gặp / A decision in the usual layout."""
    left = center("UBND TỈNH A", "") + center("SỞ NỘI VỤ") + center("Số: 05/QĐ-SNV", "")
    right = (center("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM") + center("Độc lập - Tự do - Hạnh phúc")
             + center("Hà Nội, ngày 05 tháng 01 năm 2026", "<w:i/>"))
    body = '<w:jc w:val="both"/><w:ind w:firstLine="720"/>'
    return (table([left, right]) + p() + center("QUYẾT ĐỊNH") + center("Về việc ban hành quy chế làm việc")
            + center("GIÁM ĐỐC SỞ NỘI VỤ") + p("Căn cứ Luật Tổ chức chính quyền địa phương;", body, "<w:i/>")
            + p("Theo đề nghị của Chánh Văn phòng.", body, "<w:i/>") + center("QUYẾT ĐỊNH:")
            + p("Điều 1. Ban hành kèm theo Quyết định này Quy chế làm việc.", body, "<w:b/>")
            + p("Quyết định này có hiệu lực kể từ ngày ký.", body) + p("- Các phòng chuyên môn;", body)
            + table([center("STT"), center("Họ tên")], [p("1"), p("Trần Văn C")])
            + table([p("Nơi nhận:", "", "<w:b/><w:i/>") + p("- Như Điều 3;") + p("- Lưu: VT."),
                     center("KT. GIÁM ĐỐC") + center("PHÓ GIÁM ĐỐC") + p() + center("Nguyễn Văn B")])
            + center("Phụ lục I") + center("DANH MỤC BIỂU MẪU")
            + center("(Kèm theo Quyết định số 05/QĐ-SNV ngày 05 tháng 01 năm 2026)", "<w:i/>"))


def letter_body():
    left = center("SỞ NỘI VỤ") + center("Số: 12/SNV-VP", "") + center("V/v báo cáo quý I", "")
    right = (center("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM") + center("Độc lập - Tự do - Hạnh phúc")
             + center("Hà Nội, ngày 10 tháng 3 năm 2026", "<w:i/>"))
    return (table([left, right]) + p("Kính gửi:", '<w:jc w:val="center"/>') + p("- Bộ Nội vụ;") + p("- Bộ Tài chính.")
            + p("Thực hiện chương trình công tác, Sở Nội vụ báo cáo như sau.", '<w:jc w:val="both"/>'))
