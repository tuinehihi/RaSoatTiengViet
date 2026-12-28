"""Rà soát thể thức chạy nền, tách khỏi luồng chính tả / Background formatting review, apart from the spelling flow."""
from datetime import datetime
from pathlib import Path
from threading import Lock, Thread
from time import sleep

from app_session.issue_registry import navigation_result
from documents.library import stamp_of
from documents.sources import jump_to_word
from standards.fix_session import FixError, FixSession
from standards.measure import plain
from standards.ooxml_package import PackageError
from standards.profile_loader import load_profile
from word_com.word_runtime import log_error

POLL = 0.7
# Số vị trí gửi sang giao diện cho mỗi nhóm / Places sent to the UI for each group.
MAX_PLACES = 30
ORDER = {"fail": 0, "review": 1}

ROLES = {
    "page.paper": "Khổ giấy", "page.margins": "Lề trang", "text.font": "Phông chữ", "page_number": "Số trang",
    "national_header": "Quốc hiệu", "motto": "Tiêu ngữ", "agency_parent": "Cơ quan chủ quản",
    "agency_issuer": "Cơ quan ban hành", "document_number": "Số, ký hiệu", "issue_place_date": "Địa danh, ngày tháng",
    "document_type": "Tên loại", "subject": "Trích yếu", "letter_subject": "Trích yếu công văn",
    "legal_basis": "Căn cứ ban hành", "heading.part_label": "Phần, Chương", "heading.part_title": "Tiêu đề Phần, Chương",
    "heading.section_label": "Mục, Tiểu mục", "heading.section_title": "Tiêu đề Mục", "heading.roman_section": "Đề mục I, II, III",
    "heading.article": "Điều", "heading.clause_title": "Tiêu đề khoản", "paragraph": "Lời văn",
    "signer_authority": "Quyền hạn ký", "signer_role": "Chức vụ người ký", "signer_name": "Họ tên người ký",
    "addressee": "Kính gửi", "recipient.label": "Nơi nhận", "recipient.list": "Danh sách nơi nhận",
    "appendix.label": "Phụ lục", "appendix.title": "Tiêu đề phụ lục", "appendix.reference": "Chỉ dẫn kèm theo",
    "appendix.page_number": "Số trang phụ lục", "urgency_mark": "Dấu khẩn", "circulation_mark": "Phạm vi lưu hành",
    "drafter_code": "Ký hiệu người soạn", "contact_details": "Thông tin liên hệ", "consistency.header_sizes": "Phần đầu văn bản",
}
PROPERTIES = {
    "width_mm": "chiều rộng", "height_mm": "chiều cao", "margin_top_mm": "lề trên", "margin_bottom_mm": "lề dưới",
    "margin_left_mm": "lề trái", "margin_right_mm": "lề phải", "size_pt": "cỡ chữ", "indent_first_mm": "thụt đầu dòng",
    "line_spacing": "giãn dòng", "paragraph_gap_pt": "giãn đoạn", "gap_before_pt": "khoảng cách phía trên",
    "line_ratio": "độ dài đường kẻ", "start": "số bắt đầu", "bold": "chữ đậm", "italic": "chữ nghiêng",
    "line_below": "đường kẻ dưới", "hide_on_first_page": "ẩn số ở trang đầu", "orientation": "hướng giấy",
    "case": "chữ hoa, thường", "align": "căn chỉnh", "position": "vị trí", "number_format": "kiểu số", "font": "phông",
    "color": "màu chữ", "text": "nội dung", "pattern": "cách ghi", "header_sizes_pt": "cỡ chữ đồng bộ", "presence": "thành phần",
}
WORDS = {True: "có", False: "không", None: "không rõ", "left": "trái", "center": "giữa", "right": "phải", "justify": "đều hai bên",
         "portrait": "dọc", "landscape": "ngang", "upper": "in hoa", "lower": "in thường", "header": "đầu trang",
         "footer": "chân trang", "top_right": "trên bên phải", "decimal": "số Ả Rập", "upperRoman": "số La Mã", "000000": "đen"}


def shown(value, unit=""):
    """Giá trị dễ đọc cho người dùng / A value in plain words."""
    if isinstance(value, (list, tuple)):
        return ", ".join(shown(item, unit) for item in value)
    if type(value) in (int, float):
        return f"{value:g}{unit}".replace(".", ",")
    return WORDS.get(value, str(value))


def requirement(expected, name):
    unit = f" {expected['unit']}" if "unit" in expected else ""
    if name == "pattern":
        return "đúng mẫu quy định"
    if "values" in expected:
        return " hoặc ".join(shown(value, unit) for value in expected["values"])
    if "min" in expected and "max" in expected:
        return f"{shown(expected['min'])}–{shown(expected['max'], unit)}"
    if "min" in expected:
        return f"từ {shown(expected['min'], unit)}"
    if "max" in expected:
        return f"tối đa {shown(expected['max'], unit)}"
    if "equals" in expected:
        return shown(expected["equals"], unit)
    return "phải có" if "required" in expected else ""


def grouped(files, dismissed=frozenset()):
    """Gộp các lỗi giống nhau thành một thẻ / Merge identical issues into one card."""
    groups = {}
    for path, (fix, result) in files.items():
        for issue in result.issues:
            if (path, issue.issue_id) in dismissed:
                continue
            status = issue.draft_result or issue.status
            # Độ dài đường kẻ không đo được nên chỉ nhắc một lần / Rule length is unmeasurable: one reminder is enough.
            key = (path, "line_ratio") if issue.property == "line_ratio" else (
                path, issue.rule_id, issue.property, status, repr(issue.observed), repr(issue.suggested), issue.message)
            unit = f" {issue.expected['unit']}" if "unit" in issue.expected else ""
            fixable = issue.issue_id in fix.fixable and issue.issue_id not in fix.selected
            group = groups.setdefault(key, {
                "file": Path(path).name, "path": path, "status": status, "verified": issue.status != "unverified",
                "title": "Đường kẻ ngang" if issue.property == "line_ratio" else ROLES.get(
                    issue.rule_id.split(".", 1)[1], issue.role),
                "property": PROPERTIES.get(issue.property, issue.property), "observed": shown(issue.observed, unit),
                "required": requirement(issue.expected, issue.property),
                "suggested": shown(fix.fixable[issue.issue_id].suggested, unit) if fixable else "",
                "fixable": fixable, "message": issue.message, "source": issue.source_ref, "ids": [], "places": []})
            group["ids"].append(issue.issue_id)
            if len(group["places"]) < MAX_PLACES:
                group["places"].append({"id": issue.issue_id, "block": bool(issue.location.get("excerpt")), "text": issue.location.get("excerpt")
                                        or ("Toàn văn bản" if "section" not in issue.location
                                            else f"Nhóm trang {issue.location['section'] + 1}")})
    return sorted(groups.values(), key=lambda group: (group["file"], ORDER[group["status"]], not group["fixable"]))


class FormatReview:
    """Theo dõi nguồn đang mở, rà lại khi tệp lưu hoặc loại văn bản đổi / Re-check when the saved file or standard changes."""

    def __init__(self, session):
        self.session = session
        self.lock = Lock()  # một lượt rà hoặc sửa tại một thời điểm / one check or fix at a time
        self.version, self.generation = 0, None
        self.message, self.busy, self.notes, self.groups = "", False, [], []
        self.files, self.history, self.dismissed = {}, [], set()
        Thread(target=self._loop, name="FormatWorker", daemon=True).start()

    # --- Theo dõi / Watching ---

    def _target(self):
        """(lượt, chuẩn, chế độ, các tệp kèm dấu thời gian) hoặc None / What should be checked now."""
        with self.session.wake:
            mode, doc, generation = self.session.mode, self.session.doc, self.session.generation
            standard = self.session.standard
        if mode and generation != self.generation:
            with self.lock:
                self.generation, self.history, self.dismissed = generation, [], set()
                self._publish(message="Đang chờ văn bản để rà thể thức…", files={}, notes=[])
        if not mode or doc is None:
            return None
        paths = [doc.identity] if mode == "word" else sorted({part.filepath for part in doc.parts if part.filepath})
        stamps = []
        for path in paths:
            try:
                stamps.append((path, stamp_of(Path(path))))
            except OSError:
                stamps.append((path, None))
        return generation, standard, mode, tuple(stamps)

    def _loop(self):
        checked = None
        while True:
            try:
                target = self._target()
                if target is not None and target != checked:
                    checked = target
                    with self.lock:
                        self.check(*target[1:])
            except Exception as exc:
                log_error("FORMAT_REVIEW_FAILED", exc)
                self._publish(message="Chưa rà được thể thức. Rà chính tả vẫn hoạt động bình thường.", files={}, notes=[])
            sleep(POLL)

    def check(self, standard, mode, stamps):
        self.history = []
        profile = load_profile(standard)
        if not profile["rules"]:
            # Chưa có quy tắc thì nói rõ, không mượn quy tắc khác / Say so; never borrow another standard's rules.
            self._publish(message=f"Chưa rà được thể thức theo chuẩn này. {profile['pending_reason']}", files={}, notes=[])
            return
        self._publish(message="Đang rà thể thức…", files={}, notes=[], busy=True)
        files, notes = {}, []
        for path, stamp in stamps:
            name = Path(path).name
            if stamp is None:
                notes.append(f"{name}: hãy lưu tệp vào máy để rà thể thức.")
            elif Path(path).suffix.lower() not in (".docx", ".docm"):
                notes.append(f"{name}: hãy lưu thành DOCX để rà thể thức.")
            else:
                try:
                    fix = FixSession(path, profile)
                    files[path] = fix, fix.result
                    notes += [f"{name}: {note}" if len(stamps) > 1 else note for note in fix.result.notes]
                except (PackageError, OSError) as exc:
                    notes.append(f"{name}: {exc}")
        message = "Không có tệp DOCX nào để rà thể thức." if not files else (
            f"Theo bản đã lưu, rà lúc {datetime.now():%H:%M}." if mode == "word" else "")
        self._publish(message=message, files=files, notes=list(dict.fromkeys(notes)))

    def _publish(self, message, files=None, notes=None, busy=False):
        if files is not None:
            self.files, self.groups = files, grouped(files, self.dismissed)
        if notes is not None:
            self.notes = notes
        self.message, self.busy = message, busy
        self.version += 1
        with self.session.wake:
            self.session.changed()

    # --- Giao diện gọi / Called by the UI ---

    def state(self):
        return {"version": self.version, "message": self.message, "busy": self.busy, "notes": self.notes,
                "can_undo": bool(self.history),
                "groups": [{**{key: value for key, value in group.items() if key not in ("ids", "path")},
                            "count": len(group["ids"])} for group in self.groups]}

    def dismiss(self, version, group):
        """Bỏ một thẻ khỏi danh sách trong phiên này / Drop one card for this session."""
        def action():
            card = self._card(version, group)
            self.dismissed.update((card["path"], issue_id) for issue_id in card["ids"])
            self._publish(self.message, files=self.files)
            return {"message": "Đã bỏ đề xuất."}
        return self._guard(action)

    def navigate(self, version, group, issue_id):
        """Chọn đoạn có lỗi trong Word / Select the faulty paragraph in Word."""
        session = self.session
        with session.word_action:
            try:
                card = self._card(version, group)
                text = next((place["text"] for place in card["places"] if place["id"] == issue_id and place["block"]), None)
                with session.wake:
                    mode, doc, generation = session.mode, session.doc, session.generation
                if doc is None:
                    return navigation_result("STALE_SNAPSHOT")
                filepath = card["path"] if mode == "file" else None
                # Chỉ nhảy khi đoạn trích khớp đúng một đoạn / Jump only when exactly one paragraph matches.
                found = [part for part in doc.parts if part.paragraph and part.filepath == filepath
                         and text and plain(part.text).startswith(text)]
                if len(found) != 1:
                    return {"success": False, "code": "NOT_UNIQUE", "message": "Lỗi áp dụng cho cả trang, hoặc có nhiều đoạn giống nhau. Hãy xem ngữ cảnh."}
                snapshot = doc.word_text if mode == "word" else dict(doc.word_sources).get(filepath)
                code = jump_to_word(filepath or doc.identity, snapshot, (found[0].paragraph, 0, found[0].text, found[0].text),
                                    open_file=mode == "file", valid=lambda: session.generation == generation)
            except FixError:
                code = "STALE_SNAPSHOT"
            except Exception as exc:
                log_error("FORMAT_NAVIGATION_FAILED", exc)
                code = "COM_ERROR"
            return navigation_result(code)

    def _card(self, version, group):
        if version != self.version:
            raise FixError("Danh sách đã thay đổi. Hãy chọn lại.")
        if type(group) is not int or not 0 <= group < len(self.groups):
            raise FixError("Không tìm thấy lỗi đã chọn.")
        return self.groups[group]

    def _chosen(self, version, group, issue_id):
        """{tệp: mã lỗi} cần sửa; group None là tất cả / Issues to fix per file; a None group means all."""
        if version != self.version:
            raise FixError("Danh sách đã thay đổi. Hãy chọn lại.")
        chosen = {}
        for item in self.groups if group is None else [self._card(version, group)]:
            ids = [value for value in item["ids"] if issue_id in (None, value)] if item["fixable"] else []
            if ids:
                chosen.setdefault(item["path"], set(self.files[item["path"]][0].selected)).update(ids)
        if not chosen:
            raise FixError("Lỗi này không tự sửa được.")
        return chosen

    def _guard(self, action):
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "message": "Đang rà thể thức. Hãy thử lại sau giây lát."}
        try:
            return {"ok": True, **action()}
        except (FixError, PackageError) as exc:
            return {"ok": False, "message": str(exc)}
        except OSError as exc:
            log_error("FORMAT_SAVE_FAILED", exc)
            return {"ok": False, "message": "Không ghi được bản sao. Hãy kiểm tra quyền ghi của thư mục."}
        finally:
            self.lock.release()

    def preview(self, version, group=None, issue_id=None):
        def action():
            previews = {path: self.files[path][0].preview(ids)
                        for path, ids in self._chosen(version, group, issue_id).items()}
            new = sum(len(set(item.selected) - set(self.files[path][0].selected)) for path, item in previews.items())
            left = sum(len(item.not_fixed) for item in previews.values())
            introduced = sum(len(item.introduced) for item in previews.values())
            text = f"Sẽ sửa {new} chỗ trên bản sao; tệp gốc giữ nguyên."
            if left:
                text += f" {left} chỗ chưa sửa được."
            if introduced:
                text += f" {introduced} mục mới cần xem lại."
            return {"message": text}
        return self._guard(action)

    def save(self, version, group=None, issue_id=None):
        def action():
            saved = []
            try:
                for path, ids in self._chosen(version, group, issue_id).items():
                    output, preview = self.files[path][0].save(ids)
                    self.files[path] = self.files[path][0], preview.result
                    saved.append((path, output.name))
            finally:
                if saved:
                    self.history.append([path for path, _ in saved])
                    self._publish(self.message, files=self.files)
            names = ", ".join(name for _, name in saved)
            return {"message": f"Đã lưu và kiểm tra lại: {names}. Số trang có thể đổi, hãy xem lại bố cục và mục lục."}
        return self._guard(action)

    def undo(self):
        def action():
            if not self.history:
                raise FixError("Không còn thay đổi nào để hoàn tác.")
            names = []
            try:
                while self.history[-1]:
                    path = self.history[-1][-1]
                    output, preview = self.files[path][0].undo()
                    self.files[path] = self.files[path][0], preview.result
                    self.history[-1].pop()
                    names.append(output.name)
                self.history.pop()
            finally:
                self._publish(self.message, files=self.files)
            return {"message": f"Đã hoàn tác trên {', '.join(names)}."}
        return self._guard(action)
