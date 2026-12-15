"""Inspect Word ranges and layout on Windows without loading any AI models."""
import argparse
import re
import sys
from pathlib import Path
# Cho phép chạy trực tiếp từ thư mục tools / Allow running this script directly from tools/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from word_com.word_access import read_only_word, verified_com_range, word_range_information
from word_com.word_com_ranges import content_text
from word_com.word_mapping import WordTextIndex, normalize_with_map
from word_com.word_runtime import serialized_word


@serialized_word
def diagnose(path):
    """Check first and last words of every nonempty main-story paragraph."""
    with read_only_word(path) as doc:
        try:
            doc.ActiveWindow.View.Type = 3
        except Exception:
            print('Print Layout unavailable in private window.')
        doc.Repaginate()
        text = content_text(doc)
        index = WordTextIndex(text, int(doc.Content.Start))
        anchors = {}
        failed = 0
        total = 0
        for paragraph, raw in enumerate(index.parts, 1):
            expected, _ = normalize_with_map(raw)
            words = list(re.finditer(r'\w+', expected))
            if not words:
                continue
            for match in {words[0].span(): words[0], words[-1].span(): words[-1]}.values():
                total += 1
                offset, original = match.start(), match.group()
                target = verified_com_range(doc, index, (paragraph, offset, original, expected))
                if target is None:
                    failed += 1
                    print(f'RANGE_MISMATCH paragraph={paragraph} offset={offset}')
                else:
                    anchors[(paragraph, offset)] = int(target.Start)
        positions = word_range_information(doc, anchors)
        pages = sum(bool(page) for page, line in positions.values())
        lines = sum(bool(line) for page, line in positions.values())
        print(f'Checked={total} Resolved={len(anchors)} Failed={failed}')
        print(f'Page_available={pages}/{total} Line_available={lines}/{total}')
        print('Detailed log: logs/word_navigation.log')
        return int(failed != 0 or pages != total or lines != total)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path)
    args = parser.parse_args()
    raise SystemExit(diagnose(args.file.resolve()))
