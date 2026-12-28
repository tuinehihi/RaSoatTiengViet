"""Rà thể thức trong ứng dụng, danh sách gộp và công cụ duyệt bảng / In-app formatting review and the approval tool."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Condition, Lock
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch as mock

from app_session.session_format import PROPERTIES, ROLES, FormatReview
from documents.library import FileSelection, stamp_of
from standards.profile_loader import PROPERTIES as KNOWN, active_rules, load_profile
from tests.standards_docx import p, write_docx
from tests.test_standards_fix import BAD
from tests.test_standards_profiles import approved, draft
from tests.test_standards_validator import BODY, HEADER, SECTION, decision, size
from tools.duyet_quy_tac import approve, read_table

ROOT = Path(__file__).resolve().parents[1]


class ReviewTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.session = SimpleNamespace(wake=Condition(), mode=None, doc=None, generation=1, standard="nd30", changed=lambda: None,
                                       word_action=Lock())
        with mock("app_session.session_format.Thread"):
            self.review = FormatReview(self.session)

    def check(self, *names, body=BAD, profile=approved, mode="file"):
        paths = [self.folder / name for name in names or ("mau.docx",)]
        for path in paths:
            write_docx(path, decision(body=body), section=SECTION, parts={"rHead": ("header", HEADER)})
        with mock("app_session.session_format.load_profile", side_effect=lambda name: profile(load_profile(name))):
            self.review.check("nd30", mode, tuple((str(path), stamp_of(path)) for path in paths))
        return self.review.state()

    def group(self, state, title, name):
        return next(i for i, g in enumerate(state["groups"]) if (g["title"], g["property"]) == (title, name))

    def test_identical_issues_share_one_card(self):
        body = "".join(p(f"Đoạn thứ {word} bị sai cỡ chữ.", BODY, size(11)) for word in ("nhất", "hai", "ba"))
        state = self.check(body=body)
        card = state["groups"][self.group(state, "Lời văn", "cỡ chữ")]
        self.assertEqual((card["count"], card["observed"], card["required"], card["suggested"], card["fixable"]),
                         (3, "11 pt", "13–14 pt", "14 pt", True))
        self.assertIn("trang 25", card["source"])
        self.assertEqual(len([g for g in state["groups"] if g["title"] == "Đường kẻ ngang"]), 1)

    def test_save_one_then_all_then_undo(self):
        state = self.check()
        index = self.group(state, "Lời văn", "cỡ chữ")
        place = state["groups"][index]["places"][0]["id"]
        self.assertTrue(self.review.preview(state["version"], index, place)["ok"])
        self.assertEqual(len(list(self.folder.iterdir())), 1)
        self.assertTrue(self.review.save(state["version"], index, place)["ok"])
        after = self.review.state()
        self.assertNotIn(("Lời văn", "cỡ chữ"), [(g["title"], g["property"]) for g in after["groups"]])
        self.assertTrue(self.review.save(after["version"])["ok"])
        self.assertFalse(any(g["fixable"] for g in self.review.state()["groups"]))
        self.assertTrue(self.review.undo()["ok"] and self.review.undo()["ok"])
        self.assertEqual(self.review.state()["groups"], state["groups"])
        self.assertFalse(self.review.undo()["ok"])

    def test_stale_or_unknown_requests_are_refused(self):
        state = self.check()
        for request in ((state["version"] - 1,), (state["version"], 999), (state["version"], -1), (state["version"], 0, "x"),
                        (state["version"], "0")):
            with self.subTest(request):
                self.assertFalse(self.review.save(*request)["ok"])
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_several_files(self):
        state = self.check("a.docx", "b.docx")
        self.assertEqual({g["file"] for g in state["groups"]}, {"a.docx", "b.docx"})
        self.assertTrue(self.review.save(state["version"])["ok"])
        self.assertEqual(sorted(i.name for i in self.folder.iterdir()), ["a.docx", "a_hieuchinh.docx", "b.docx", "b_hieuchinh.docx"])
        # Quét thư mục không rà lại bản sao / A folder scan skips the copies.
        self.assertEqual([i.name for i in FileSelection(folder=self.folder).entries()], ["a.docx", "b.docx"])
        self.review.undo()
        self.assertEqual((self.folder / "a_hieuchinh.docx").read_bytes(), (self.folder / "a.docx").read_bytes())

    def test_unapproved_rules_are_marked_and_not_fixable(self):
        state = self.check(profile=draft)
        self.assertTrue(state["groups"])
        self.assertFalse(any(g["verified"] or g["fixable"] for g in state["groups"]))
        self.assertFalse(self.review.save(state["version"])["ok"])

    def test_standards_without_rules_and_other_file_types(self):
        for standard in ("tt68", "hd05", "qd207"):
            self.review.check(standard, "file", ())
            self.assertIn("Chưa rà được thể thức theo chuẩn này", self.review.state()["message"])
        self.review.check("nd30", "word", (("C:/x/cu.doc", (1, 1)), ("Tài liệu1", None)))
        self.assertEqual(len(self.review.state()["notes"]), 2)

    def test_dismissed_card_stays_away_and_is_not_fixed(self):
        state = self.check()
        index = self.group(state, "Lời văn", "cỡ chữ")
        self.assertTrue(self.review.dismiss(state["version"], index)["ok"])
        after = self.review.state()
        self.assertEqual(len(after["groups"]), len(state["groups"]) - 1)
        self.assertFalse(self.review.dismiss(state["version"], 0)["ok"])
        self.review.save(after["version"])
        fix = next(iter(self.review.files.values()))[0]
        self.assertFalse([issue_id for issue_id in fix.selected if ".paragraph.size_pt" in issue_id])

    def test_jump_needs_exactly_one_matching_paragraph(self):
        state = self.check()
        index = self.group(state, "Lời văn", "cỡ chữ")
        place = state["groups"][index]["places"][0]
        path = str(self.folder / "mau.docx")
        part = SimpleNamespace(paragraph=9, filepath=path, text=BAD.split('preserve">')[1].split("</w:t>")[0], location="Đoạn 9")
        self.session.mode = "file"
        with mock("app_session.session_format.jump_to_word", return_value="OK") as jump:
            for parts, code in (((part,), "OK"), ((part, part), "NOT_UNIQUE"), ((), "NOT_UNIQUE")):
                self.session.doc = SimpleNamespace(identity=path, parts=parts, word_sources=((path, "toàn văn"),), word_text=None)
                self.assertEqual(self.review.navigate(state["version"], index, place["id"])["code"], code)
            self.assertEqual(self.review.navigate(state["version"] - 1, index, place["id"])["code"], "STALE_SNAPSHOT")
        self.assertEqual((jump.call_count, jump.call_args.args[:3]), (1, (path, "toàn văn", (9, 0, part.text, part.text))))

    def test_target_follows_the_session(self):
        self.assertIsNone(self.review._target())
        path = write_docx(self.folder / "mau.docx", decision())
        self.session.mode, self.session.doc = "word", SimpleNamespace(identity=str(path), parts=())
        first = self.review._target()
        self.assertEqual(first, self.review._target())
        self.session.standard = "hd05"
        self.assertNotEqual(first, self.review._target())

    def test_every_rule_and_property_has_a_label(self):
        self.assertEqual({rule["id"].split(".", 1)[1] for rule in load_profile("nd30")["rules"]}, ROLES.keys())
        self.assertLessEqual(KNOWN, PROPERTIES.keys())


class ApprovalToolTests(TestCase):
    def setUp(self):
        self.table = (ROOT / "docs" / "DoiChieu_ND30.md").read_text(encoding="utf-8")
        self.names = read_table(self.table).keys()

    def test_table_matches_the_profile(self):
        self.assertEqual(self.names, ROLES.keys())

    def test_only_accepted_rules_become_active(self):
        decisions = dict.fromkeys(self.names, "đạt") | {"motto": "bỏ", "subject": "sửa", "paragraph": ""}
        profile = approve(draft(load_profile("nd30")), decisions, "Người thử", "2026-12-28")
        active = {rule["id"][5:] for rule in active_rules(profile)}
        self.assertEqual(self.names - active, {"motto", "subject", "paragraph"})

    def test_refuses_bad_input(self):
        profile = draft(load_profile("nd30"))
        for decisions, by in ((dict.fromkeys(self.names, "đạt"), " "), (dict.fromkeys(self.names, ""), "A"), ({"motto": "đạt"}, "A")):
            with self.assertRaises(ValueError):
                approve(profile, decisions, by, "2026-12-28")
        with self.assertRaises(ValueError):
            read_table("| `motto` | a | b | c | d | 1 | Dat |")


if __name__ == "__main__":
    main()
