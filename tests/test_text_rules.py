"""Rule layer: misspelling pairs, layout checks, merging and Word edits."""
import json
from pathlib import Path
import tempfile
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

from app_session.issue_rows import make_row
from app_session.session import Session
from checker.engine import Edit, Scanner
from documents.document_types import Document, Part, paragraphs
from language.syllables import suspicious
from language.text_rules import LAYOUT, dictionary_edits, layout_edits, merge_rules, rule_rows, spacing_edits
from tests.test_word_edits import EditableWord
from word_com.word_edits import edit_groups, replace_ranges


def fixes(text, level="context"):
    return [(e.original, e.suggestion) for e in dictionary_edits(text, Edit, level)]


def layout(text):
    return [(e.original, e.suggestion) for e in layout_edits(text, Edit)]


class DictionaryTests(TestCase):
    def test_pairs_keep_case_and_offsets(self):
        self.assertEqual(fixes("Bổ xung hồ sơ."), [("Bổ xung", "Bổ sung")])
        self.assertEqual(fixes("BỔ XUNG hồ sơ."), [("BỔ XUNG", "BỔ SUNG")])
        self.assertEqual(fixes("Rà côngtác tháng.", "sure"), [("côngtác", "công tác")])
        for edit in dictionary_edits("Việc bổ xung và sát nhập đã xong.", Edit, "context"):
            self.assertEqual("Việc bổ xung và sát nhập đã xong."[edit.start:][:len(edit.original)], edit.original)

    def test_phrases_across_compounds_are_kept(self):
        for text in ("Công văn ban hành ngày 12.", "Các địa phương an toàn.", "Kiểm tra hồ sơ xuất khẩu.",
                     "Các đơn vị bảo đảm báo cáo đúng hạn.", "Khả năng xuất khẩu gạo tăng."):
            self.assertEqual(fixes(text) + fixes(text, "sure"), [], text)

    def test_punctuation_and_addresses_block_matches(self):
        self.assertEqual(fixes("Nội dung bổ, xung quanh."), [])
        self.assertEqual(fixes("Xem www.côngtác.vn nhé.", "sure"), [])

    def test_new_syllables_are_known(self):
        self.assertFalse(suspicious("Quân chủng, binh chủng và hài cốt liệt sĩ."))


class LayoutTests(TestCase):
    def test_spacing_and_punctuation(self):
        self.assertEqual(layout("Báo cáo ,kế hoạch."), [("cáo ,kế", "cáo, kế")])
        self.assertEqual(layout("Báo cáo,kế hoạch."), [("cáo,kế", "cáo, kế")])
        self.assertEqual(layout("Nơi nhận : Phòng."), [("nhận :", "nhận:")])
        self.assertEqual(layout("Đã xong ."), [("xong .", "xong.")])
        self.assertEqual(layout("Đã xong.Tiếp tục."), [("xong.Tiếp", "xong. Tiếp")])
        self.assertEqual(layout("Đơn vị ( mới ) đến."), [("( mới )", "(mới)")])
        self.assertEqual(layout("Người,, xe."), [(",,", ",")])
        self.assertEqual(layout("Gạo ,muối ,mắm"), [("Gạo ,muối ,mắm", "Gạo, muối, mắm")])

    def test_sentence_case(self):
        self.assertEqual(layout("Đã xong. tiếp tục."), [("tiếp", "Tiếp")])
        self.assertEqual(layout("Đã xong. đơn vị về."), [("đơn", "Đơn")])

    def test_valid_text_is_kept(self):
        for text in ("Tỷ lệ 1 : 500, lúc 10:30, dài 12,5km.", "PGS.TS. nguyên trưởng khoa, TP. Hồ Chí Minh.",
                     "Xem https://a.vn/x?y=1,b và mail a.b@c.vn.", "Gạo, muối, v.v. và các loại khác...",
                     "Tệp C:\\Du_lieu\\bao.Cao đã lưu.", "Đặt env:RSV_DEVICE rồi chạy.", "1. nội dung thứ nhất", "Chờ đã... rồi tính.",
                     "Mức 3.000.000 đồng (ba triệu).", "Theo khoản 2, Điều 5; Nghị định 10/2025/NĐ-CP."):
            self.assertEqual(layout(text), [], text)

    def test_double_spaces_come_from_raw_text(self):
        def found(raw):
            return [(e.original, e.start) for e in spacing_edits(raw, paragraphs(raw)[0].text, Edit)]
        self.assertEqual(found("Báo  cáo tuần"), [("Báo cáo", 0)])
        self.assertEqual(found("Một  hai   ba"), [("Một hai", 0), ("hai ba", 4)])
        self.assertEqual(found("Nơi nhận:     TRƯỞNG PHÒNG"), [])
        self.assertEqual(found("Bình thường"), [])

    def test_pdf_skips_layout_but_not_dictionary(self):
        doc = Document("a.pdf", "a.pdf", (Part("Trang 1", "Rà côngtác ,kế hoạch.", page=1),))
        self.assertEqual([e.kind for _, e in rule_rows(doc, Edit, True, True)], ["chinh_ta"])
        self.assertEqual(rule_rows(doc, Edit, False, False), [])


class MergeTests(TestCase):
    part = Part("Đoạn 1", "Rà côngtác lảnh đao tuần.", paragraph=1)

    def rule(self, original, suggestion, kind="chinh_ta"):
        return self.part, Edit(kind, original, suggestion, "", self.part.text.index(original), "rule")

    def test_agreement_keeps_one_row_and_conflict_yields_to_model(self):
        rule = self.rule("lảnh đao", "lãnh đạo")
        agree = [self.rule("lảnh", "lãnh"), self.rule("đao", "đạo")]
        self.assertEqual(merge_rules(agree, [rule]), [rule])
        conflict = [self.rule("lảnh", "lạnh")]
        self.assertEqual(merge_rules(conflict, [rule]), conflict)
        other = [self.rule("tuần", "tuấn")]
        self.assertEqual(merge_rules(other, [rule]), [*other, rule])

    def test_layout_never_removes_model_rows(self):
        model = [self.rule("tuần", "Tuần")]
        same = self.rule("tuần", "Tuần", LAYOUT)
        self.assertEqual(merge_rules(model, [same]), model)
        self.assertEqual(len(merge_rules(model, [self.rule("đao tuần", "đao, tuần", LAYOUT)])), 2)


class ScannerTests(TestCase):
    def scan(self, output, **options):
        text, rows = "Việc bổ xung đã xong.", []
        corrector = SimpleNamespace(correct=lambda model, texts, cancelled: [output or t for t in texts])
        Scanner().scan(Document("a", "a", paragraphs(text)), "protonx", Event(),
                       lambda done, total, current, reviewed=(): rows.__setitem__(slice(None), current),
                       corrector=corrector, **options)
        return [(e.original, e.suggestion, e.evidence) for _, e in rows]

    def test_context_pairs_need_the_switch_and_yield_to_model(self):
        self.assertEqual(self.scan(None), [])
        self.assertEqual(self.scan(None, dictionary=True), [("bổ xung", "bổ sung", "unverified")])
        self.assertEqual(self.scan("Việc bổ sung đã xong.", dictionary=True), [("xung", "sung", "unverified")])


class WordTests(TestCase):
    def apply(self, raw):
        text = raw + "\r"
        doc = Document("a", "a", paragraphs(text), word_text=text)
        rows = [make_row(part, edit, {}) for part, edit in rule_rows(doc, Edit, True, True)]
        for i, row in enumerate(rows):
            row["issue_id"] = str(i)
            self.assertTrue(row["preview"])
        word, done = EditableWord(text), set()
        groups = edit_groups(doc, rows, (), False)
        self.assertEqual(replace_ranges(word, groups[doc.identity], lambda: True, done), "")
        self.assertEqual(len(done), len(rows))
        return word.raw

    def test_layout_edits_change_only_the_faulty_spot(self):
        self.assertEqual(self.apply("Báo   cáo tuần"), "Báo cáo tuần\r")
        self.assertEqual(self.apply("Báo cáo ,kế hoạch.Đã xong. tiếp"), "Báo cáo, kế hoạch. Đã xong. Tiếp\r")
        self.assertEqual(self.apply("Đơn vị ( mới ) đến ."), "Đơn vị (mới) đến.\r")
        self.assertEqual(self.apply("Rà  soát xong côngtác tháng"), "Rà soát xong công tác tháng\r")


class SessionTests(TestCase):
    def test_rules_show_when_every_model_fails(self):
        with tempfile.TemporaryDirectory() as folder, patch("app_session.session.layout_loop"), \
                patch.object(Scanner, "scan", side_effect=RuntimeError("không có mô hình")):
            session = Session(Path(folder) / "tudien.sqlite3")
            text = "Rà côngtác  tuần ,tháng.\r"
            with session.wake:
                session.mode, session.phase = "word", "active"
                session.doc = Document("a", "a", paragraphs(text), word_text=text)
                session.schedule_ai()
                session.changed()
            deadline = monotonic() + 5
            while monotonic() < deadline and not all(p[0] for p in session.model_progress.values()):
                sleep(0.02)
            state = session.state(-1)
            self.assertEqual([(r["kind"], r["original"]) for r in state["rows"]],
                             [("chinh_ta", "côngtác"), (LAYOUT, "côngtác tuần"), (LAYOUT, "tuần ,tháng")])
            self.assertIn("không có mô hình", state["ai_message"])
            session.stop()

    def test_switches_persist(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(Session, "ai_loop", autospec=True), patch("app_session.session.layout_loop"):
            path = Path(folder) / "tudien.sqlite3"
            session = Session(path)
            self.assertTrue(session.dictionary_rules and session.layout_check)
            session.options({"layout_check": False})
            self.assertIs(json.loads(session.settings_path.read_text(encoding="utf-8"))["layout_check"], False)
            self.assertFalse(Session(path).layout_check)
            self.assertFalse(session.state(-1)["settings"]["layout_check"])


if __name__ == "__main__":
    main()
