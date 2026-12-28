"""Đối chiếu quy tắc và báo cáo JSON / Rule checks and JSON report.

NĐ30 được duyệt giả lập trong bộ nhớ; tệp rules/ thật vẫn ở trạng thái nháp.
Decree 30 is approved in memory only; the real rules/ files stay drafts.
"""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from standards.inspector import inspect_document
from standards.profile_loader import load_profile
from standards.report import export_report
from standards.validator import validate
from tests.standards_docx import A4, center, p, r, table, write_docx
from tests.test_standards_profiles import approved, draft

LINE = '<w:pBdr><w:bottom w:val="single"/></w:pBdr>'
BODY = '<w:jc w:val="both"/><w:ind w:firstLine="720"/>'
HEADER = ('<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:sz w:val="26"/></w:rPr>'
          '<w:instrText> PAGE </w:instrText></w:r></w:p>')
SECTION = f'<w:headerReference w:type="default" r:id="rHead"/>{A4}<w:pgNumType w:start="1"/><w:titlePg/>'


def size(points, extra=""):
    return f'{extra}<w:sz w:val="{points * 2}"/>'


def middle(text, rpr, line=False):
    return p(text, (LINE if line else "") + '<w:jc w:val="center"/>', rpr)


def decision(*, number="Số: 05/QĐ-SNV", body=None, issuer=size(12, "<w:b/>")):
    """Quyết định đúng NĐ30 / A decision that satisfies Decree 30."""
    left = middle("UBND TỈNH A", size(12)) + middle("SỞ NỘI VỤ", issuer, True) + middle(number, size(13))
    right = (middle("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", size(12, "<w:b/>"))
             + middle("Độc lập - Tự do - Hạnh phúc", size(13, "<w:b/>"), True)
             + middle("Hà Nội, ngày 05 tháng 01 năm 2026", size(13, "<w:i/>")))
    body = body or p("Quyết định này có hiệu lực kể từ ngày ký.", BODY)
    return (table([left, right]) + center("QUYẾT ĐỊNH") + middle("Về việc ban hành quy chế", "<w:b/>", True)
            + p("Căn cứ Luật Tổ chức chính quyền địa phương.", BODY, "<w:i/>")
            + p("Điều 1. Ban hành quy chế", BODY, "<w:b/>") + body
            + table([p("Nơi nhận:", "", size(12, "<w:b/><w:i/>")) + p("- Như Điều 1;", "", size(11)) + p("- Lưu: VT.", "", size(11)),
                     center("KT. GIÁM ĐỐC") + center("PHÓ GIÁM ĐỐC") + center("Nguyễn Văn B")]))


class ValidatorTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "mau.docx"
        self.nd30 = approved(load_profile("nd30"))

    def check(self, body, *, profile=None, kind=None, section=SECTION, header=HEADER, **options):
        write_docx(self.path, body, section=section, parts={"rHead": ("header", header)}, **options)
        return validate(inspect_document(self.path), profile or self.nd30, kind)

    def found(self, result, name):
        """Các lỗi của một thuộc tính, bỏ tiền tố nd30 / Issues of one property without the nd30 prefix."""
        return [issue for issue in result.issues if f"{issue.rule_id}.{issue.property}" == f"nd30.{name}"]

    def one(self, result, name):
        issues = self.found(result, name)
        self.assertEqual(len(issues), 1, name)
        return issues[0]

    def test_valid_document_has_no_failures(self):
        result = self.check(decision())
        self.assertEqual([issue.issue_id for issue in result.issues if issue.status == "fail"], [])
        self.assertTrue(result.can_fix)
        self.assertGreater(result.summary["pass"], 80)

    def test_values_inside_the_range_are_not_forced_to_the_default(self):
        body = p("Nội dung cỡ mười ba.", '<w:jc w:val="both"/><w:ind w:firstLine="567"/><w:spacing w:line="360" w:after="240"/>', size(13))
        result = self.check(decision(body=body), section=SECTION.replace('w:top="1134"', 'w:top="1417"'))
        self.assertEqual([issue.issue_id for issue in result.issues if issue.status == "fail" and issue.role in ("paragraph", "section")], [])

    def test_margin_issue_is_complete(self):
        result = self.check(decision(), section=SECTION.replace('w:left="1701"', 'w:left="1417"'))
        issue = self.one(result, "page.margins.margin_left_mm")
        self.assertEqual((issue.status, issue.observed, issue.suggested, issue.fix_kind), ("fail", 24.99, 30, "format_only"))
        self.assertEqual(issue.expected, {"min": 30, "max": 35, "unit": "mm"})
        self.assertIn("Mục I, khoản 3, trang 21", issue.source_ref)
        self.assertEqual((issue.location["section"], issue.location["part"], issue.selected), (0, "word/document.xml", False))

    def test_paragraph_deviations(self):
        body = p("Đoạn này sai thụt đầu dòng, sai cỡ chữ, sai giãn dòng và sai cả căn chỉnh hai lề.", '<w:ind w:firstLine="652"/><w:spacing w:line="480"/>', size(12))
        result = self.check(decision(body=body))
        for name, observed, suggested in (("indent_first_mm", 11.5, 12.7), ("size_pt", 12, 14), ("align", "left", "justify"), ("line_spacing", 2, 1.15)):
            with self.subTest(name):
                issue = self.one(result, f"paragraph.{name}")
                self.assertEqual((issue.status, issue.observed, issue.suggested), ("fail", observed, suggested))

    def test_gap_between_paragraphs(self):
        def pair(after, before):
            spacing = '<w:spacing w:after="{}" w:before="{}"/>'
            return p("Đoạn một.", BODY + spacing.format(after, 0)) + p("Đoạn hai.", BODY + spacing.format(120, before))
        self.assertEqual(self.found(self.check(decision(body=pair(0, 120))), "paragraph.paragraph_gap_pt"), [])
        self.assertEqual(self.one(self.check(decision(body=pair(40, 40))), "paragraph.paragraph_gap_pt").status, "fail")
        # 4 + 4 pt đủ nếu cộng, thiếu nếu lấy số lớn / Enough when added, too little when collapsed.
        self.assertEqual(self.one(self.check(decision(body=pair(80, 80))), "paragraph.paragraph_gap_pt").status, "review")

    def test_unmeasurable_and_ambiguous_values_need_review(self):
        body = p("Giãn dòng cố định.", BODY + '<w:spacing w:line="360" w:lineRule="exact"/>')
        issue = self.one(self.check(decision(body=body)), "paragraph.line_spacing")
        self.assertEqual((issue.status, issue.observed, issue.fix_kind), ("review", "Exactly 18.0 pt", "report_only"))
        # Không có ranh giới đậm nên chưa chắc đâu là cơ quan ban hành / No bold boundary, so the issuer is uncertain.
        issue = self.one(self.check(decision(issuer=size(9))), "agency_issuer.size_pt")
        self.assertEqual((issue.status, issue.suggested), ("review", None))

    def test_heading_size_follows_the_body(self):
        body = p("Nội dung cỡ mười ba, dài hơn các phần khác.", BODY, size(13))
        issue = self.one(self.check(decision(body=body)), "heading.article.size_pt")
        self.assertEqual((issue.observed, issue.suggested, issue.expected["equals"]), (14, 13, 13))
        # Lời văn sai thì theo cỡ mặc định, không kéo đề mục theo lỗi / Never follow an invalid body size.
        self.assertEqual(self.found(self.check(decision(body=body.replace('"26"', '"22"'))), "heading.article.size_pt"), [])

    def test_content_is_reported_but_never_fixable(self):
        issue = self.one(self.check(decision(number="Số: 5/QĐ-SNV")), "document_number.pattern")
        self.assertEqual((issue.status, issue.suggested, issue.fix_kind), ("fail", None, "report_only"))
        self.assertEqual(self.one(self.check(decision(number="Số:     /QĐ-SNV")), "document_number.pattern").status, "review")

    def test_only_the_last_subject_line_needs_a_rule(self):
        two = middle("Về việc ban hành quy chế", "<w:b/>") + middle("làm việc của cơ quan", "<w:b/>")
        body = decision().replace(middle("Về việc ban hành quy chế", "<w:b/>", True), two)
        self.assertEqual(self.one(self.check(body), "subject.line_below").location["excerpt"], "làm việc của cơ quan")

    def test_one_line_alignment_that_looks_right_is_accepted(self):
        both = '<w:jc w:val="both"/>'
        body = decision(body=p("Đoạn ngắn.", BODY.replace("both", "left"))).replace(
            p("- Lưu: VT.", "", size(11)), p("- Lưu: VT.", both, size(11)))
        result = self.check(body)
        self.assertEqual(self.found(result, "paragraph.align") + self.found(result, "recipient.list.align"), [])

    def test_drafter_code_and_abbreviated_recipients(self):
        lines = p("- UBND;", "", size(11)) + p("- Lưu: VT.", "", size(11)) + p("Đ-10", "", size(8))
        result = self.check(decision().replace(p("- Lưu: VT.", "", size(11)), lines))
        self.assertEqual(self.one(result, "recipient.list.case").status, "review")
        self.assertEqual(self.one(result, "drafter_code.size_pt").observed, 8)
        self.assertEqual(self.found(result, "recipient.list.size_pt"), [])

    def test_font_and_color_exceptions(self):
        arial, red = '<w:rFonts w:ascii="Arial" w:hAnsi="Arial"/>', '<w:color w:val="FF0000"/>'
        link = f'<w:hyperlink>{r("lien ket", red)}</w:hyperlink>' + r("*", '<w:rFonts w:ascii="Wingdings" w:hAnsi="Wingdings"/>')
        self.assertEqual([issue for issue in self.check(decision(body=p("Xem ", BODY, raw=link))).issues if issue.rule_id == "nd30.text.font"], [])
        result = self.check(decision(body=p("Sai phong.", BODY, arial + red)))
        self.assertEqual(self.one(result, "text.font.font").observed, "Arial")
        self.assertEqual(self.one(result, "text.font.color").observed, "FF0000")

    def test_landscape_needs_a_table(self):
        turned = SECTION.replace('w:w="11906" w:h="16838"', 'w:w="16838" w:h="11906" w:orient="landscape"')
        result = self.check(decision(), section=turned)
        self.assertEqual(self.one(result, "page.paper.orientation").status, "fail")
        self.assertEqual(self.found(result, "page.paper.width_mm"), [])
        data = p("Số liệu như sau.", BODY) + table([p("1"), p("2")])
        self.assertEqual(self.found(self.check(decision(body=data), section=turned), "page.paper.orientation"), [])

    def test_page_numbers(self):
        issue = self.one(self.check(decision(), header=p("1")), "page_number.presence")
        self.assertEqual(issue.status, "review")
        result = self.check(decision(), section=SECTION.replace("<w:titlePg/>", ""), header=HEADER.replace("center", "right"))
        self.assertEqual(self.one(result, "page_number.hide_on_first_page").status, "fail")
        issue = self.one(result, "page_number.align")
        self.assertEqual((issue.observed, issue.location["part"]), ("right", "word/rHead.xml"))

    def test_missing_component_is_a_warning(self):
        result = self.check(decision().replace("Nơi nhận:", "Ghi chú:"))
        issue = self.one(result, "recipient.label.presence")
        self.assertEqual((issue.status, issue.fix_kind), ("review", "report_only"))

    def test_draft_rules_never_conclude(self):
        result = self.check(decision(number="Số: 5/QĐ-SNV"), profile=draft(load_profile("nd30")))
        self.assertEqual((result.can_fix, result.summary["pass"], result.summary["fail"]), (False, 0, 0))
        self.assertEqual({issue.status for issue in result.issues}, {"unverified"})
        self.assertEqual({(issue.suggested, issue.fix_kind) for issue in result.issues}, {(None, "report_only")})
        self.assertEqual(self.one(result, "document_number.pattern").draft_result, "fail")

    def test_wrong_choice_locks_fixing(self):
        party = decision().replace("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", "ĐẢNG CỘNG SẢN VIỆT NAM")
        for result in (self.check(party), self.check(decision(), kind="letter")):
            self.assertFalse(result.can_fix)
            self.assertNotIn("format_only", {issue.fix_kind for issue in result.issues})
        for agency, profile in (("SƯ ĐOÀN 1", "tt68"), ("ỦY BAN MẶT TRẬN TỔ QUỐC", "qd207")):
            self.assertEqual(self.check(decision().replace("SỞ NỘI VỤ", agency)).suggested_profile, profile)

    def test_profiles_without_rules_only_explain(self):
        for profile_id in ("tt68", "hd05", "qd207"):
            result = self.check(decision(), profile=load_profile(profile_id))
            self.assertEqual((result.issues, result.can_fix), ((), False))
            self.assertIn(load_profile(profile_id)["pending_reason"], result.notes)

    def test_report(self):
        result = self.check(decision(number="Số: 5/QĐ-SNV"))
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        target = export_report(result, self.path.with_name("bao-cao.json"))
        report = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(report["document"]["sha256"], before)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), before)
        self.assertEqual(report["profile"]["rules_sha256"], self.nd30["approval"]["sha256"])
        self.assertEqual(sum(report["summary"].values()), sum(result.summary.values()))
        ids = [issue["issue_id"] for issue in report["issues"]]
        self.assertEqual(len(ids), len(set(ids)))
        # Chạy lại cho đúng cùng mã lỗi / A second run yields the same IDs.
        self.assertEqual(ids, [issue.issue_id for issue in validate(inspect_document(self.path), self.nd30).issues])
        with self.assertRaises(ValueError):
            export_report(result, self.path)


if __name__ == "__main__":
    main()
