"""Bộ quy tắc thể thức: schema, căn cứ và khóa duyệt / Rule profiles: schema, citations and approval gate."""
from copy import deepcopy
import re
from unittest import TestCase, main

from standards.profile_loader import PROFILE_IDS, active_rules, check_profile, load_profile, rules_hash


def approved(profile):
    """Bản đã duyệt giả lập / A simulated approved copy."""
    profile = deepcopy(profile)
    for rule in profile["rules"]:
        rule["status"] = "approved"
    profile.update(status="approved", enabled=True)
    profile["approval"] = {"by": "Người duyệt", "date": "2026-12-28", "sha256": rules_hash(profile)}
    return profile


def draft(profile):
    """Bản nháp, để test không phụ thuộc việc rules/ thật đã được duyệt / A draft, whatever the real file's state."""
    profile = deepcopy(profile)
    for rule in profile["rules"]:
        rule["status"] = "draft"
    profile.update(status="draft", enabled=False, approval={"by": None, "date": None, "sha256": None})
    return profile


class ProfileTests(TestCase):
    def setUp(self):
        self.nd30 = load_profile("nd30")

    def rule(self, profile, rule_id):
        return next(rule for rule in profile["rules"] if rule["id"] == rule_id)

    def test_profiles_are_active_only_when_approved(self):
        for profile_id in PROFILE_IDS:
            with self.subTest(profile_id):
                profile = load_profile(profile_id)
                # Sửa quy tắc đã duyệt mà chưa duyệt lại sẽ làm hash lệch / Editing approved rules breaks the hash.
                self.assertEqual(bool(active_rules(profile)), profile["enabled"])
                self.assertEqual(active_rules(draft(profile)), [])

    def test_tt68_is_locked_without_rules(self):
        profile = load_profile("tt68")
        self.assertEqual((profile["status"], profile["rules"]), ("locked", []))

    def test_unknown_profile_is_rejected(self):
        with self.assertRaises(ValueError):
            load_profile("../nd30")

    def test_approval_requires_matching_hash(self):
        profile = approved(self.nd30)
        self.assertEqual(check_profile(profile), [])
        self.assertEqual(len(active_rules(profile)), len(profile["rules"]))
        self.rule(profile, "nd30.motto")["checks"]["size_pt"]["max"] = 15
        self.assertEqual(active_rules(profile), [])

    def test_unapproved_rule_stays_inactive(self):
        profile = approved(self.nd30)
        self.rule(profile, "nd30.motto")["status"] = "rejected"
        profile["approval"]["sha256"] = rules_hash(profile)
        self.assertNotIn("nd30.motto", [rule["id"] for rule in active_rules(profile)])

    def test_schema_errors_are_reported(self):
        changes = {
            "default": lambda r: r["checks"]["size_pt"].update(default=20),
            "min": lambda r: r["checks"]["size_pt"].update(min=14, max=13),
            "điều khoản": lambda r: r["citation"].update(clause=""),
            "không được phép tự sửa": lambda r: r["fix"].append("text"),
            "thuộc tính": lambda r: r["checks"].update(blink={"equals": True}),
            "sai kiểu": lambda r: r["checks"].update(bold={"equals": "có"}),
        }
        for message, change in changes.items():
            with self.subTest(message):
                profile = deepcopy(self.nd30)
                change(self.rule(profile, "nd30.motto"))
                self.assertIn(message, " ".join(check_profile(profile)))

    def test_nd30_text_patterns(self):
        cases = {
            "nd30.document_number": (("Số: 05/BNV-VP", "Số: 15/QĐ-TTg"), ("Số: 5/BNV-VP", "Số:   /BNV-VP")),
            "nd30.issue_place_date": (("Hà Nội, ngày 05 tháng 01 năm 2020", "Huế, ngày 29 tháng 6 năm 2019"),
                                      ("Hà Nội, ngày 5 tháng 01 năm 2020", "Hà Nội, ngày 05 tháng 1 năm 2020",
                                       "Hà Nội ngày 05 tháng 01 năm 2020")),
        }
        for rule_id, (good, bad) in cases.items():
            pattern = self.rule(self.nd30, rule_id)["checks"]["pattern"]["equals"]
            for text in good:
                self.assertRegex(text, pattern)
            for text in bad:
                self.assertIsNone(re.search(pattern, text), text)


if __name__ == "__main__":
    main()
