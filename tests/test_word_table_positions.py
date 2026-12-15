"""Word positions in documents with tables: the '\\r\\x07' cell mark is one Word position."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_word_navigation import FakeWord
from word_com.word_access import caret_token
from word_com.word_com_ranges import resolve_com_range
from word_com.word_mapping import WordTextIndex, normalize_with_map, word_bounds

# Real doc.Content.Text from Word: a paragraph, a 3x2 table, a paragraph after it.
TEXT = ('Báo giá chi tiết sản phẩm như sau:\rHạng mục\r\x07Thành tiền (VNĐ)\r\x07\r\x07'
        'Tổng Số lượng sinh viên\r\x0710\r\x07\r\x07Tổng Số lượng sinh viên* 160.000 VNĐ\r\x07'
        '20\r\x07\r\x07\rĐoạn cuối có lỗi chính tả tiền.\r')
# Real Range.Start of each doc.Paragraphs item in the same document.
WORD_STARTS = (0, 35, 44, 61, 62, 86, 89, 90, 127, 130, 131, 132)


def target(paragraph, word):
    expected = normalize_with_map(TEXT.split('\r')[paragraph-1])[0]
    return paragraph, expected.index(word), word, expected


class WordTablePositionTests(unittest.TestCase):
    def test_index_matches_word_paragraph_starts(self):
        index = WordTextIndex(TEXT)
        for paragraph, start in enumerate(WORD_STARTS, 1):
            leading = 1 if index.parts[paragraph-1].startswith('\x07') else 0
            self.assertEqual(index.starts[paragraph-1] + leading, start, paragraph)

    def test_bounds_inside_and_after_table(self):
        index = WordTextIndex(TEXT)
        self.assertEqual(index.bounds(*target(3, 'tiền')), (50, 54))
        self.assertEqual(index.bounds(*target(8, 'Số')), (95, 97))
        self.assertEqual(index.bounds(*target(12, 'tiền')), (158, 162))
        self.assertEqual(word_bounds(0, TEXT, *target(12, 'tiền')), (158, 162))

    def test_caret_after_table(self):
        self.assertEqual(caret_token(TEXT, 162), ('Đoạn 12', 26))

    def test_fake_word_matches_real_word(self):
        doc = FakeWord(TEXT)
        self.assertEqual(doc.Content.End, 164)  # Real Content.End of the same document.
        self.assertEqual(doc.Range(44, 61).Text, 'Thành tiền (VNĐ)\r\x07')
        with self.assertRaises(ValueError):
            doc.Range(0, 165)

    def test_fast_path_resolves_table_cells_and_after_table(self):
        doc = FakeWord(TEXT)
        index = WordTextIndex(TEXT)
        with patch('word_com.word_com_ranges.prefix_boundary', side_effect=AssertionError('slow path')):
            for paragraph, word in ((1, 'sản'), (3, 'tiền'), (5, 'Số'), (8, 'Số'), (12, 'tiền')):
                found = resolve_com_range(doc, index, target(paragraph, word))
                self.assertIsNotNone(found, paragraph)
                self.assertEqual(found.Text, word, paragraph)

    def test_slow_path_uses_text_offsets(self):
        # Force the fast path to fail; the story-prefix search must still find it.
        doc = FakeWord(TEXT)
        index = WordTextIndex(TEXT)
        with patch('word_com.word_com_ranges.verify_candidate', side_effect=[False, True]):
            found = resolve_com_range(doc, index, target(12, 'tiền'))
        self.assertEqual((found.Start, found.End), (158, 162))


if __name__ == '__main__':
    unittest.main()
