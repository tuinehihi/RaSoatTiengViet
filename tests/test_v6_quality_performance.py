"""Regression tests for V6 lexical, context, caching and concurrent paths."""
import unittest
from dataclasses import replace
from threading import Condition, Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
from checker import engine
from checker.engine import Edit, Scanner
from documents.sources import Document, paragraphs
from language.vietnamese_words import words, safe_cut
from language.language_quality import (canonical_grammar, corrected_text, rule_candidates,
                              resolve_conflicts, review_window)
from language.grammar_checks import validate_grammar
from language.grammar_review import review_candidates
from checker.scan_pipeline import prefetch, batches
from checker.model_batching import window_spans, windowed_generation
from app_session.layout_pipeline import queue_layout
from app_session.issue_rows import make_row, issue_anchor


class LexicalQualityTests(unittest.TestCase):
    def test_compounds_keep_exact_offsets(self):
        text = 'Không quản lý, điều hành và tổ chức kinh tế.'
        result = words(text)
        self.assertIn('quản lý',[w.text for w in result])
        self.assertIn('điều hành',[w.text for w in result])
        self.assertTrue(all(text[w.start:w.end] == w.text for w in result))

    def test_no_merge_across_punctuation(self):
        self.assertNotIn('quản lý',[w.text for w in words('quản, lý')])

    def test_safe_cut_does_not_break_compound(self):
        text = 'Đơn vị quản lý điều hành.'
        cut = safe_cut(text,12,13)
        self.assertNotIn(cut,range(text.index('quản')+1,text.index('lý')+2))

    def test_false_insertion_inside_compound(self):
        text = 'Họ quản lý công việc.'
        edit = Edit('thieu_tu','quản lý','quản trực tiếp lý','test',text.index('quản'))
        self.assertIsNotNone(validate_grammar(text,edit))
        self.assertIsNone(canonical_grammar(text,edit))

    def test_full_clause_expansion(self):
        text = 'Đây là một những vấn đề cần xử lý.'
        edit = Edit('thieu_tu','một những','một trong những','test',7)
        expanded = canonical_grammar(text,edit)
        self.assertEqual(expanded.original,text[:-1])
        self.assertEqual(corrected_text(text,expanded),'Đây là một trong những vấn đề cần xử lý.')

    def test_long_anchor_compact_context(self):
        text = 'Nội dung ' * 55 + 'đây là một những vấn đề cần xử lý.'
        edit = Edit('thieu_tu','một những','một trong những','test',text.index('một những'))
        expanded = canonical_grammar(text,edit)
        self.assertIsNotNone(expanded)
        self.assertLessEqual(len(expanded.original),420)
        self.assertEqual(corrected_text(text,expanded),corrected_text(text,edit))

    def test_rules_detect_without_model_suggestion(self):
        text = 'Đơn vị chịu nhiệm trước cấp trên.'
        edits = list(rule_candidates(text,Edit))
        self.assertEqual(len(edits),1)
        self.assertEqual(corrected_text(text,edits[0]),'Đơn vị chịu trách nhiệm trước cấp trên.')

    def test_reduplication_protected(self):
        self.assertEqual(list(rule_candidates('Phong trào lan đến nhà nhà.',Edit)),[])

    def test_repeated_phrase_detected(self):
        text = 'Họ thực hiện thực hiện nhiệm vụ.'
        edits = list(rule_candidates(text,Edit))
        self.assertTrue(any(corrected_text(text,e)=='Họ thực hiện nhiệm vụ.' for e in edits))

    def test_conflicting_alternatives_suppressed(self):
        part = paragraphs('Họ đã bản hồ sơ.')[0]
        a = Edit('chinh_ta','bản','bàn','test',part.text.index('bản'))
        b = replace(a,suggestion='bán')
        self.assertEqual(resolve_conflicts([(part,a),(part,b)]),[])

    def test_exact_duplicate_keeps_stronger_evidence(self):
        part = paragraphs('Rà chinh tả.')[0]
        a = Edit('chinh_ta','chinh','chính','test',3,evidence='structural')
        b = replace(a,evidence='semantic')
        result = resolve_conflicts([(part,a),(part,b)])
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][1].evidence,'semantic')

    def test_review_window_keeps_full_target_sentence(self):
        text = 'Nội dung đã đúng. '*120+'Đây là một những vấn đề.'
        edit = Edit('thieu_tu','một những','một trong những','test',text.index('một những'))
        window,local = review_window(text,edit)
        self.assertIn('Đây là một những vấn đề.',window)
        self.assertEqual(window[local.start:local.start+len(local.original)],local.original)
        self.assertLessEqual(len(window),1800)

    def test_oversized_unbroken_sentence_not_truncated_for_review(self):
        text = 'Nội dung '*250+'một những vấn đề.'
        edit = Edit('thieu_tu','một những','một trong những','test',text.index('một những'))
        self.assertIsNone(review_window(text,edit))


class IncrementalTests(unittest.TestCase):
    def test_incremental_semantic_cache_reuses_unchanged_parent(self):
        one = 'Đây là một những vấn đề.'
        old = Document('test','test',paragraphs(one+'\rNội dung cũ.'))
        new = Document('test','test',paragraphs(one+'\rNội dung mới.'))
        scanner,pub = Scanner(),Mock()
        edit = Edit('thieu_tu','một những','một trong những','test',7)
        def detect(model,texts,*args,**kwargs):
            return tuple((edit,) if text==one else () for text in texts)
        with patch('checker.engine.check_model'),patch('checker.engine.scan_batch',side_effect=detect) as scan,\
             patch('checker.engine.request_ollama',return_value={'response':'{"xac_nhan":[1]}'}) as review:
            scanner.scan(old,'mock',Event(),pub,missing_only=True)
            scanner.scan(new,'mock',Event(),pub,missing_only=True)
        self.assertEqual(review.call_count,1)
        self.assertEqual(scan.call_args.args[1],['Nội dung mới.'])
        self.assertEqual(scanner.last_stats.reused,1)
        self.assertEqual(len(pub.call_args.args[2]),1)

    def test_cross_segment_anchor_is_real_parent_and_navigable(self):
        text = 'Nội dung đã được trình bày rõ ràng và đây là một những vấn đề cần xử lý.'
        document = Document('test','test',paragraphs(text))
        p = document.parts[0]
        start = text.index('một những')
        segment = replace(p,text=text[start:],offset=start)
        edit = Edit('thieu_tu','một những','một trong những','test',0)
        pub = Mock()
        with patch('checker.engine.segments',return_value=[segment]),patch('checker.engine.check_model'),\
             patch('checker.engine.scan_batch',return_value=((edit,),)),\
             patch('checker.engine.request_ollama',return_value={'response':'{"xac_nhan":[1]}' }):
            Scanner().scan(document,'mock',Event(),pub,missing_only=True)
        part,actual = pub.call_args.args[2][0]
        self.assertEqual(part,p)
        row = make_row(part,actual,{})
        self.assertTrue(row['can_navigate'])
        self.assertEqual(text[row['anchor']:row['anchor']+len(actual.original)],actual.original)

    def test_skipped_local_output_not_cached(self):
        scanner = Scanner()
        worker = Mock()
        worker.correct.return_value=['abc']
        worker.last_limits={'input_limit':1,'output_limit':0}
        scanner.correct_sentences(worker,'nom',['abc'],Event())
        scanner.correct_sentences(worker,'nom',['abc'],Event())
        self.assertEqual(worker.correct.call_count,2)

    def test_rule_candidate_survives_without_llm_for_vit5(self):
        doc = Document('test','test',paragraphs('Họ đã đã nộp hồ sơ.'))
        worker,pub = Mock(),Mock()
        worker.correct.side_effect=lambda model,texts,cancel:list(texts)
        Scanner().scan(doc,'vit5',Event(),pub,missing_only=True,corrector=worker)
        self.assertEqual(len(pub.call_args.args[2]),1)
        self.assertEqual(pub.call_args.args[2][0][1].evidence,'rule')

    def test_semantic_window_verdict_is_distinguished(self):
        text = 'Nội dung đã đúng. '*120+'Đây là một những vấn đề.'
        edit = Edit('thieu_tu','một những','một trong những','test',text.index('một những'))
        state = {}
        req = Mock(return_value={'response':'{"xac_nhan":[1]}'})
        self.assertEqual(review_candidates(req,'mock',[(text,edit)],Event(),state),{0})
        self.assertEqual(state['verified'],{0})
        self.assertEqual(state['windowed'],{0})

    def test_fallback_not_marked_verified(self):
        text = 'Đây là một những vấn đề.'
        state = {}
        e = Edit('thieu_tu','một những','một trong những','test',7)
        self.assertEqual(review_candidates(Mock(side_effect=RuntimeError()),'mock',[(text,e)],Event(),state),{0})
        self.assertEqual(state['verified'],set())


class PipelineTests(unittest.TestCase):
    def test_prefetch_overlaps_next_detection(self):
        started = Event()
        def detect(group):
            if group==['B']:
                started.set()
            return group[0]
        stream = prefetch(iter([['A'],['B']]),detect,Event())
        self.assertEqual(next(stream),(['A'],'A'))
        self.assertTrue(started.wait(1))
        self.assertEqual(list(stream),[(['B'],'B')])

    def test_prefetch_cancellation_no_second_publication(self):
        cancel = Event()
        stream = prefetch(iter([['A'],['B']]),lambda group:group, cancel)
        next(stream)
        cancel.set()
        self.assertEqual(list(stream),[])

    def test_prefetch_two_workers_overlap_and_keep_order(self):
        second = Event()
        def detect(group):
            if group == ['A']:
                self.assertTrue(second.wait(2))  # chỉ qua khi lô B chạy song song / passes only if batch B overlaps
            else:
                second.set()
            return group[0]
        stream = prefetch(iter([['A'],['B'],['C']]), detect, Event(), workers=2)
        self.assertEqual([result for _, result in stream], ['A', 'B', 'C'])

    def test_bounded_batching(self):
        self.assertEqual(list(batches(['abc','de','fghi'],2,5)),[['abc','de'],['fghi']])

    def test_layout_coalesces_and_deduplicates(self):
        part=paragraphs('Rà chinh tả.')[0]
        doc=Document('x','x',(part,))
        cancel=Event()
        session=SimpleNamespace(wake=Condition(),layout_requested=set(),layout_pending=None)
        a=(part,Edit('chinh_ta','chinh','chính','test',3))
        b=(part,Edit('chinh_ta','tả','tã','test',9))
        with session.wake:
            queue_layout(session,doc,cancel,[a]); queue_layout(session,doc,cancel,[a,b])
        self.assertEqual(session.layout_pending[2],[a,b])


class ModelBatchingTests(unittest.TestCase):
    class Tokenizer:
        def encode(self,text,**kwargs): return list(range(len(text.split())))

    def test_grammar_split_only_at_clause(self):
        text = 'Một hai ba; bốn năm sáu.'
        spans = window_spans(text,self.Tokenizer(),'',3,grammar=True)
        self.assertEqual([text[a:b] for a,b in spans],['Một hai ba;','bốn năm sáu.'])
        self.assertIsNone(window_spans('Một hai ba bốn năm',self.Tokenizer(),'',3,grammar=True))

    def test_microbatch_order_and_all_or_nothing_windows(self):
        texts=['Một hai ba; bốn năm sáu.','một câu']
        def generate(batch,status):
            status.extend('bốn' not in text for text in batch)
            return [text.upper() for text in batch],{'input_limit':0,'output_limit':sum(not x for x in status)}
        outputs,limits=windowed_generation(generate,self.Tokenizer(),texts,'',3,grammar=True)
        self.assertEqual(outputs,[texts[0],'MỘT CÂU'])
        self.assertEqual(limits['output_limit'],1)

    def test_runtime_config_bounds(self):
        from checker.runtime_options import options
        with patch.dict('os.environ',{'RSV_CPU_THREADS':'999','RSV_LOCAL_BATCH':'0','RSV_DEVICE':'bad'}):
            self.assertEqual((options().cpu_threads,options().local_batch,options().device),(32,1,'cpu'))

    def test_worker_load_cpu_with_stub_backend(self):
        # Detect local name shadowing and runtime setup without model weights.
        from ai.spelling_worker import load
        import sys
        torch = SimpleNamespace(set_num_threads=Mock(),set_num_interop_threads=Mock(),cuda=SimpleNamespace(is_available=lambda:False))
        tokenizer=Mock(); model=Mock()
        transformer=SimpleNamespace(AutoTokenizer=SimpleNamespace(from_pretrained=lambda *a,**k:tokenizer),
                                    AutoModelForSeq2SeqLM=SimpleNamespace(from_pretrained=lambda *a,**k:model))
        with patch.dict(sys.modules,{'torch':torch,'transformers':transformer}),patch.dict('os.environ',{'RSV_DEVICE':'cpu'}):
            self.assertTrue(callable(load('vit5','unused')))
        torch.set_num_threads.assert_called_once()


class MetricsTests(unittest.TestCase):
    def test_exact_edit_metrics(self):
        from language.quality_metrics import Evaluation
        a=('chinh_ta',1,'a','b'); b=('thieu_tu',4,'','c'); c=('thua_tu',8,'x','')
        evaluation=Evaluation()
        evaluation.add({a,b},{a,c},0.02)
        result=evaluation.report()['micro']
        self.assertEqual((result['tp'],result['fp'],result['fn']),(1,1,1))
        self.assertEqual(result['f1'],0.5)

    def test_empty_metrics_not_fake_perfect(self):
        from language.quality_metrics import scores
        self.assertIsNone(scores(0,0,0)['precision'])

    def test_whitespace_sentence_offsets(self):
        text='  Câu thứ nhất. Câu thứ hai.'
        self.assertTrue(all(text[start:start+len(sentence)]==sentence for start,sentence in engine.sentence_spans(text)))


if __name__=='__main__': unittest.main()
