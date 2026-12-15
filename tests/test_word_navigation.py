"""Offline regression tests; fake COM covers selection logic, not Windows itself."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from threading import Condition, Lock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checker import engine
from app_session import session
from documents.document_types import Document, Part, paragraphs
from app_session.issue_registry import IssueRegistry
from app_session.issue_rows import make_row, row_key, issue_anchor
from word_com.word_mapping import (clean, normalize_with_map, width, WordTextIndex,
                          relocate_word_target, resolve_target, verified_offset)
from word_com.word_access import navigate_word_range


def utf16_slice(text, start, end):
    return text.encode('utf-16-le')[start*2:end*2].decode('utf-16-le')


class MappingTests(unittest.TestCase):
    def test_spaces_tabs_cells(self):
        raw = '  Đơn vị\t\t nhiêm   vụ\x07'
        text, spans = normalize_with_map(raw)
        self.assertEqual(text, 'Đơn vị nhiêm vụ')
        at = text.index('nhiêm')
        self.assertEqual(utf16_slice(raw, spans[at][0], spans[at+4][1]), 'nhiêm')

    def test_combining_repeated(self):
        raw = 'e\u0301é'
        text, spans = normalize_with_map(raw)
        self.assertEqual(text, 'éé')
        self.assertEqual(spans, ((0, 2), (2, 3)))

    def test_vietnamese_nfd(self):
        raw = 'nhiệm vụ'
        text, spans = normalize_with_map(raw)
        self.assertEqual(text, clean(raw))
        self.assertEqual(clean(utf16_slice(raw, spans[0][0], spans[-1][1])), text)

    def test_emoji_and_soft_hyphen(self):
        raw = '😀 nhiệm\u00ad vụ'
        text, spans = normalize_with_map(raw)
        at = text.index('nhiệm')
        self.assertEqual(spans[at][0], 3)
        self.assertEqual(text, '😀 nhiệm vụ')

    def test_blank_paragraphs(self):
        text = 'A\r\r😀 nhiêm vụ\r'
        idx = WordTextIndex(text)
        result = idx.bounds(3, 2, 'nhiêm', '😀 nhiêm vụ')
        self.assertEqual(utf16_slice(text, *result), 'nhiêm')

    def test_negative_offset(self):
        self.assertIsNone(WordTextIndex('A\r').bounds(1, -1, 'A', 'A'))

    def test_wrong_paragraph(self):
        self.assertIsNone(WordTextIndex('A\r').bounds(1, 0, 'A', 'B'))

    def test_repeated_exact_offset(self):
        self.assertEqual(verified_offset('sai sai', 'sai', 4), 4)
        self.assertIsNone(verified_offset('sai sai', 'sai'))

    def test_reject_partial_word(self):
        self.assertIsNone(verified_offset('sai_số', 'sai', 0))

    def test_hangul(self):
        self.assertEqual(normalize_with_map('가'), ('가', ((0,2),)))


class RelocationTests(unittest.TestCase):
    def test_insert_before(self):
        target = (2, 4, 'nhiêm', 'Lỗi nhiêm vụ.')
        self.assertEqual(relocate_word_target('A\rLỗi nhiêm vụ.\rB', 'A\rMới\rLỗi nhiêm vụ.\rB', target)[0], 3)

    def test_edit_two_paragraphs(self):
        target = (2, 4, 'nhiêm', 'Lỗi nhiêm vụ.')
        self.assertEqual(relocate_word_target('A\rLỗi nhiêm vụ.\rB', 'A mới\rLỗi nhiêm vụ khác.\rB', target),
                         (2, 4, 'nhiêm', 'Lỗi nhiêm vụ khác.'))

    def test_repeated_paragraph_ambiguous(self):
        self.assertIsNone(resolve_target(['sai ở đây'], ['sai ở đây', 'sai ở đây'], (1,0,'sai','sai ở đây')))

    def test_removed_error(self):
        self.assertIsNone(resolve_target(['Đơn vị nhiêm vụ'], ['Đơn vị nhiệm vụ'], (1,7,'nhiêm','Đơn vị nhiêm vụ')))

    def test_xml_unique(self):
        self.assertEqual(relocate_word_target(None, 'A\rĐơn vị nhiêm vụ', (1,7,'nhiêm','Đơn vị nhiêm vụ'))[0],2)

    def test_segment_hard_cut(self):
        old_text = 'a'*430 + ' Đơn vị nhiêm vụ kết thúc.'
        new_text = 'Đoạn mới\r' + old_text
        old = Document('x','x',paragraphs(old_text))
        new = Document('x','x',paragraphs(new_text))
        prev, cur = tuple(engine.segments(old.parts)),tuple(engine.segments(new.parts))
        part = next(x for x in prev if 'nhiêm' in x.text)
        edit = engine.Edit('chinh_ta','nhiêm','nhiệm','test',part.text.index('nhiêm'))
        result = list(engine.relocate_edits([(part,edit)],prev,cur,old,new))
        self.assertEqual(len(result),1)
        self.assertEqual(result[0][2].paragraph,2)
        self.assertEqual(issue_anchor(result[0][2],result[0][3]),old_text.index('nhiêm'))

    def test_ollama_repeated_context(self):
        text = 'Nhiêm sai. nhiêm vụ A và nhiêm vụ B.'
        response = {'response':json.dumps({'loi':[
            {'id':1,'loai':'chinh_ta','goc':'nhiêm','sua':'nhiệm','ly_do':'sai dấu',
             'context_before':'A và ','context_after':' vụ B.'},
        ]})}
        with patch.object(engine,'request_ollama',return_value=response):
            edits=engine.scan_batch('mock',[text])[0]
        self.assertEqual(len(edits),1)
        self.assertEqual(edits[0].start,text.rfind('nhiêm'))

    def test_ollama_ambiguous_rejected(self):
        response={'response':json.dumps({'loi':[{'id':1,'loai':'chinh_ta','goc':'nhiêm','sua':'nhiệm','ly_do':'test','context_before':'','context_after':''}]})}
        with patch.object(engine,'request_ollama',return_value=response):
            self.assertEqual(engine.scan_batch('mock',['nhiêm và nhiêm'])[0],())


class RegistryTests(unittest.TestCase):
    def test_rebind_old_scope(self):
        registry=IssueRegistry()
        a={'key':('a',)}; b={'key':('b',)}
        key=lambda row:row['key']
        registry.publish('old',None,[a],key)
        ident=a['issue_id']
        registry.rebind(a['key'],b['key'])
        registry.publish('new',None,[b],key)
        self.assertEqual(b['issue_id'],ident)
        self.assertIs(registry.get('old',ident).row,b)
        registry.publish('new',None,[],key)
        self.assertIsNone(registry.get('old',ident))

    def test_unverified_reused_key_gets_new_id(self):
        registry=IssueRegistry(); key=lambda row:row['key']
        a={'key':('a',)}; b={'key':('a',)}
        registry.publish('old',None,[a],key)
        registry.publish('new',None,[b],key)
        self.assertNotEqual(a['issue_id'],b['issue_id'])
        self.assertIsNone(registry.get('old',a['issue_id']))


class FakeRange:
    def __init__(self,doc,start,end):
        self.doc,self.Start,self.End=doc,start,end
        self.StoryType=1
    @property
    def Text(self):
        offsets=self.doc.offsets
        return utf16_slice(self.doc.raw,offsets[self.Start],offsets[self.End])
    def Select(self):
        self.doc.ActiveWindow.Selection=self
        self.doc.selected=(self.Start,self.End)


class FakeWord:
    """Main story with Word coordinates: one position per UTF-16 unit, except
    that an end-of-cell/row mark is one position although Range.Text spells it
    '\\r\\x07'. Ranges outside the story raise, as Word does."""
    def __init__(self,text,readonly=False):
        self.raw=text
        units=text.encode('utf-16-le')
        count=len(units)//2
        # offsets[p] is the UTF-16 offset in raw where Word position p starts.
        self.offsets=[]
        i=0
        while i<count:
            self.offsets.append(i)
            i+=2 if units[2*i:2*i+4]=='\r\x07'.encode('utf-16-le') else 1
        self.offsets.append(count)
        self.Content=FakeRange(self,0,len(self.offsets)-1)
        self.ReadOnly=readonly
        self.ProtectionType=-1
        self.selected=None
        self.scrolled=False
        self.ActiveWindow=SimpleNamespace(Selection=None,ScrollIntoView=self.scroll,Hwnd=1)
    def Range(self,start,end):
        if not 0<=start<=end<len(self.offsets):
            raise ValueError('Range outside the document')
        return FakeRange(self,start,end)
    def position(self,raw_offset):
        """Word position of a UTF-16 offset in raw (for test assertions)."""
        return self.offsets.index(raw_offset)
    def Activate(self):
        pass
    def scroll(self,target,top):
        self.scrolled=True


class NavigationTests(unittest.TestCase):
    def test_native_selection_no_mutation(self):
        raw='😀 Đơn vị  nhiêm vụ\r'
        doc=FakeWord(raw)
        text=clean(raw)
        result=navigate_word_range(doc,1,text.index('nhiêm'),'nhiêm',text)
        self.assertIn(result,('OK','OK_BACKGROUND'))
        self.assertEqual(doc.raw,raw)
        self.assertEqual(doc.ActiveWindow.Selection.Text,'nhiêm')
        self.assertTrue(doc.scrolled)

    def test_readonly_selection(self):
        doc=FakeWord('nhiêm vụ\r',True)
        self.assertEqual(navigate_word_range(doc,1,0,'nhiêm','nhiêm vụ'),'READ_ONLY')

    def test_wrong_target_no_selection(self):
        doc=FakeWord('nhiệm vụ\r')
        self.assertEqual(navigate_word_range(doc,1,0,'nhiêm','nhiêm vụ'),'INVALID_OFFSET')
        self.assertIsNone(doc.selected)

    def test_changed_snapshot_rejected(self):
        doc=FakeWord('nhiêm vụ\r')
        self.assertEqual(navigate_word_range(doc,1,0,'nhiêm','nhiêm vụ',snapshot='old'),'INVALID_OFFSET')
        self.assertIsNone(doc.selected)

    def test_cancelled_generation(self):
        doc=FakeWord('nhiêm vụ\r')
        self.assertEqual(navigate_word_range(doc,1,0,'nhiêm','nhiêm vụ',valid=lambda:False),'STALE_SNAPSHOT')
        self.assertIsNone(doc.selected)

    def test_file_mode_identity(self):
        s=object.__new__(session.Session)
        s.wake=Condition(); s.word_action=Lock(); s.generation=1; s.snapshot_version=1
        s.mode='file'; s.dismissed={}; s.issue_registry=IssueRegistry()
        path='C:/example.docx'; part=Part('Đoạn 1','nhiêm vụ',paragraph=1,filepath=path)
        s.doc=Document('files','group',(part,),word_sources=((path,'nhiêm vụ\r'),))
        row=make_row(part,engine.Edit('chinh_ta','nhiêm','nhiệm','test',0),{})
        s.context=[row]; scope=s.dismiss_scope()
        s.issue_registry.publish(scope,s.doc,s.context,row_key)
        with patch.object(session,'jump_to_word',return_value='OK') as jump:
            self.assertEqual(s.navigate_issue(scope,row['issue_id']),'OK')
            self.assertEqual(jump.call_args.args[0],path)
            self.assertTrue(jump.call_args.kwargs['open_file'])


if __name__=='__main__':
    unittest.main(verbosity=2)
