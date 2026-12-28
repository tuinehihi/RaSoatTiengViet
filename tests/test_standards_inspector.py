"""Đọc OOXML, định dạng hiệu lực và nhận diện thành phần / OOXML reading, effective formatting and roles."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from standards.inspector import inspect_document
from standards.ooxml_package import PackageError
from standards.roles import classify, document_kind
from tests.standards_docx import A4, STYLES, center, decision_body, letter_body, p, r, table, write_docx

PAGE = '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:rPr><w:sz w:val="26"/></w:rPr><w:instrText> PAGE </w:instrText></w:r>'


class DocxCase(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "mau.docx"

    def inspect(self, body, **options):
        return inspect_document(write_docx(self.path, body, **options))


class PackageTests(DocxCase):
    def test_source_is_unchanged_and_not_locked(self):
        write_docx(self.path, p("Nội dung"))
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        model = inspect_document(self.path)
        self.assertEqual(model.package.sha256, before)
        self.path.rename(self.path.with_name("doi-ten.docx"))

    def test_bad_files_are_refused(self):
        self.path.write_bytes(b"khong phai zip")
        with self.assertRaises(PackageError):
            inspect_document(self.path)
        with self.assertRaises(PackageError):
            inspect_document(self.path.with_suffix(".pdf"))

    def test_signature_and_tracked_changes_are_noted(self):
        body = f'<w:p>{r("giữ")}<w:del w:id="1"><w:r><w:delText>xóa</w:delText></w:r></w:del><w:ins w:id="2">{r(" thêm")}</w:ins></w:p>'
        model = self.inspect(body, extra=("_xmlsignatures/sig1.xml",))
        self.assertEqual(model.blocks[0].text, "giữ thêm")
        self.assertIn("chữ ký số", model.notes[0])
        self.assertIn("Track Changes", model.notes[1])


class FormatTests(DocxCase):
    def test_style_inheritance_and_direct_override(self):
        styles = STYLES + (
            '<w:style w:type="paragraph" w:styleId="Goc"><w:pPr><w:jc w:val="both"/><w:ind w:firstLine="567"/>'
            '<w:spacing w:line="360" w:lineRule="auto"/></w:pPr><w:rPr><w:sz w:val="26"/><w:b/></w:rPr></w:style>'
            '<w:style w:type="paragraph" w:styleId="Con"><w:basedOn w:val="Goc"/><w:pPr><w:spacing w:before="60"/></w:pPr></w:style>')
        body = p("kế thừa", '<w:pStyle w:val="Con"/>') + p("trực tiếp", '<w:pStyle w:val="Con"/><w:jc w:val="left"/>', '<w:b w:val="0"/><w:sz w:val="24"/>')
        first, second = self.inspect(body, styles=styles).blocks
        self.assertEqual((first.format["align"], first.format["line_spacing"], first.format["before_pt"], first.format["after_pt"]),
                         ("justify", 1.5, 3, 6))
        self.assertEqual(first.format["indent_first_mm"], 10)
        self.assertEqual((first.uniform("size_pt"), first.uniform("bold")), (13, True))
        self.assertEqual((second.format["align"], second.uniform("size_pt"), second.uniform("bold")), ("left", 12, False))

    def test_toggle_styles_cancel_out(self):
        styles = STYLES + ('<w:style w:type="paragraph" w:styleId="Dam"><w:rPr><w:b/></w:rPr></w:style>'
                           '<w:style w:type="character" w:styleId="Nhan"><w:rPr><w:b/></w:rPr></w:style>')
        body = p("a", '<w:pStyle w:val="Dam"/>', '<w:rStyle w:val="Nhan"/>') + p("b", "", '<w:rStyle w:val="Nhan"/>')
        self.assertEqual([block.uniform("bold") for block in self.inspect(body, styles=styles).blocks], [False, True])

    def test_style_cycle_does_not_hang(self):
        styles = STYLES + ('<w:style w:type="paragraph" w:styleId="A"><w:basedOn w:val="B"/></w:style>'
                           '<w:style w:type="paragraph" w:styleId="B"><w:basedOn w:val="A"/><w:rPr><w:sz w:val="30"/></w:rPr></w:style>')
        self.assertEqual(self.inspect(p("x", '<w:pStyle w:val="A"/>'), styles=styles).blocks[0].uniform("size_pt"), 15)

    def test_numbering_indent_and_label(self):
        numbering = ('<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/><w:lvlText w:val="Điều %1."/>'
                     '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
                     '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>')
        numbered = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
        body = p("Phạm vi", numbered) + p("Phạm vi", numbered + '<w:ind w:firstLine="720"/>') + p("Tắt", '<w:numPr><w:numId w:val="0"/></w:numPr>')
        first, second, third = self.inspect(body, numbering=numbering).blocks
        self.assertEqual((first.text, first.format["indent_first_mm"]), ("Điều 1. Phạm vi", -6.35))
        self.assertEqual(second.format["indent_first_mm"], 12.7)
        self.assertEqual((third.text, third.format["indent_first_mm"]), ("Tắt", 0))

    def test_unmeasurable_values_are_none(self):
        body = (p("a", '<w:spacing w:line="400" w:lineRule="exact" w:beforeAutospacing="1"/>') + p("b", '<w:ind w:firstLineChars="200" w:firstLine="480"/>'))
        first, second = self.inspect(body).blocks
        self.assertEqual((first.format["line_spacing"], first.format["line_pt"], first.format["before_pt"]), (None, 20, None))
        self.assertIsNone(second.format["indent_first_mm"])

    def test_theme_fonts_and_mixed_runs(self):
        theme = '<a:themeElements><a:fontScheme><a:minorFont><a:latin typeface="Calibri"/></a:minorFont></a:fontScheme></a:themeElements>'
        body = p(raw=r("Tiếng", '<w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi"/>') + r(" Việt", '<w:rFonts w:ascii="Arial"/><w:caps/>'))
        block = self.inspect(body, theme=theme).blocks[0]
        self.assertEqual(block.runs[0].fonts, {"Calibri"})
        # Chữ thường dùng ascii, chữ có dấu dùng hAnsi / Plain letters use ascii, accented ones use hAnsi.
        self.assertEqual(block.runs[1].fonts, {"Arial", "Times New Roman"})
        self.assertEqual(block.case, "lower")
        self.assertEqual(self.inspect(p("chữ hoa", "", "<w:caps/>")).blocks[0].case, "upper")

    def test_table_style_applies_inside_cells(self):
        styles = STYLES + ('<w:style w:type="table" w:styleId="Bang"><w:pPr><w:spacing w:after="0"/></w:pPr>'
                           '<w:tblStylePr w:type="firstRow"><w:rPr><w:b/></w:rPr></w:tblStylePr></w:style>')
        inside, outside = self.inspect(table([p("ô")], style="Bang") + p("ngoài"), styles=styles).blocks
        self.assertEqual((inside.format["after_pt"], inside.uncertain, inside.cell), (0, True, (0, 0, 0)))
        self.assertEqual((outside.format["after_pt"], outside.uncertain, outside.cell), (6, False, None))


class SectionTests(DocxCase):
    def test_margins_orientation_and_linked_header(self):
        first = f'<w:headerReference w:type="default" r:id="rHead"/>{A4}<w:pgNumType w:start="1"/><w:titlePg/>'
        second = '<w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/><w:pgMar w:top="-1134" w:left="1701" w:right="851"/>'
        body = p("một", f"<w:sectPr>{first}</w:sectPr>") + p("hai")
        header = f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>{PAGE}</w:p>'
        model = self.inspect(body, section=second, parts={"rHead": ("header", header)}, settings="<w:evenAndOddHeaders/>")
        portrait, landscape = model.sections
        self.assertEqual((portrait.width_mm, portrait.height_mm, portrait.margins["left"]), (210.01, 297, 30))
        self.assertEqual((portrait.first_page_differs, portrait.number_start), (True, 1))
        self.assertEqual((landscape.orientation, landscape.margins["top"], landscape.margins["bottom"]), ("landscape", 20, None))
        self.assertEqual([block.section for block in model.blocks], [0, 1])
        self.assertTrue(model.even_pages_differ)
        for section in model.sections:
            number = section.page_numbers[0]
            self.assertEqual((number.position, number.align, number.format["size_pt"]), ("header", "center", 13))

    def test_typed_digits_and_numpages_are_not_page_fields(self):
        footer = p("1") + '<w:p><w:r><w:instrText> NUMPAGES </w:instrText></w:r></w:p>'
        section = f'<w:footerReference w:type="default" r:id="rFoot"/>{A4}'
        self.assertEqual(self.inspect(p("x"), section=section, parts={"rFoot": ("footer", footer)}).sections[0].page_numbers, ())


class RoleTests(DocxCase):
    def roles(self, body, **options):
        blocks = self.inspect(body, **options).blocks
        return [(block.text.strip(), match) for block, match in zip(blocks, classify(blocks), strict=True)]

    def names(self, body):
        return {text: match.role + (f".{match.variant}" if match.variant else "") for text, match in self.roles(body) if text}

    def test_decision(self):
        found = self.names(decision_body())
        expected = {
            "UBND TỈNH A": "agency_parent", "SỞ NỘI VỤ": "agency_issuer", "Số: 05/QĐ-SNV": "document_number",
            "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM": "national_header", "Độc lập - Tự do - Hạnh phúc": "motto",
            "Hà Nội, ngày 05 tháng 01 năm 2026": "issue_place_date", "QUYẾT ĐỊNH": "document_type",
            "Về việc ban hành quy chế làm việc": "subject", "GIÁM ĐỐC SỞ NỘI VỤ": "unknown",
            "Căn cứ Luật Tổ chức chính quyền địa phương;": "legal_basis", "Theo đề nghị của Chánh Văn phòng.": "legal_basis",
            "QUYẾT ĐỊNH:": "unknown", "Điều 1. Ban hành kèm theo Quyết định này Quy chế làm việc.": "heading.article",
            "Quyết định này có hiệu lực kể từ ngày ký.": "paragraph", "- Các phòng chuyên môn;": "list",
            "STT": "table", "Trần Văn C": "table", "Nơi nhận:": "recipient.label", "- Như Điều 3;": "recipient.list",
            "- Lưu: VT.": "recipient.list", "KT. GIÁM ĐỐC": "signer_authority", "PHÓ GIÁM ĐỐC": "signer_role",
            "Nguyễn Văn B": "signer_name", "Phụ lục I": "appendix.label", "DANH MỤC BIỂU MẪU": "appendix.title",
            "(Kèm theo Quyết định số 05/QĐ-SNV ngày 05 tháng 01 năm 2026)": "appendix.reference",
        }
        for text, role in expected.items():
            with self.subTest(text):
                self.assertEqual(found[text], role)

    def test_letter(self):
        found = self.names(letter_body())
        self.assertEqual((found["SỞ NỘI VỤ"], found["V/v báo cáo quý I"]), ("agency_issuer", "letter_subject"))
        self.assertEqual({found[text] for text in ("Kính gửi:", "- Bộ Nội vụ;", "- Bộ Tài chính.")}, {"addressee"})

    def test_document_kind(self):
        for body, kind in ((decision_body(), "named"), (letter_body(), "letter"), (p("Ghi chú."), None)):
            self.assertEqual(document_kind([match for _, match in self.roles(body)]), kind)

    def test_wrong_accents_still_identify_the_role(self):
        body = table([center("SỞ A"), center("CỘNG HOÀ XÃ HỘI CHỦ NGHĨA VIÊT NAM")]) + p("Nội dung.")
        self.assertEqual(self.names(body)["CỘNG HOÀ XÃ HỘI CHỦ NGHĨA VIÊT NAM"], "national_header")

    def test_merged_and_tabbed_layouts_are_not_guessed(self):
        head = p(raw=r("SỞ NỘI VỤ") + "<w:r><w:tab/></w:r>" + r("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"))
        tail = p(raw=r("Nơi nhận:") + "<w:r><w:tab/></w:r>" + r("GIÁM ĐỐC")) + p("Nguyễn Văn B")
        found = self.roles(head + p("Kính gửi: Bộ Nội vụ") + p("Nội dung văn bản.") + tail)
        self.assertEqual([match.role for _, match in found], ["unknown", "addressee", "paragraph", "unknown", "unknown"])

    def test_agency_without_bold_boundary_has_low_confidence(self):
        body = table([center("UBND TỈNH A", "") + center("SỞ NỘI VỤ", ""), center("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM")])
        found = dict(self.roles(body + p("Nội dung.")))
        self.assertEqual((found["SỞ NỘI VỤ"].role, found["SỞ NỘI VỤ"].confidence), ("agency_issuer", 0.6))

    def test_headings(self):
        body = (center("Chương I") + center("QUY ĐỊNH CHUNG") + center("Mục 1") + center("PHẠM VI") + p("I. TỔNG QUAN", "", "<w:b/>")
                + p("1. Kết quả", "", "<w:b/>") + p("1. Các đơn vị thực hiện nghiêm túc.") + p("a) Báo cáo đúng hạn."))
        self.assertEqual(list(self.names(body).values()), [
            "heading.part_label", "heading.part_title", "heading.section_label", "heading.section_title",
            "heading.roman_section", "heading.clause_title", "paragraph", "paragraph"])

    def test_party_style_separators_and_dashed_headings(self):
        body = (center("NGHỊ QUYẾT") + center("Lãnh đạo nhiệm vụ tháng 8") + center("-----") + p("I- KẾT QUẢ", "", "<w:b/>")
                + p("1- Ưu điểm", "", "<w:b/>") + p("Đơn vị hoàn thành nhiệm vụ."))
        self.assertEqual(list(self.names(body).values()), [
            "document_type", "subject", "separator", "heading.roman_section", "heading.clause_title", "paragraph"])


if __name__ == "__main__":
    main()
