"""Chuyển kết quả duyệt trong bảng đối chiếu vào rules/nd30.json / Turn the reviewed table into an approved profile.

Người có thẩm quyền tự chạy sau khi điền bảng / Run by the approver after filling in the table:
    python tools/duyet_quy_tac.py --nguoi-duyet "Họ tên"            chỉ xem trước / preview only
    python tools/duyet_quy_tac.py --nguoi-duyet "Họ tên" --ghi      ghi và bật quy tắc / write and enable
"""
import argparse
from datetime import date
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from standards.profile_loader import check_profile, rules_hash  # noqa: E402

DECISIONS = {"đạt": "approved", "bỏ": "rejected", "sửa": "draft", "": "draft"}


def read_table(text):
    """{tên quy tắc: quyết định} từ cột cuối của bảng / Decisions from the last column."""
    found = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else []
        name = re.fullmatch(r"`([a-z_.]+)`", cells[0]) if len(cells) == 7 else None
        if name:
            decision = cells[-1].casefold()
            if decision not in DECISIONS:
                raise ValueError(f"{name[1]}: cột Duyệt chỉ nhận Đạt, Sửa hoặc Bỏ, đang ghi “{cells[-1]}”.")
            found[name[1]] = decision
    return found


def approve(profile, decisions, by, day):
    """Chỉ quy tắc ghi Đạt được dùng; còn lại vẫn là chưa xác minh / Only rules marked Đạt become usable."""
    names = {rule["id"].split(".", 1)[1] for rule in profile["rules"]}
    if names != decisions.keys():
        raise ValueError("Bảng và bộ quy tắc không khớp: " + ", ".join(sorted(names ^ decisions.keys())))
    if not by.strip():
        raise ValueError("Cần ghi họ tên người duyệt.")
    for rule in profile["rules"]:
        rule["status"] = DECISIONS[decisions[rule["id"].split(".", 1)[1]]]
    if not any(rule["status"] == "approved" for rule in profile["rules"]):
        raise ValueError("Chưa có quy tắc nào được ghi Đạt.")
    profile.update(status="approved", enabled=True)
    profile["approval"] = {"by": by.strip(), "date": day, "sha256": rules_hash(profile)}
    if errors := check_profile(profile):
        raise ValueError("; ".join(errors))
    return profile


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--nguoi-duyet", required=True)
    parser.add_argument("--ghi", action="store_true")
    args = parser.parse_args()
    path = ROOT / "rules" / "nd30.json"
    try:
        decisions = read_table((ROOT / "docs" / "DoiChieu_ND30.md").read_text(encoding="utf-8"))
        for label, values in (("Đạt", ("đạt",)), ("Sửa", ("sửa",)), ("Bỏ", ("bỏ",)), ("Chưa điền", ("",))):
            names = [name for name, value in decisions.items() if value in values]
            print(f"{label}: {len(names)}", *([", ".join(names)] if names and label != "Đạt" else []), sep="  ")
        profile = approve(json.loads(path.read_text(encoding="utf-8")), decisions, args.nguoi_duyet, date.today().isoformat())
    except ValueError as exc:
        sys.exit(f"Chưa duyệt được: {exc}")
    if args.ghi:
        path.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print("Đã ghi và bật các quy tắc Đạt trong", path)
    else:
        print("Mới xem trước, chưa ghi. Thêm --ghi để bật.")


if __name__ == "__main__":
    main()
