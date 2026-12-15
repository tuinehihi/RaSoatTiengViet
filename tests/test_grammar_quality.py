"""Regression coverage for context-aware grammar and safe model edits."""
import json
import unittest
from dataclasses import replace
from threading import Event
from unittest.mock import Mock, patch
from checker import engine
from checker.engine import Edit, Scanner, scan_batch, missing_edits, correction_preview
from language.grammar_checks import validate_grammar, paragraph_edit, conservative_accept, changed_spans
from language.grammar_review import review_candidates
from documents.sources import Document, Part, paragraphs

TEXT = ('Đầu tư kinh doanh có đầu tư thành lập tổ chức kinh tế hoặc có chi phối '
        'nhưng không quản lý, điều hành; tham gia quản lý, điều hành, kể cả trường hợp '
        'có đầu tư thành lập tổ chức kinh tế hoặc có chi phối; duy trì khoản đầu tư '
        'kinh doanh có xung đột lợi ích chưa được kiểm soát.')
BAD = 'không quản lý điều hành tham gia quản'


def model_reply(original, suggestion, kind='thieu_tu'):
    return {'response': json.dumps({'loi': [{'id': 1, 'loai': kind,
            'goc': original, 'sua': suggestion, 'ly_do': 'test'}]}, ensure_ascii=False)}


class GrammarQualityTests(unittest.TestCase):
    def test_exact_screenshot_candidate_rejected(self):
        with patch.object(engine, 'request_ollama', return_value=model_reply('không quản', BAD)):
            self.assertEqual(scan_batch('mock', [TEXT], missing_only=True), ((),))

    def test_local_repetition_rejected(self):
        corrected = TEXT.replace('không quản', BAD, 1)
        self.assertEqual(list(missing_edits(TEXT, corrected)), [])

    def test_cross_segment_duplicate(self):
        segment = Part('Đoạn 1', 'nhưng không quản', paragraph=1, offset=TEXT.index('nhưng'))
        edit = Edit('thieu_tu', 'không quản', BAD, '', segment.text.index('không quản'))
        self.assertIsNone(paragraph_edit(segment, TEXT, edit))

    def test_duplicate_preceding_phrase(self):
        text = 'Họ quản lý điều hành công việc.'
        edit = Edit('thieu_tu', 'công việc', 'quản lý điều hành công việc', '', text.index('công việc'))
        self.assertIsNone(validate_grammar(text, edit))

    def test_repeated_single_word(self):
        text = 'Họ đã nộp hồ sơ.'
        self.assertIsNone(validate_grammar(text, Edit('thieu_tu', 'đã', 'đã đã', '', 3)))

    def test_punctuation_removal_rejected(self):
        text = 'Họ thực hiện, báo cáo.'
        self.assertIsNone(validate_grammar(text, Edit('thieu_tu', 'thực hiện, báo cáo', 'thực hiện và báo cáo', '', 3)))

    def test_spacing_change_rejected(self):
        text = 'Họ thực hiện, báo cáo.'
        self.assertIsNone(validate_grammar(text, Edit('thieu_tu', 'thực hiện, báo cáo', 'thực hiện , rồi báo cáo', '', 3)))

    def test_negation_insertion_rejected(self):
        text = 'Họ nộp hồ sơ.'
        self.assertIsNone(validate_grammar(text, Edit('thieu_tu', 'Họ nộp', 'Họ không nộp', '', 0)))

    def test_numbers_protected(self):
        text = 'Đơn vị có 2 người.'
        self.assertIsNone(validate_grammar(text, Edit('thua_tu', '2 người', 'người', '', text.index('2'))))

    def test_pure_insertion_and_meaningful_span(self):
        text = 'Đây là một những vấn đề cần xử lý.'
        with patch.object(engine, 'request_ollama', return_value=model_reply('một những', 'một trong những')):
            (edit,), = scan_batch('mock', [text], missing_only=True)
        self.assertEqual(edit.original, text[:-1])
        self.assertEqual(edit.start, 0)
        self.assertIn(('trong', True), correction_preview(text, edit))
        self.assertTrue(conservative_accept(text, edit))

    def test_actual_missing_word_from_document(self):
        text = 'đầu tư thành lập chức kinh tế hoặc có chi phối.'
        corrected = 'đầu tư thành lập tổ chức kinh tế hoặc có chi phối.'
        edit, = missing_edits(text, corrected)
        self.assertTrue(conservative_accept(text, edit))
        self.assertEqual(text[:edit.start]+edit.suggestion+text[edit.start+len(edit.original):], corrected)

    def test_nonadjacent_repeated_phrase_not_blanket_rejected(self):
        text = 'Một đơn vị có trách nhiệm. Các đơn vị thực hiện nhiệm vụ.'
        edit = Edit('thieu_tu', 'Các đơn vị thực hiện', 'Các đơn vị có trách nhiệm thực hiện', '', text.index('Các'))
        self.assertIsNotNone(validate_grammar(text, edit))

    def test_multiple_disjoint_insertions_rejected(self):
        self.assertEqual(changed_spans('a b c', 'a x b y c'), ())

    def test_spelling_unrelated_rewrite_rejected(self):
        with patch.object(engine, 'request_ollama', return_value=model_reply('hồ sơ', 'văn bản', 'chinh_ta')):
            self.assertEqual(scan_batch('mock', ['Họ nộp hồ sơ.']), ((),))

    def test_semantic_review_can_reject_structurally_valid_edit(self):
        text = 'Họ hoàn thành nhiệm vụ.'
        edit = Edit('thieu_tu', 'hoàn thành', 'hoàn thành tốt', '', 3)
        request = Mock(return_value={'response': '{"xac_nhan": []}'})
        self.assertEqual(review_candidates(request, 'mock', [(text, edit)], Event()), set())
        payload = json.loads(request.call_args.args[1]['prompt'])[0]
        self.assertEqual(payload['doan_goc'], text)
        self.assertEqual(payload['doan_sua'], 'Họ hoàn thành tốt nhiệm vụ.')

    def test_semantic_review_approves_valid_candidate(self):
        text = 'Đây là một những vấn đề.'
        edit = Edit('thieu_tu', 'một những', 'một trong những', '', 7)
        request = Mock(return_value={'response': '{"xac_nhan": [1]}'})
        self.assertEqual(review_candidates(request, 'mock', [(text, edit)], Event()), {0})

    def test_unavailable_reviewer_conservative_fallback(self):
        text = 'Họ hoàn thành nhiệm vụ.'
        edit = Edit('thieu_tu', 'hoàn thành', 'hoàn thành tốt', '', 3)
        request = Mock(side_effect=RuntimeError('offline'))
        self.assertEqual(review_candidates(request, 'mock', [(text, edit)], Event()), set())
        text = 'Đây là một những vấn đề.'
        edit = Edit('thieu_tu', 'một những', 'một trong những', '', 7)
        self.assertEqual(review_candidates(request, None, [(text, edit)], Event()), {0})

    def test_bad_review_ids_reject_unverified_candidate(self):
        text = 'Họ hoàn thành nhiệm vụ.'
        edit = Edit('thieu_tu', 'hoàn thành', 'hoàn thành tốt', '', 3)
        request = Mock(return_value={'response': '{"xac_nhan": [true]}'})
        self.assertEqual(review_candidates(request, 'mock', [(text, edit)], Event()), set())

    def test_scanner_never_publishes_unconfirmed_grammar(self):
        doc = Document('test', 'test', paragraphs('Họ hoàn thành nhiệm vụ.'))
        pub = Mock()
        responses = [model_reply('hoàn thành', 'hoàn thành tốt'), {'response': '{"xac_nhan": []}'}]
        with patch.object(engine, 'check_model'), patch.object(engine, 'request_ollama', side_effect=responses):
            Scanner().scan(doc, 'mock', Event(), pub, missing_only=True)
        self.assertEqual(pub.call_args.args[2], [])

    def test_scanner_revalidates_cached_grammar(self):
        text = 'Đây là một những vấn đề.'
        doc = Document('test', 'test', paragraphs(text))
        pub = Mock()
        scanner = Scanner()
        responses = [model_reply('một những', 'một trong những'), {'response': '{"xac_nhan": [1]}'},
                     {'response': '{"xac_nhan": []}'}]
        with patch.object(engine, 'check_model'), patch.object(engine, 'request_ollama', side_effect=responses) as request:
            scanner.scan(doc, 'mock', Event(), pub, missing_only=True)
            self.assertEqual(len(pub.call_args.args[2]), 1)
            scanner.scan(doc, 'mock', Event(), pub, missing_only=True)
            self.assertEqual(pub.call_args.args[2], [])
            self.assertEqual(request.call_count, 3)

    def test_changed_parent_drops_grammar_even_when_span_survives(self):
        old = Document('test', 'test', paragraphs('Đây là một những vấn đề.'))
        new = Document('test', 'test', paragraphs('Đây là một những vấn đề. Mới thêm.'))
        part = old.parts[0]
        edit = Edit('thieu_tu', 'một những', 'một trong những', '', 7)
        self.assertEqual(list(engine.relocate_edits([(part, edit)], tuple(engine.segments(old.parts)),
                 tuple(engine.segments(new.parts)), old, new)), [])

    def test_clipped_clause_suppressed(self):
        parent = 'Đây là một những vấn đề cần xử lý.'
        part = Part('Đoạn 1', 'một những vấn đề', paragraph=1, offset=7)
        edit = Edit('thieu_tu', part.text, 'một trong những vấn đề', '', 0)
        self.assertIsNone(paragraph_edit(part, parent, edit))

    def test_first_pass_includes_neighbour_context(self):
        text = 'Đây là một những vấn đề.'
        with patch.object(engine, 'request_ollama', return_value=model_reply('một những', 'một trong những')) as req:
            scan_batch('mock', [text], missing_only=True, contexts={text: ('trước', 'sau')})
        self.assertIn('ngu_canh_lien_ke', req.call_args.args[1]['prompt'])


class TokenLimitTests(unittest.TestCase):
    def test_input_and_output_limit_do_not_publish_partial_text(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from ai.spelling_worker import bounded_generation

        class Tokenizer:
            pad_token_id = 0
            eos_token_id = 1
            def encode(self, text, **kwargs):
                return list(range(len(text)))
            def __call__(self, texts, **kwargs):
                self.batch = texts
                assert kwargs['truncation'] is False
                return {'input_ids': SimpleNamespace(shape=(len(texts), 5))}
            def batch_decode(self, outputs, **kwargs):
                return ['sửa đúng', 'bị cắt', 'thiếu EOS']

        tokenizer = Tokenizer()
        model = Mock()
        model.generation_config.eos_token_id = 1
        # 5*1.3+10 = 16 new tokens; forced EOS at the cap still counts as truncation.
        model.generate.return_value = [[0, 7, 1], [0]+[7]*15+[1], [0, 8, 9]]
        torch = SimpleNamespace(inference_mode=nullcontext)
        texts = ['a', 'x'*10, 'b', 'c']
        outputs, limits = bounded_generation(tokenizer, model, torch, texts, '', 5, 1, 'vit5')
        self.assertEqual(outputs, ['sửa đúng', 'x'*10, 'b', 'c'])
        self.assertEqual(limits, {'input_limit': 1, 'output_limit': 2})
        self.assertEqual(tokenizer.batch, ['a', 'b', 'c'])

    def test_all_oversized_inputs_skip_generation(self):
        from ai.spelling_worker import bounded_generation
        tokenizer = Mock()
        tokenizer.encode.return_value = [1, 2, 3, 4]
        model = Mock()
        output, limits = bounded_generation(tokenizer, model, Mock(), ['text'], '', 2, 1, 'vit5')
        self.assertEqual(output, ['text'])
        self.assertEqual(limits['input_limit'], 1)
        model.generate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
