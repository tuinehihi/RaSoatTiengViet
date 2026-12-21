"""Regression tests for empty COM ranges and hidden internal positions."""
import unittest
from unittest.mock import patch
from test_word_navigation import FakeWord, FakeRange
from word_com.word_access import navigate_word_range, word_range_information
from word_com.word_com_ranges import range_text
from word_com.word_mapping import clean


class LegacyRange(FakeRange):
    @property
    def Text(self):
        text = super().Text.replace('\x01', '')
        return text or None  # COM may return a null BSTR for an empty range.

    def Information(self, code):
        return {3: 2, 10: 7}[code]


class LegacyWord(FakeWord):
    def Range(self, start, end):
        return LegacyRange(self, start, end)

    def __init__(self, raw):
        super().__init__(raw)
        self.Content = self.Range(0, self.Content.End)


class LegacyTests(unittest.TestCase):
    def test_empty_range(self):
        doc = LegacyWord('chinh\r')
        self.assertEqual(range_text(doc.Range(0, 0)), '')
        self.assertIn(navigate_word_range(doc, 1, 0, 'chinh', 'chinh'), ('OK', 'OK_BACKGROUND'))
        self.assertEqual(doc.selected, (0, 5))

    def test_hidden_coordinate_before_target(self):
        doc = LegacyWord('Đầu\x01 trang.\rCuối chinh.\r')
        expected = 'Cuối chinh.'
        self.assertIn(navigate_word_range(doc, 2, 5, 'chinh', expected), ('OK', 'OK_BACKGROUND'))
        self.assertEqual(doc.selected, (doc.raw.index('chinh'), doc.raw.index('chinh')+5))

    def test_duplicate_after_hidden_coordinate(self):
        doc = LegacyWord('A\x01\rchinh\rchinh\r')
        self.assertIn(navigate_word_range(doc, 3, 0, 'chinh', 'chinh'), ('OK', 'OK_BACKGROUND'))
        self.assertEqual(doc.selected[0], doc.raw.rindex('chinh'))

    def test_table_marker_and_blank(self):
        doc = LegacyWord('A\r\x07\r\tchinh\r\x07\r')
        self.assertIn(navigate_word_range(doc, 3, 0, 'chinh', 'chinh'), ('OK', 'OK_BACKGROUND'))
        # The cell mark '\r\x07' is one Word position, so raw and Word offsets differ.
        self.assertEqual(doc.selected[0], doc.position(doc.raw.index('chinh')))

    @patch('word_com.word_com_ranges.prefix_boundary', side_effect=AssertionError('slow search'))
    def test_hidden_text_before_repeated_table_cells(self, slow):
        doc = LegacyWord('\x01\x01\x01ro\rsai\r\x07sai\r\x07\r\x07'
                         '\r\x07sai sai\r\x07\r\x07abc\rsai\r\x07sai\r\x07\r\x07After sai\r')
        for paragraph, offset, expected, start in (
            (2, 0, 'sai', 6), (3, 0, 'sai', 10),
            (6, 0, 'sai sai', 16), (6, 4, 'sai sai', 20),
            (9, 0, 'sai', 29), (10, 0, 'sai', 33),
            (12, 6, 'After sai', 44),
        ):
            with self.subTest(paragraph=paragraph, offset=offset):
                result = navigate_word_range(doc, paragraph, offset, 'sai', expected)
                self.assertIn(result, ('OK', 'OK_BACKGROUND'))
                self.assertEqual(doc.selected, (start, start + 3))
        slow.assert_not_called()

    def test_layout(self):
        self.assertEqual(word_range_information(LegacyWord('chinh\r'), {'a': 0}), {'a': (2, 7)})

    def test_layout_partial(self):
        def info(self, code):
            if code == 10:
                raise RuntimeError('line unavailable')
            return 2
        with patch.object(LegacyRange, 'Information', info):
            self.assertEqual(word_range_information(LegacyWord('chinh\r'), {'a': 0}), {'a': (2, None)})

    def test_private_layout_fallback_only(self):
        doc = LegacyWord('chinh\r')
        def info(self, code):
            return 2 if code == 3 else (7 if self.doc.ActiveWindow.Selection is self else -1)
        with patch.object(LegacyRange, 'Information', info):
            self.assertEqual(word_range_information(doc, {'a': 0}), {'a': (2, None)})
            self.assertIsNone(doc.selected)
            self.assertEqual(word_range_information(doc, {'a': 0}, private_window=True), {'a': (2, 7)})


if __name__ == '__main__':
    unittest.main()
