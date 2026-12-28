"""Đọc, kiểm tra và khóa các bộ quy tắc thể thức / Load, validate and gate formatting rule profiles."""
import hashlib
import json
import re

from common.paths import RESOURCE_DIR

RULES_DIR = RESOURCE_DIR / "rules"
PROFILE_IDS = ("nd30", "tt68", "hd05", "qd207")
SCHEMA = 1

# Thuộc tính theo kiểu giá trị / Properties by value type.
NUMBERS = {"width_mm", "height_mm", "margin_top_mm", "margin_bottom_mm", "margin_left_mm", "margin_right_mm",
           "size_pt", "indent_first_mm", "line_spacing", "paragraph_gap_pt", "gap_before_pt", "line_ratio", "start"}
FLAGS = {"bold", "italic", "line_below", "hide_on_first_page"}
CHOICES = {"orientation": {"portrait", "landscape"}, "case": {"upper", "lower"},
           "align": {"left", "center", "right", "justify"}, "position": {"header", "footer", "top_right"},
           "number_format": {"decimal", "upperRoman"}}
TEXTS = {"font", "color", "text", "pattern"}
LISTS = {"header_sizes_pt"}
PROPERTIES = NUMBERS | FLAGS | CHOICES.keys() | TEXTS | LISTS
# Chỉ định dạng mới được sửa, không gồm nội dung hay cấu trúc / Formatting only, never content or structure.
FIXABLE = {"margin_top_mm", "margin_bottom_mm", "margin_left_mm", "margin_right_mm", "size_pt", "indent_first_mm",
           "line_spacing", "paragraph_gap_pt", "bold", "italic", "font", "color", "align"}
EXCEPTIONS = {"landscape_table", "urgency_mark", "hyperlink", "symbol_font"}


def load_profile(profile_id):
    """Đọc một profile, từ chối profile sai schema / Load one profile and reject schema errors."""
    if profile_id not in PROFILE_IDS:
        raise ValueError(f"Không có bộ quy tắc {profile_id}.")
    profile = json.loads((RULES_DIR / f"{profile_id}.json").read_text(encoding="utf-8"))
    errors = check_profile(profile)
    if profile.get("id") != profile_id:
        errors.append("id không khớp tên tệp")
    if errors:
        raise ValueError(f"Bộ quy tắc {profile_id} không hợp lệ: " + "; ".join(errors))
    return profile


def rules_hash(profile):
    """Hash phần được duyệt, bỏ qua trạng thái bật và chữ ký duyệt / Hash everything an approver signs off."""
    signed = {key: value for key, value in profile.items() if key not in ("approval", "enabled", "status")}
    text = json.dumps(signed, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def active_rules(profile):
    """Quy tắc được phép kết luận và sửa; rỗng nếu chưa duyệt / Rules allowed to judge and fix; empty until approved."""
    approval = profile["approval"]
    if (profile["enabled"] is not True or profile["status"] != "approved" or not approval["by"]
            or not approval["date"] or approval["sha256"] != rules_hash(profile)):
        return []
    return [rule for rule in profile["rules"] if rule["status"] == "approved"]


def check_profile(profile):
    """Trả về danh sách lỗi schema / Return every schema error."""
    missing = [key for key in ("id", "name", "reference", "version", "status", "enabled", "approval", "scope",
                               "doc_types", "tolerance", "rules") if key not in profile]
    if missing:
        return ["thiếu " + ", ".join(missing)]
    errors = []
    if profile.get("schema") != SCHEMA:
        errors.append("sai phiên bản schema")
    if profile["status"] not in ("draft", "approved", "locked"):
        errors.append("status không hợp lệ")
    if not {"by", "date", "sha256"} <= profile["approval"].keys():
        errors.append("approval thiếu by, date hoặc sha256")
    if profile["enabled"] and profile["status"] != "approved":
        errors.append("không được bật khi chưa duyệt")
    if not profile["rules"] and not profile.get("pending_reason"):
        errors.append("chưa có quy tắc nhưng thiếu pending_reason")
    ids = [rule.get("id") for rule in profile["rules"]]
    errors += [f"trùng id {rule_id}" for rule_id in sorted({str(i) for i in ids if ids.count(i) > 1})]
    roles = {rule.get("role") for rule in profile["rules"]}
    for rule in profile["rules"]:
        errors += [f"{rule.get('id')}: {error}" for error in _rule_errors(rule, profile, roles)]
    return errors


def _rule_errors(rule, profile, roles):
    missing = [key for key in ("id", "role", "status", "severity", "checks", "fix", "citation") if key not in rule]
    if missing:
        return ["thiếu " + ", ".join(missing)]
    errors = []
    if not rule["id"].startswith(profile["id"] + "."):
        errors.append("id phải bắt đầu bằng mã profile")
    if rule["status"] not in ("draft", "approved", "rejected"):
        errors.append("status không hợp lệ")
    if rule["severity"] not in ("error", "warning"):
        errors.append("severity không hợp lệ")
    # Thiếu căn cứ thì không được dùng / A rule without a citation is unusable.
    if not rule["citation"].get("clause") or not isinstance(rule["citation"].get("page"), int):
        errors.append("thiếu điều khoản hoặc số trang")
    if set(rule.get("applies_to", ())) - profile["doc_types"].keys():
        errors.append("loại văn bản không có trong doc_types")
    if set(rule.get("exceptions", ())) - EXCEPTIONS:
        errors.append("ngoại lệ không được hỗ trợ")
    if set(rule.get("when", {})) - {"orientation"}:
        errors.append("điều kiện không được hỗ trợ")
    if not rule["checks"]:
        errors.append("không có phép kiểm")
    for name, check in rule["checks"].items():
        error = _check_error(name, check, roles)
        if error:
            errors.append(f"{name}: {error}")
    for name in rule["fix"]:
        check = rule["checks"].get(name)
        if name not in FIXABLE or check is None:
            errors.append(f"{name}: không được phép tự sửa")
        elif not {"equals", "same_as", "default"} & check.keys():
            errors.append(f"{name}: thiếu giá trị để sửa")
    return errors


def _check_error(name, check, roles):
    if name not in PROPERTIES:
        return "thuộc tính không được hỗ trợ"
    kinds = [kind for kind in ("equals", "values", "same_as") if kind in check]
    if "min" in check or "max" in check:
        kinds.append("range")
    if len(kinds) != 1 or check.keys() - {"equals", "values", "same_as", "min", "max", "default"}:
        return "phải có đúng một kiểu giá trị"
    if kinds == ["same_as"]:
        return None if check["same_as"] in roles else "same_as trỏ tới vai trò không có quy tắc"
    if kinds == ["values"] and (not isinstance(check["values"], list) or not check["values"]):
        return "values phải là danh sách không rỗng"
    values = [check["equals"]] if kinds == ["equals"] else check["values"] if kinds == ["values"] else [
        check[key] for key in ("min", "max") if key in check]
    if kinds == ["range"] and name not in NUMBERS:
        return "chỉ thuộc tính số mới có khoảng"
    if not all(_valid_value(name, value) for value in values):
        return "sai kiểu giá trị"
    if "min" in check and "max" in check and check["min"] >= check["max"]:
        return "min phải nhỏ hơn max"
    if "default" in check:
        default = check["default"]
        inside = _valid_value(name, default) and (
            check.get("min", default) <= default <= check.get("max", default) if kinds == ["range"] else default in values)
        if not inside:
            return "default nằm ngoài giá trị hợp lệ"
    return None


def _valid_value(name, value):
    if name in NUMBERS:
        return type(value) in (int, float) and value >= 0
    if name in FLAGS:
        return isinstance(value, bool)
    if name in CHOICES:
        return value in CHOICES[name]
    if name in LISTS:
        return isinstance(value, list) and all(type(item) in (int, float) for item in value)
    if not isinstance(value, str) or not value:
        return False
    if name == "pattern":
        try:
            re.compile(value)
        except re.error:
            return False
    return True
