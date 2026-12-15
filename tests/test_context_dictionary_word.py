"""Kiểm thử hồi quy từ ảnh và các thao tác mới trong ứng dụng."""

import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, PropertyMock, patch
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from checker.engine import Edit, correction_preview, missing_edits, scan_batch, spelling_edits, segments
from documents.library import Corrections, FileSelection
from documents.sources import Document, paragraphs, pdf_parts
from test_word_navigation import FakeWord
from app_session.issue_registry import IssueRegistry
from app_session.issue_rows import make_row, row_key


class ContextTests(unittest.TestCase):
    def test_local_sentence_cache_only_reuses_identical_input_for_same_model(self):
        from checker.engine import Scanner

        scanner = Scanner()
        corrector = Mock()
        corrector.correct.side_effect = lambda model, texts, cancelled: [model + ":" + text for text in texts]
        self.assertEqual(scanner.correct_sentences(corrector, "nom", ["A", "B", "A"], Event()),
                         ["nom:A", "nom:B", "nom:A"])
        self.assertEqual(scanner.correct_sentences(corrector, "nom", ["B", "C"], Event()), ["nom:B", "nom:C"])
        self.assertEqual(scanner.correct_sentences(corrector, "vit5", ["B"], Event()), ["vit5:B"])
        self.assertEqual([call.args[1] for call in corrector.correct.call_args_list], [["A", "B"], ["C"], ["B"]])

    def test_context_distinguishes_sensible_and_misspelled_phrases(self):
        for before, after in (
            ("Ban tổ chức bảo đảm tiến độ.", "Ban tổ chức bão đảm tiến độ."),
            ("Các đơn vị giữ gìn trật tự.", "Các đơn vị giữ nhìn trật tự."),
            ("Hoạt động diễn ra vào ngày mai.", "Hoạt động diễn ra vào ngày mài."),
        ):
            self.assertEqual(list(spelling_edits(before, after)), [], before)
        self.assertEqual([e.suggestion for e in spelling_edits(
            "Họ bão đảm tiến độ.", "Họ bảo đảm tiến độ.")], ["bảo"])

    def test_spell_reviewer_uses_full_context_and_keeps_only_confirmed_changes(self):
        from checker.engine import review_spelling

        text = "Đoàn đang họp. Họ đã bản với đơn vị về hồ sơ. Công việc diễn ra tốt đẹp."
        edits = (Edit("chinh_ta", "bản", "bàn", "", text.index("bản")),
                 Edit("chinh_ta", "đơn", "đồn", "", text.index("đơn")))
        with patch("checker.engine.request_ollama", return_value={"response": '{"xac_nhan":[1]}'}) as request:
            self.assertEqual(review_spelling("test", [text], [edits]), [(edits[0],)])
        payload = request.call_args.args[1]
        self.assertIn("Đoàn đang họp.", payload["prompt"])
        self.assertIn("Họ đã bàn với đơn vị về hồ sơ.", payload["prompt"])

    def test_local_spell_scan_retries_semantic_filter_after_ollama_recovers(self):
        from checker.engine import OllamaUnavailable, Scanner

        text = "Họ đã bàn với đơn vị về hồ sơ."
        document = Document("Test", "test", paragraphs(text))
        corrector = Mock()
        corrector.correct.return_value = (text.replace("bàn", "bán"),)
        scanner, publish = Scanner(), Mock()
        with patch("checker.engine.check_model", side_effect=OllamaUnavailable("offline")):
            scanner.scan(document, "nom", Event(), publish, corrector=corrector, spelling_reviewer="test")
        self.assertEqual([edit.suggestion for _, edit in publish.call_args.args[2]], ["bán"])
        with patch("checker.engine.check_model"), patch("checker.engine.request_ollama", return_value={"response": '{"xac_nhan":[]}'}) as request:
            scanner.scan(document, "nom", Event(), publish, corrector=corrector, spelling_reviewer="test")
            self.assertEqual(publish.call_args.args[2], [])
            scanner.scan(document, "nom", Event(), publish, corrector=corrector, spelling_reviewer="test")
            request.assert_called_once()

    def test_correct_phrases_are_not_spelling_errors(self):
        for before, after in (
            ("Gián tiếp thông qua tổ chức nước ngoài.", "Giao tiếp thông qua tổ chức nước ngoài."),
            ("Câu 6", "Cầu 6"),
            ("Lực lượng vũ trang nhân dân làm nòng cốt.", "Lực lượng vũ trang nhân dân là nòng cốt."),
        ):
            self.assertEqual(list(spelling_edits(before, after)), [], before)
        self.assertEqual([e.suggestion for e in spelling_edits(
            "Nêu ý kiếng về vấn đề này.", "Nêu ý kiến về vấn đề này.")], ["kiến"])
        self.assertEqual([e.suggestion for e in spelling_edits("Cẩu 6", "Câu 6")], ["Câu"])

    def test_sentence_structure_and_preview(self):
        sentence = "Đây là một những vấn đề cần xử lý."
        edit, = missing_edits(sentence, "Đây là một trong những vấn đề cần xử lý.")
        self.assertEqual(edit.kind, "thieu_tu")
        self.assertIn(("trong", True), correction_preview(sentence, edit))
        duplicate = "Họ đã đã nộp hồ sơ."
        edit, = missing_edits(duplicate, "Họ đã nộp hồ sơ.")
        self.assertEqual(edit.kind, "thua_tu")
        self.assertIn(("đã", True), correction_preview(duplicate, edit))
        self.assertEqual(list(missing_edits("Họ không nộp hồ sơ.", "Họ nộp hồ sơ.")), [])

    def test_ollama_removal_preserves_meaning_for_negation(self):
        text = "Nhóm đã tiếp tục tiến hành thực hiện công việc. Họ không nộp hồ sơ."
        errors = [
            {"id": 1, "loai": "thua_tu", "goc": "tiếp tục tiến hành thực hiện",
             "sua": "tiếp tục thực hiện", "ly_do": "Động từ trùng ý."},
            {"id": 1, "loai": "thua_tu", "goc": "Họ không nộp", "sua": "Họ nộp",
             "ly_do": "Câu ngắn hơn."},
        ]
        with patch("checker.engine.request_ollama", return_value={"response": json.dumps({"loi": errors})}):
            (edits,) = scan_batch("test", [text], missing_only=True)
        self.assertEqual([edit.suggestion for edit in edits], ["tiếp tục thực hiện"])


class DictionaryTests(unittest.TestCase):
    def test_edit_delete_and_reject_stale_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Corrections(Path(folder) / "dictionary.sqlite3")
            store.accept("ĐU/e")
            store.accept("BS")
            store.save({("nhiêm vụ", "nhiệm vụ")})
            self.assertFalse(store.change("accepted", ["ĐU/e"], ["BS"]))
            self.assertTrue(store.change("accepted", ["ĐU/e"], ["ĐU/tđ"]))
            self.assertFalse(store.change("accepted", ["ĐU/e"], None))
            self.assertTrue(store.change("corrections", ["nhiêm vụ", "nhiệm vụ"], ["nhiậm vụ", "nhiệm vụ"]))
            self.assertTrue(store.change("corrections", ["nhiậm vụ", "nhiệm vụ"], None))
            self.assertEqual(store.accepted(), ("BS", "ĐU/tđ"))
            self.assertEqual(store.entries(), ())


class LocalWorkerTests(unittest.TestCase):
    def test_worker_releases_after_idle_deadline(self):
        from queue import Queue
        from ai.spelling import LocalCorrector

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = root / "models" / "nom-onnx"
            model.mkdir(parents=True)
            (model / "config.json").touch()
            worker = LocalCorrector(root, root / "worker.py")
            process = worker.process = Mock()
            process.poll.return_value = None
            worker.replies = Queue()
            worker.replies.put('{"texts":["chính"]}')
            with patch("ai.spelling.Timer") as timer:
                self.assertEqual(worker.correct("nom", ["chinh"], Event()), ["chính"])
                timer.return_value.start.assert_called_once()
                worker.idle_deadline = 0
                timer.call_args.args[1]()
            process.kill.assert_called_once()
            self.assertIsNone(worker.process)


class WordTests(unittest.TestCase):
    def test_word_index_preserves_exact_bounds_and_rejects_stale_text(self):
        from documents.sources import WordTextIndex, word_bounds

        text = "😀 mở đầu.\r\r Từ\x07  chi\u0301nh ở đây.\r"
        index = WordTextIndex(text, 12)
        expected = "Từ chính ở đây."
        target = 3, 3, "chính", expected
        self.assertEqual(index.bounds(*target), word_bounds(12, text, *target))
        self.assertIsNotNone(index.bounds(*target))
        self.assertIsNone(index.bounds(3, 3, "chính", expected + " Đã sửa."))

    def test_corrected_issues_are_not_relocated(self):
        from word_com.word_mapping import relocate_word_target
        for old, new, original in (
            ("Rà chinh tả.", "Rà chính tả.", "chinh"),
            ("Đây là một những việc cần làm.", "Đây là một trong những việc cần làm.", "một những"),
            ("Họ đã đã nộp hồ sơ.", "Họ đã nộp hồ sơ.", "đã đã"),
        ):
            with self.subTest(old=old):
                self.assertIsNone(relocate_word_target(old, new, (1, old.index(original), original, old)))

    def test_native_selection_preserves_existing_highlight(self):
        from word_com.word_access import navigate_word_range
        from test_word_navigation import FakeRange
        doc = FakeWord("Họ đã đã nộp hồ sơ.\r")
        # Any attempt to write a highlight is a regression.
        with patch.object(FakeRange, "HighlightColorIndex", new_callable=PropertyMock, create=True) as color, \
                patch("word_com.word_access.activate_word_window", return_value=True):
            self.assertEqual(navigate_word_range(doc, 1, 6, "đã", "Họ đã đã nộp hồ sơ."), "OK")
            color.assert_not_called()
        self.assertEqual(doc.selected, (6, 8))
        self.assertEqual(doc.raw, "Họ đã đã nộp hồ sơ.\r")

    def test_relocation_keeps_other_unfixed_issue(self):
        from word_com.word_mapping import relocate_word_target
        old = "Rà chinh tả và nghia."
        new = old.replace("chinh", "chính")
        self.assertIsNone(relocate_word_target(old, new, (1, 3, "chinh", old)))
        self.assertEqual(relocate_word_target(old, new, (1, old.index("nghia"), "nghia", old)),
                         (1, new.index("nghia"), "nghia", new))

    def test_confirmation_and_dismissal_retire_only_matching_issues(self):
        from app import Session
        with tempfile.TemporaryDirectory() as folder, patch("app_session.session.Thread"):
            session = Session(Path(folder) / "dictionary.sqlite3")
            session.mode = "word"
            before = "chinh và nghia.\r"
            part, = paragraphs(before)
            session.doc = Document("Word", "test.docx", (part,), word_text=before)
            session.context = [make_row(part, Edit("chinh_ta", old, new, "", before.index(old)), {})
                               for old, new in (("chinh", "chính"), ("nghia", "nghĩa"))]
            scope = session.dismiss_scope()
            session.issue_registry.publish(scope, session.doc, session.context, row_key)
            first, second = session.context
            with patch("app_session.session.jump_to_word", return_value="OK") as jump:
                self.assertTrue(session.navigate(scope, first["issue_id"]))
                self.assertTrue(session.confirm_correct(scope, list(row_key(first))))
                self.assertEqual(session.navigate_detail(scope, first["issue_id"])["code"], "STALE_SNAPSHOT")
                self.assertTrue(session.navigate(scope, second["issue_id"]))
                self.assertTrue(session.dismiss(scope, list(row_key(second))))
                self.assertEqual(session.navigate_detail(scope, second["issue_id"])["code"], "STALE_SNAPSHOT")
                self.assertEqual(jump.call_count, 2)
            self.assertEqual(session.corrections.accepted(), ("chinh",))

    def test_word_navigation_rejects_an_ambiguous_duplicate_inserted_before_target(self):
        from documents.sources import relocate_word_target

        self.assertIsNone(relocate_word_target(
            "Mở đầu.\rCuối chinh.\r", "Mở đầu.\rCuối chinh.\rCuối chinh.\r",
            (2, 5, "chinh", "Cuối chinh."),
        ))

    def test_click_uses_verified_rebound_issue_and_rejects_retired_issue(self):
        from app import Session
        with tempfile.TemporaryDirectory() as folder, patch("app_session.session.Thread"):
            session = Session(Path(folder) / "dictionary.sqlite3")
            session.mode = "word"
            before = "Cuối chinh.\r"
            part, = paragraphs(before)
            session.doc = Document("Word", "test.docx", (part,), word_text=before)
            row = make_row(part, Edit("chinh_ta", "chinh", "chính", "", 5), {})
            session.context = [row]
            scope = session.dismiss_scope()
            session.issue_registry.publish(scope, session.doc, session.context, row_key)
            snapshot = session.state(-1)
            after = "Mở đầu.\rCuối chinh.\r"
            session.doc = Document("Word", "test.docx", paragraphs(after), word_text=after)
            session.snapshot_version += 1
            new_row = make_row(session.doc.parts[1], Edit("chinh_ta", "chinh", "chính", "", 5), {})
            session.issue_registry.rebind(row_key(row), row_key(new_row))
            session.context = [new_row]
            session.issue_registry.publish(session.dismiss_scope(), session.doc, session.context, row_key)
            with patch("app_session.session.jump_to_word", return_value="OK") as jump:
                self.assertTrue(session.navigate(snapshot["dismiss_scope"], list(row_key(row))))
                self.assertEqual(jump.call_args.args, ("test.docx", after, (2, 5, "chinh", "Cuối chinh.")))
                session.context = []
                session.issue_registry.publish(session.dismiss_scope(), session.doc, [], row_key)
                self.assertEqual(session.navigate_detail(scope, row["issue_id"])["code"], "STALE_SNAPSHOT")
                jump.assert_called_once()

    def test_word_navigation_survives_inserting_another_paragraph(self):
        from word_com.word_access import jump_to_word
        doc = FakeWord("Mở đầu.\rThêm đoạn mới.\rCuối chinh.\r")
        doc.FullName = "test.docx"
        # Bypass the STA dispatcher only for this fake COM object.
        with patch("word_com.word_access.word_com"), patch("word_com.word_access.active_word_document", return_value=doc), \
                patch("word_com.word_access.activate_word_window", return_value=True):
            result = jump_to_word.__wrapped__("test.docx", "Mở đầu.\rCuối chinh.\r", (2, 5, "chinh", "Cuối chinh."))
        self.assertEqual(result, "OK")
        start = doc.raw.index("chinh")
        self.assertEqual(doc.selected, (start, start + 5))

    def test_word_selection_fallback_when_the_view_rejects_scroll(self):
        from word_com.word_access import navigate_word_range
        doc = FakeWord("Từ chinh.\r")
        doc.ActiveWindow.ScrollIntoView = Mock(side_effect=RuntimeError("Outline view"))
        with patch("word_com.word_access.activate_word_window", return_value=True):
            self.assertEqual(navigate_word_range(doc, 1, 3, "chinh", "Từ chinh."), "OK")
        self.assertEqual(doc.selected, (3, 8))
        self.assertEqual(doc.ActiveWindow.Selection.Text, "chinh")
        self.assertEqual(doc.raw, "Từ chinh.\r")

    def test_multi_pdf_uses_document_page_paragraph_and_line(self):
        from app import make_row

        with tempfile.TemporaryDirectory() as folder:
            files = tuple(Path(folder) / name for name in ("mot.pdf", "hai.pdf"))
            for path in files:
                path.touch()
            parts = tuple(pdf_parts("Dòng một.\nDòng hai có lổi.\n\nDòng bốn.", 3))
            with patch("documents.library.read_file", return_value=Document("PDF", "pdf", parts)):
                selected = FileSelection(files).read(False, {})
            part = next(part for part in selected.parts if part.filename == "mot.pdf")
            row = make_row(part, Edit("chinh_ta", "lổi", "lỗi", "", part.text.index("lổi")), {})
            self.assertEqual(row["position"], "mot.pdf · Trang 3 · Đoạn 1 · Dòng 2")

    def test_offsets_survive_splitting_and_unicode_normalization(self):
        from documents.sources import word_span

        raw = "😀  Mở đầu. " + "Nội dung mẫu. " * 45 + "Từ sai chinh ở cuối."
        part, = paragraphs(raw)
        segment = next(s for s in segments([part]) if "chinh" in s.text)
        start = segment.offset + segment.text.index("chinh")
        lower, upper = word_span(raw, start, start + len("chinh"))
        self.assertEqual(raw.encode("utf-16-le")[2 * lower:2 * upper].decode("utf-16-le"), "chinh")
        self.assertEqual(segment.paragraph, 1)
        decomposed = "a  chi\u0301nh."
        lower, upper = word_span(decomposed, 2, 7)
        self.assertEqual(decomposed[lower:upper], "chi\u0301nh")

    def test_word_scrolls_and_selects_only_matching_range(self):
        from word_com.word_access import navigate_word_range
        doc = FakeWord("Từ chinh.\rCuối chinh.\r")
        with patch("word_com.word_access.activate_word_window", return_value=True):
            self.assertEqual(navigate_word_range(doc, 2, 5, "chinh", "Cuối chinh."), "OK")
        self.assertEqual(doc.selected, (15, 20))
        self.assertTrue(doc.scrolled)
        self.assertEqual(doc.ActiveWindow.Selection.Text, "chinh")
        doc.selected = None
        self.assertEqual(navigate_word_range(doc, 2, 5, "chinh", "Đoạn đã thay đổi."), "INVALID_OFFSET")
        self.assertIsNone(doc.selected)


if __name__ == "__main__":
    unittest.main()
