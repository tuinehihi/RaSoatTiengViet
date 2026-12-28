"""Đối chiếu văn bản với bộ quy tắc, không sửa gì / Check a document against a rule profile without changing it."""
from collections import Counter
from dataclasses import dataclass, field

from standards.measure import Context, Outcome, allowed, measure_block, measure_typeface, plain
from standards.profile_loader import active_rules
from standards.roles import classify, document_kind, suggest_profile

# Dưới mức này chỉ báo cần xem lại / Below this, a deviation is only a review item.
MIN_CONFIDENCE = 0.8
STATUSES = ("pass", "fail", "review", "not_applicable", "unverified")
UNITS = {"mm": "mm", "pt": "pt"}


@dataclass(frozen=True)
class Issue:
    issue_id: str
    rule_id: str
    property: str
    profile_version: str
    location: dict
    role: str
    observed: object
    expected: dict
    suggested: object
    status: str  # fail | review | unverified
    draft_result: str | None  # kết quả tạm khi quy tắc chưa duyệt / provisional result of an unapproved rule
    severity: str
    confidence: float
    fix_kind: str  # format_only | report_only
    source_ref: str
    message: str = ""
    selected: bool = False


@dataclass(frozen=True)
class Result:
    model: object = field(repr=False)
    matches: tuple = field(repr=False)
    profile: dict = field(repr=False)
    kind: str | None
    suggested_kind: str | None
    suggested_profile: str | None
    can_fix: bool
    issues: tuple
    summary: dict
    notes: tuple


def validate(model, profile, kind=None):
    """kind là loại văn bản người dùng chọn; bỏ trống thì dùng gợi ý / kind is the user's choice, or the suggestion."""
    return _Validator(model, profile, kind).run()


class _Validator:
    def __init__(self, model, profile, kind):
        self.model, self.profile = model, profile
        self.blocks, self.matches = model.blocks, classify(model.blocks)
        self.suggested_kind = document_kind(self.matches)
        self.suggested_profile = suggest_profile(self.blocks, self.matches)
        self.kind = kind if kind is not None else self.suggested_kind
        if self.kind is not None and self.kind not in profile["doc_types"]:
            raise ValueError("Loại văn bản không có trong bộ quy tắc.")
        self.tolerance = profile["tolerance"]
        self.active = {rule["id"] for rule in active_rules(profile)}
        self.notes = list(model.notes)
        # Chọn nhầm chuẩn hoặc loại thì vẫn báo cáo nhưng không cho sửa / A likely wrong choice disables fixing.
        self.can_fix = bool(self.active)
        if self.suggested_profile not in (None, profile["id"]):
            self.can_fix = False
            self.notes.append("Văn bản có vẻ không thuộc bộ quy tắc đã chọn. Hãy kiểm tra lại, tạm khóa tự sửa.")
        if None not in (self.kind, self.suggested_kind) and self.kind != self.suggested_kind:
            self.can_fix = False
            self.notes.append("Loại văn bản đã chọn không khớp với nội dung nhận diện được, tạm khóa tự sửa.")
        if not profile["rules"]:
            self.notes.append(profile["pending_reason"])
        elif not self.active:
            self.notes.append("Bộ quy tắc chưa được duyệt. Kết quả chỉ để tham khảo, không dùng để kết luận hoặc sửa.")
        self.counts, self.issues, self.common = Counter(), [], {}

    def run(self):
        for rule in self.profile["rules"]:
            if rule["status"] == "rejected":
                continue
            if self.kind not in rule.get("applies_to", (self.kind,)):
                self.counts["not_applicable"] += len(rule["checks"])
                continue
            self._rule(rule)
        unknown = sum(match.role == "unknown" for match in self.matches)
        if unknown:
            self.notes.append(f"{unknown} đoạn chưa rõ thành phần nên không được kiểm tra riêng.")
        return Result(self.model, self.matches, self.profile, self.kind, self.suggested_kind, self.suggested_profile,
                      self.can_fix, tuple(self.issues), {name: self.counts[name] for name in STATUSES}, tuple(self.notes))

    def _rule(self, rule):
        role, variant = rule["role"], rule.get("variant")
        if role == "section":
            for section in self.model.sections:
                self._section(rule, section)
        elif role == "page_number":
            self._page_numbers(rule)
        elif (role, variant) == ("document", "header_sizes"):
            self._header_sizes(rule)
        elif (role, variant) == ("appendix", "page_number"):
            self._appendix_numbers(rule)
        elif role == "document":
            for index, block in enumerate(self.blocks):
                if self.matches[index].role != "empty":
                    for name, check in rule["checks"].items():
                        self._add(rule, name, measure_typeface(name, check, block, rule.get("exceptions", ()),
                                                               self.matches[index].role, self.tolerance), index)
        else:
            self._blocks(rule, role, variant)

    # --- Theo đoạn / Per block ---

    def _blocks(self, rule, role, variant):
        found = [index for index, match in enumerate(self.matches) if (match.role, match.variant) == (role, variant)]
        if not found and rule.get("required"):
            self._add(rule, "presence", Outcome("review", message="Chưa tìm thấy thành phần này"))
        for index in found:
            for name, check in rule["checks"].items():
                reference = self._reference(check["same_as"], name) if "same_as" in check else None
                context = Context(self.blocks, self.matches, index, self.tolerance, reference)
                self._add(rule, name, measure_block(name, check, context), index, reference)

    def _reference(self, role, name):
        """Giá trị phổ biến nhất của vai trò kia; nếu chính nó sai thì dùng mặc định / Dominant value, or its default."""
        weights = Counter()
        for block, match in zip(self.blocks, self.matches, strict=True):
            if match.role == role:
                for run in block.runs:
                    if run.text.strip() and run.format[name] is not None:
                        weights[run.format[name]] += len(run.text)
        if not weights:
            return None
        value = weights.most_common(1)[0][0]
        check = next((rule["checks"][name] for rule in self.profile["rules"]
                      if rule["role"] == role and name in rule["checks"] and "same_as" not in rule["checks"][name]), None)
        return value if check is None or allowed(name, check, value, self.tolerance) else _target(check, value)

    def _suggest(self, rule, name, check):
        """Theo giá trị hợp lệ phổ biến nhất trong văn bản, để không trộn cỡ chữ / Prefer the document's own valid value."""
        if name not in ("size_pt", "indent_first_mm", "line_spacing") or "equals" in check:
            return _target(check, None)
        key = rule["id"], name
        if key not in self.common:
            weights = Counter()
            for block, match in zip(self.blocks, self.matches, strict=True):
                if (match.role, match.variant) != (rule["role"], rule.get("variant")):
                    continue
                values = [(run.format[name], len(run.text.strip())) for run in block.runs] if name == "size_pt" else [
                    (block.format[name], len(block.text))]
                for value, weight in values:
                    if weight and value is not None and allowed(name, check, value, self.tolerance):
                        weights[value] += weight
            self.common[key] = weights.most_common(1)[0][0] if weights else _target(check, None)
        return self.common[key]

    def _appendix_numbers(self, rule):
        for index, match in enumerate(self.matches):
            if (match.role, match.variant) != ("appendix", "label"):
                continue
            section = self.blocks[index].section
            first = next(i for i, block in enumerate(self.blocks) if block.section == section)
            alone = all(self.matches[i].role == "empty" for i in range(first, index))
            start = self.model.sections[section].number_start if section < len(self.model.sections) else None
            done = Outcome("pass", 1) if alone and start == 1 else Outcome(
                "review", start, "Phụ lục chưa tách section đánh số trang từ 1; cần xem trong Word")
            self._add(rule, "start", done, index)

    # --- Theo section / Per section ---

    def _section(self, rule, section):
        if rule.get("when", {}).get("orientation", section.orientation) != section.orientation:
            self.counts["not_applicable"] += len(rule["checks"])
            return
        width, height = section.width_mm, section.height_mm
        if section.orientation == "landscape":
            width, height = height, width
        for name, check in rule["checks"].items():
            if name == "orientation":
                done = Outcome("pass" if section.orientation == check["equals"] else "fail", section.orientation)
                tables = any(block.section == section.index and match.role == "table"
                             for block, match in zip(self.blocks, self.matches, strict=True))
                if done.status == "fail" and tables and "landscape_table" in rule.get("exceptions", ()):
                    done = Outcome("pass", section.orientation)
            else:
                side = name.removeprefix("margin_").removesuffix("_mm")
                value = {"width_mm": width, "height_mm": height}.get(name, section.margins.get(side))
                done = Outcome("review", message="Section không khai báo giá trị này") if value is None else Outcome(
                    "pass" if allowed(name, check, value, self.tolerance) else "fail", value)
                if side in ("left", "right") and (section.margins["gutter"] or self.model.mirror_margins):
                    done = Outcome("review", value, "Có lề đóng gáy hoặc lề đối xứng, cần xem trong Word")
            self._add(rule, name, done, section=section.index)

    def _page_numbers(self, rule):
        seen = set()
        checks = rule["checks"]
        for section in self.model.sections:
            used = {"default"}
            if section.first_page_differs:
                used.add("first")
            if self.model.even_pages_differ:
                used.add("even")
            numbers = [number for number in section.page_numbers if number.page in used]
            if section.index == 0:
                self._first_page(rule, section, numbers)
            for number in numbers:
                if number.page == "first" or (number.part, number.page) in seen:
                    continue
                seen.add((number.part, number.page))
                values = {"position": number.position, "align": number.align, "number_format": section.number_format,
                          "size_pt": number.format.get("size_pt"), "italic": number.format.get("italic")}
                for name, value in values.items():
                    if name not in checks:
                        continue
                    done = Outcome("review", message="Không xác định được từ tệp Word") if value is None else Outcome(
                        "pass" if allowed(name, checks[name], value, self.tolerance) else "fail", value)
                    self._add(rule, name, done, section=section.index, part=number.part)

    def _first_page(self, rule, section, numbers):
        checks = rule["checks"]
        if not any(number.page == "default" for number in numbers):
            self._add(rule, "presence", Outcome("review", message="Chưa thấy trường số trang; văn bản một trang thì không cần"),
                      section=section.index)
            return
        if "start" in checks:
            start = 1 if section.number_start is None else section.number_start
            self._add(rule, "start", Outcome("pass" if start == checks["start"]["equals"] else "fail", start), section=section.index)
        if "hide_on_first_page" in checks:
            hidden = section.first_page_differs and not any(number.page == "first" for number in numbers)
            self._add(rule, "hide_on_first_page",
                      Outcome("pass" if hidden == checks["hide_on_first_page"]["equals"] else "fail", hidden), section=section.index)

    def _header_sizes(self, rule):
        sizes = []
        for role in ("national_header", "motto", "issue_place_date"):
            index = next((i for i, match in enumerate(self.matches) if match.role == role), None)
            sizes.append(self.blocks[index].uniform("size_pt") if index is not None else None)
        check = rule["checks"]["header_sizes_pt"]
        done = Outcome("not_applicable") if None in sizes else Outcome(
            "pass" if allowed("header_sizes_pt", check, sizes, self.tolerance) else "fail", sizes)
        self._add(rule, "header_sizes_pt", done)

    # --- Ghi kết quả / Recording ---

    def _add(self, rule, name, outcome, index=None, reference=None, section=None, part=None):
        match = self.matches[index] if index is not None else None
        confidence = match.confidence if match and rule["role"] != "document" else 1.0
        status, message = outcome.status, outcome.message
        if status == "fail" and confidence < MIN_CONFIDENCE:
            status, message = "review", "Chưa chắc đây là thành phần này"
        if status == "fail" and index is not None and self.blocks[index].uncertain:
            status, message = "review", "Style bảng định dạng riêng theo hàng hoặc cột"
        verified = rule["id"] in self.active
        shown = status if verified or status == "not_applicable" else "unverified"
        self.counts[shown] += 1
        if status in ("pass", "not_applicable"):
            return
        check = rule["checks"].get(name, {})
        fixable = shown == "fail" and self.can_fix and name in rule["fix"]
        expected = {"same_as": check["same_as"], "equals": reference} if "same_as" in check else {
            key: value for key, value in check.items() if key != "default"} or {"required": True}
        if (unit := UNITS.get(name.rsplit("_", 1)[-1])) is not None:
            expected["unit"] = unit
        if index is not None:
            block = self.blocks[index]
            place, where = block.id, {"block_id": block.id, "section": block.section, "excerpt": plain(block.text)[:80]}
        elif section is not None:
            place, where = f"section-{section}", {"section": section}
        else:
            place, where = "document", {}
        if part:
            place += f":{part}"
        self.issues.append(Issue(
            f"{rule['id']}.{name}@{place}", rule["id"], name, self.profile["version"],
            {"part": part or self.model.package.main, **where}, rule["role"], outcome.observed, expected,
            (reference if "same_as" in check else self._suggest(rule, name, check)) if fixable else None,
            shown, None if verified else status, rule["severity"], confidence,
            "format_only" if fixable else "report_only",
            f"{self.profile['reference']}, {rule['citation']['clause']}, trang {rule['citation']['page']}", message))


def _target(check, fallback):
    """Giá trị dùng khi sửa / The value a fix would write."""
    return check.get("default", check.get("equals", fallback))
