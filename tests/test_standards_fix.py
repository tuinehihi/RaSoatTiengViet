"""Sửa trên bản sao, xem trước, hoàn tác và kiểm tra lại / Fix a copy, preview, undo and re-check.

NĐ30 chỉ được duyệt giả lập trong bộ nhớ / Decree 30 is approved in memory only.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch as mock
from zipfile import ZipFile

from standards.fix_session import FixError, FixSession
from standards.inspector import inspect_document
from standards.ooxml_package import PackageError, q
from standards.patcher import PPR, RPR, check_content
from standards.profile_loader import load_profile
from tests.standards_docx import p, r, table, write_docx
from tests.test_standards_profiles import approved, draft
from tests.test_standards_validator import BODY, HEADER, SECTION, decision, size

BAD = p("Đoạn này sai thụt đầu dòng, sai cỡ chữ, sai giãn dòng và sai cả căn chỉnh hai lề.",
        '<w:ind w:hanging="300"/><w:spacing w:line="480"/>', size(12))


class FixTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "mau.docx"
        self.nd30 = approved(load_profile("nd30"))

    def session(self, body=BAD, *, section=SECTION, header=HEADER, profile=None, **options):
        write_docx(self.path, decision(body=body), section=section, parts={"rHead": ("header", header)}, **options)
        return FixSession(self.path, profile or self.nd30)

    def ids(self, session, *names):
        return [key for key, issue in session.fixable.items() if f"{issue.role}.{issue.property}" in names]

    def block(self, data, start):
        return next(block for block in inspect_document(self.path, data).blocks if block.text.startswith(start))

    def test_fix_all_clears_every_fixable_issue(self):
        session = self.session(section=SECTION.replace('w:left="1701"', 'w:left="1417"'))
        self.assertGreaterEqual(len(session.fixable), 5)
        preview = session.preview()
        self.assertEqual((preview.not_fixed, preview.introduced), ((), ()))
        self.assertEqual(len(preview.fixed), len(session.fixable))
        self.assertEqual(preview.result.summary["fail"], 0)
        self.assertEqual(list(self.folder.iterdir()), [self.path])  # xem trước không ghi tệp / a preview writes nothing

    def test_one_issue_changes_only_that_property(self):
        session = self.session()
        block = self.block(session.preview(self.ids(session, "paragraph.size_pt")).data, "Đoạn này")
        self.assertEqual((block.uniform("size_pt"), block.format["align"], block.format["line_spacing"]), (14, "left", 2))

    def test_only_the_faulty_run_is_touched(self):
        body = p("", BODY, raw=r("Phần đúng của đoạn văn, ", size(13)) + r("phần sai", size(11, "<w:b/>")) + r(" và phần cuối.", size(13)))
        session = self.session(body)
        block = self.block(session.preview().data, "Phần đúng")
        self.assertEqual([run.format["size_pt"] for run in block.runs], [13, 13, 13])
        self.assertEqual([run.format["bold"] for run in block.runs], [False, True, False])

    def test_suggestion_follows_the_document(self):
        session = self.session(p("Đoạn dài cỡ mười ba là cỡ chữ chung của văn bản này.", BODY, size(13)) + p("Đoạn sai.", BODY, size(11)))
        issue = next(issue for issue in session.fixable.values() if issue.role == "paragraph" and issue.property == "size_pt")
        self.assertEqual(issue.suggested, 13)

    def test_inserted_properties_follow_the_schema_order(self):
        body = p("Đoạn này đủ dài và có nhiều thuộc tính để kiểm tra thứ tự phần tử trong tệp.",
                 '<w:keepNext/><w:outlineLvl w:val="9"/>', f'<w:i w:val="0"/>{size(11)}<w:u w:val="none"/>')
        data = self.session(body).preview().data
        # Chỉ xét đoạn được sửa; các đoạn mẫu khác vốn viết sai thứ tự / Other sample paragraphs are unordered already.
        for node in self.block(data, "Đoạn này").node.iter(q("pPr"), q("rPr")):
            order = PPR if node.tag == q("pPr") else RPR
            ranks = [order[child.tag] for child in node]
            self.assertEqual(ranks, sorted(ranks))
        with ZipFile(self.write("ra.docx", data)) as archive:
            self.assertNotIn(b"ns0:", archive.read("word/document.xml"))

    def write(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def test_font_color_and_exceptions(self):
        arial = '<w:rFonts w:asciiTheme="minorHAnsi" w:ascii="Arial" w:hAnsi="Arial" w:hAnsiTheme="minorHAnsi"/>'
        theme = '<a:minorFont xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:latin typeface="Calibri"/></a:minorFont>'
        raw = (r("Sai phông", arial + '<w:color w:val="FF0000" w:themeColor="accent1"/>')
               + r("*", '<w:rFonts w:ascii="Wingdings" w:hAnsi="Wingdings"/>')
               + f'<w:hyperlink r:id="x">{r("liên kết", "<w:color w:val=" + chr(34) + "0000FF" + chr(34) + "/>")}</w:hyperlink>')
        session = self.session(p("", BODY, raw=raw), theme=theme)
        first, symbol, link = self.block(session.preview().data, "Sai phông").runs
        self.assertEqual((first.fonts, first.format["color"]), ({"Times New Roman"}, "000000"))
        self.assertEqual((symbol.fonts, link.format["color"]), ({"Wingdings"}, "0000FF"))

    def test_gap_with_contextual_spacing(self):
        body = "".join(p(text, BODY + '<w:spacing w:after="0"/><w:contextualSpacing/>') for text in ("Đoạn một.", "Đoạn hai."))
        session = self.session(body)
        preview = session.preview(self.ids(session, "paragraph.paragraph_gap_pt"))
        self.assertEqual((len(preview.fixed) > 0, preview.not_fixed), (True, ()))

    def test_page_number(self):
        header = HEADER.replace("center", "right").replace('<w:sz w:val="26"/>', '<w:i/><w:sz w:val="20"/>').replace(
            "<w:r>", r("Mật ", size(9)) + "<w:r>", 1)
        session = self.session(header=header)
        data = session.preview().data
        section = inspect_document(self.path, data).sections[0]
        number = section.page_numbers[0]
        self.assertEqual((number.align, number.format["size_pt"], number.format["italic"]), ("center", 13, False))
        self.assertEqual(number.paragraph.find(f"{q('r')}/{q('rPr')}/{q('sz')}").get(q("val")), "18")  # chữ bên cạnh giữ nguyên
        # Canh bằng tab thì không tự sửa và phải báo là chưa sửa được / Tab-aligned: reported as not fixed.
        tabbed = self.session(header=header.replace("<w:instrText>", '<w:ptab w:alignment="right"/><w:instrText>'))
        self.assertEqual([(issue.role, issue.property) for issue in tabbed.preview().not_fixed], [("page_number", "align")])

    def test_everything_else_is_preserved(self):
        rich = (p("Đoạn có liên kết, dấu trang và trường.", "", size(11), raw='<w:bookmarkStart w:id="1" w:name="a"/>'
                  '<w:bookmarkEnd w:id="1"/><w:r><w:drawing/></w:r><w:fldSimple w:instr=" DATE "><w:r><w:t>1</w:t></w:r></w:fldSimple>')
                + table([p("Ô 1", "", size(11)), p("Ô 2")]))
        session = self.session(rich, extra=("word/media/anh.png", "customXml/item1.xml"))
        output, _ = session.save()
        with ZipFile(self.path) as before, ZipFile(output) as after:
            self.assertEqual(before.namelist(), after.namelist())
            changed = [name for name in before.namelist() if before.read(name) != after.read(name)]
        self.assertEqual(changed, ["word/document.xml"])
        texts = [[block.text for block in inspect_document(path).blocks] for path in (self.path, output)]
        self.assertEqual(*texts)

    def test_content_guard(self):
        session = self.session()
        model = inspect_document(self.path)
        data = session.source
        check_content(model.package, data)
        other = write_docx(self.folder / "khac.docx", decision(body=BAD.replace("Đoạn này", "Đoạn kia")), section=SECTION,
                           parts={"rHead": ("header", HEADER)}).read_bytes()
        with self.assertRaises(PackageError):
            check_content(model.package, other)

    def test_save_undo_and_reselect(self):
        session = self.session()
        original = self.path.read_bytes()
        one = self.ids(session, "paragraph.size_pt")
        output, _ = session.save(one)
        first = output.read_bytes()
        self.assertEqual(output.name, "mau_hieuchinh.docx")
        self.assertEqual(session.save()[0], output)
        self.assertNotEqual(output.read_bytes(), first)
        _, preview = session.undo()
        self.assertEqual((output.read_bytes(), preview.selected, session.selected), (first, tuple(one), tuple(one)))
        session.undo()
        self.assertEqual((output.read_bytes(), session.selected), (original, ()))
        with self.assertRaises(FixError):
            session.undo()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(sorted(item.name for item in self.folder.iterdir()), ["mau.docx", "mau_hieuchinh.docx"])

    def test_never_overwrites_someone_elses_file(self):
        session = self.session()
        self.write("mau_hieuchinh.docx", b"cua nguoi dung")
        output, _ = session.save()
        self.assertEqual(output.name, "mau_hieuchinh_2.docx")
        output.write_bytes(b"nguoi dung da sua tay")
        self.assertEqual(session.save()[0].name, "mau_hieuchinh_3.docx")
        self.assertEqual(output.read_bytes(), b"nguoi dung da sua tay")
        self.assertEqual((self.folder / "mau_hieuchinh.docx").read_bytes(), b"cua nguoi dung")

    def test_copy_open_in_word_goes_to_a_new_file(self):
        session = self.session()
        first, _ = session.save()
        with mock("standards.fix_session.os.replace", side_effect=PermissionError):
            second, _ = session.save(self.ids(session, "paragraph.size_pt"))
        self.assertNotEqual(first, second)
        self.assertEqual([item.name for item in self.folder.iterdir() if item.name.startswith("~")], [])

    def test_refuses_stale_source_and_forbidden_issues(self):
        session = self.session()
        with self.assertRaises(FixError):
            session.preview(["nd30.document_number.pattern@p-3"])
        with self.assertRaises(FixError):
            session.save([])
        write_docx(self.path, decision(), section=SECTION, parts={"rHead": ("header", HEADER)})
        with self.assertRaises(FixError):
            session.save()
        self.assertEqual((session.history, list(self.folder.iterdir())), ([], [self.path]))

    def test_unapproved_rules_cannot_fix(self):
        session = self.session(profile=draft(load_profile("nd30")))
        self.assertEqual(session.fixable, {})
        with self.assertRaises(FixError):
            session.save()


if __name__ == "__main__":
    main()
