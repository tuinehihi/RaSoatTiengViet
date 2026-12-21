"""Word integration tests with an editable main story and no Office dependency."""
from threading import Condition, Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app_session.issue_registry import IssueRegistry
from app_session.issue_rows import make_row, row_key
from app_session.session import Session
from checker.engine import Edit
from documents.document_types import Document, Part
from tests.test_word_navigation import FakeRange, FakeWord
from word_com.word_edits import replace_ranges


class EditableRange(FakeRange):
    Fields = InlineShapes = SimpleNamespace(Count=0)

    @FakeRange.Text.setter
    def Text(self, value):
        self.doc.__init__(self.doc.raw[:self.Start] + value + self.doc.raw[self.End:])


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

    def test_overlap_is_skipped(self):
        text = self.word.raw[:-1]
        done = set()
        replace_ranges(self.word, [((1, 0, text, text), "other", "a"),
                                   ((1, 7, "sai", text), "tốt", "b")], lambda: True, done)
        self.assertEqual(done, {"b"})
        self.assertEqual(self.word.raw, "sai và tốt\r")
