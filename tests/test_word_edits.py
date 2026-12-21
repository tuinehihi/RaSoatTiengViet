"""Word integration tests with an editable main story and no Office dependency."""
from threading import Condition, Event, Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app_session.issue_registry import IssueRegistry
from app_session.issue_rows import make_row, row_key
from app_session.session import Session
from checker.engine import Edit
from documents.document_types import Document, Part, paragraphs
from tests.test_word_navigation import FakeRange, FakeWord
from word_com.word_edits import replace_ranges


class EditableRange(FakeRange):
    Fields = InlineShapes = SimpleNamespace(Count=0)

    @FakeRange.Text.setter
    def Text(self, value):
        start, end = self.doc.offsets[self.Start], self.doc.offsets[self.End]
        self.doc.__init__(self.doc.raw[:start] + value + self.doc.raw[end:])


class EditableWord(FakeWord):
    def Range(self, start, end):
        return EditableRange(self, start, end)


class ApplyTests(TestCase):
    def setUp(self):
        s = self.session = object.__new__(Session)
        s.wake, s.word_action = Condition(), Lock()
        s.generation = s.snapshot_version = s.revision = 1
        s.mode, s.applied, s.issue_registry = "file", {}, IssueRegistry()
        part = Part("Đoạn 1", "sai và sai", paragraph=1, filepath="C:/test.docx")
        s.doc = Document("files", "group", (part,))
        s.context = [make_row(part, Edit("chinh_ta", "sai", new, "test", pos), {})
                     for pos, new in [(0, "đúng"), (7, "tốt")]]
        self.scope = s.dismiss_scope()
        s.issue_registry.publish(self.scope, s.doc, s.context, row_key)
        self.ids = [r["issue_id"] for r in s.context]
        self.word = EditableWord(part.text + "\r")

    def apply(self, ids):
        with patch("word_com.word_edits.source_document", return_value=self.word), \
             patch("word_com.word_edits.word_com"):
            self.word.FullName = "C:/test.docx"
            return self.session.apply_suggestions(self.scope, ids)["count"]

    def test_live_table_keeps_remaining_position_until_word_refreshes(self):
        s = self.session
        raw = "sai sai\r\x07Phòng Phòng KHQS\r\x07\r\x07\r"
        prior = Document("x", "x", paragraphs(raw), word_text=raw)
        current = raw.replace("sai sai", "sai")
        s.doc = Document("x", "x", paragraphs(current), word_text=current)
        s.mode, s.spell_model, s.missing_model, s.model = "word", "ollama", "auto", "test"
        s.dismissed, s.accepted_terms, s.tracked = {}, set(), {}
        s.cancel_ai, s.tasks, s.model_progress, s.layout_requested = Event(), {}, {}, set()
        first = (prior.parts[0], Edit("thua_tu", "sai sai", "sai", "test", 0))
        second = (prior.parts[1], Edit("thua_tu", "Phòng Phòng", "Phòng", "test", 0))
        s.model_rows = {"ollama": [first, second]}
        s.layout = {first: (1, 2), second: (2, 7)}
        with s.wake:
            s.schedule_ai(prior)
        self.assertEqual(s.layout, {second: (2, 7)})
        self.assertEqual(s.context[0]["position"], "Trang 2 · Đoạn 2 · Dòng 7")
        self.assertEqual(s.layout_pending, (s.doc, s.cancel_ai, [second]))

    def test_apply_all_repeated_word_and_length_change(self):
        self.assertEqual(self.apply(self.ids), 2)
        self.assertEqual(self.word.raw, "đúng và tốt\r")
        self.assertEqual(self.session.context, [])

    def test_separate_edits_before_saving_file(self):
        self.assertEqual(self.apply(self.ids[:1]), 1)
        self.assertEqual(self.word.raw, "đúng và sai\r")
        self.assertEqual(self.apply(self.ids[:1]), 0)
        self.assertEqual(self.apply(self.ids[1:]), 1)
        self.assertEqual(self.word.raw, "đúng và tốt\r")

    def test_reject_unverified_edits(self):
        self.assertEqual(self.apply(["unknown"]), 0)
        self.word.ReadOnly = True
        self.assertEqual(self.apply(self.ids), 0)
        self.word = EditableWord("sai và khác\r")
        self.assertEqual(self.apply(self.ids), 0)
        self.assertEqual(self.word.raw, "sai và khác\r")
        self.assertEqual(len(self.session.context), 2)

    def test_table_manual_breaks_in_repeated_and_missing_words(self):
        raw = "Đầu\r(Phòng \vPhòng không)\r\x07Thông tin, mẫu vật \vKH&CN\r\x07\r\x07Sau\r"
        word = EditableWord(raw)
        phrase = "Thông tin, mẫu vật KH&CN"
        done = set()
        replace_ranges(word, [
            ((2, 1, "Phòng Phòng", "(Phòng Phòng không)"), "Phòng", "remove"),
            ((3, 0, phrase, phrase), phrase + " và tài liệu", "append"),
        ], lambda: True, done)
        self.assertEqual(done, {"remove", "append"})
        self.assertEqual(word.raw, raw.replace("Phòng \vPhòng", "Phòng")
                         .replace("KH&CN", "KH&CN và tài liệu"))

    def test_do_not_replace_structural_marks(self):
        for separator in ("\t", "\f", "\r\x07"):
            raw = "sai" + separator + "sai\r"
            word = EditableWord(raw)
            done = set()
            replace_ranges(word, [((1, 0, "sai sai", "sai sai"), "sai", "x")], lambda: True, done)
            self.assertFalse(done)
            self.assertEqual(word.raw, raw)

    def test_overlap_is_skipped(self):
        text = self.word.raw[:-1]
        done = set()
        replace_ranges(self.word, [((1, 0, text, text), "other", "a"),
                                   ((1, 7, "sai", text), "tốt", "b")], lambda: True, done)
        self.assertEqual(done, {"b"})
        self.assertEqual(self.word.raw, "sai và tốt\r")
