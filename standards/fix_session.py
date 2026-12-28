"""Phiên sửa thể thức: xem trước, lưu bản sao, hoàn tác, kiểm tra lại / Preview, save a copy, undo and re-check.

Mỗi lần đều dựng lại từ nội dung gốc với đúng các lỗi đã chọn, nên hoàn tác không để lại dấu vết.
Every version is rebuilt from the original content with the chosen issues, so undo leaves no residue.
"""
from dataclasses import dataclass, field
import hashlib
from itertools import count
import os
from pathlib import Path

from standards.inspector import inspect_document
from standards.patcher import patch
from standards.validator import validate

SUFFIX = "_hieuchinh"


class FixError(ValueError):
    """Không sửa được theo yêu cầu / The requested fix is not possible."""


@dataclass(frozen=True)
class Preview:
    selected: tuple  # mã lỗi đã chọn / chosen issue IDs
    fixed: tuple  # lỗi đã hết sau khi kiểm tra lại / issues gone after the re-check
    not_fixed: tuple  # lỗi vẫn còn / issues still present
    introduced: tuple  # lỗi mới phát sinh / issues that were not there before
    result: object = field(repr=False)  # kết quả kiểm tra lại đầy đủ / the full re-check
    data: bytes = field(repr=False)


class FixSession:
    def __init__(self, path, profile, kind=None):
        self.path, self.profile = Path(path), profile
        model = inspect_document(self.path)
        self.source = model.package.data
        self.result = validate(model, profile, kind)
        self.fixable = {issue.issue_id: issue for issue in self.result.issues if issue.fix_kind == "format_only"}
        self.output = self.output_hash = None
        self.history = []  # các lựa chọn đã lưu, mới nhất ở cuối / saved selections, latest last

    @property
    def selected(self):
        return self.history[-1] if self.history else ()

    def preview(self, issue_ids=None):
        """Dựng bản sửa trong bộ nhớ và kiểm tra lại; None là mọi lỗi sửa được / Build and re-check in memory."""
        chosen = set(self.fixable) if issue_ids is None else set(issue_ids)
        if chosen - self.fixable.keys():
            raise FixError("Có lỗi không được phép tự sửa hoặc không còn trong kết quả kiểm tra.")
        # Giữ thứ tự của báo cáo để kết quả luôn giống nhau / Report order keeps the output deterministic.
        issues = [issue for issue_id, issue in self.fixable.items() if issue_id in chosen]
        if issues:
            rules = {rule["id"]: rule for rule in self.profile["rules"]}
            data = patch(inspect_document(self.path, self.source), rules, self.profile["tolerance"], issues)
            result = validate(inspect_document(self.path, data), self.profile, self.result.kind)
        else:
            data, result = self.source, self.result
        before = {issue.issue_id for issue in self.result.issues}
        after = {issue.issue_id for issue in result.issues}
        return Preview(tuple(issue.issue_id for issue in issues),
                       tuple(issue for issue in issues if issue.issue_id not in after),
                       tuple(issue for issue in issues if issue.issue_id in after),
                       tuple(issue for issue in result.issues if issue.issue_id not in before), result, data)

    def save(self, issue_ids=None):
        """Lưu bản sao với đúng các lỗi đã chọn / Save a copy with exactly the chosen fixes."""
        preview = self.preview(issue_ids)
        if not preview.selected and self.output is None:
            raise FixError("Chưa chọn lỗi nào để sửa.")
        self._write(preview.data)
        self.history.append(preview.selected)
        return self.output, preview

    def undo(self):
        """Trở về lựa chọn của lần lưu trước / Return to the previously saved selection."""
        if not self.history:
            raise FixError("Không còn thay đổi nào để hoàn tác.")
        preview = self.preview(self.history[-2] if len(self.history) > 1 else ())
        self._write(preview.data)
        self.history.pop()
        return self.output, preview

    # --- Ghi tệp / Writing files ---

    def _write(self, data):
        try:
            unchanged = self.path.read_bytes() == self.source
        except FileNotFoundError:
            unchanged = False
        if not unchanged:
            raise FixError("Văn bản gốc đã thay đổi. Hãy kiểm tra thể thức lại trước khi sửa.")
        if not (self._own_copy() and self._replace(data)):
            self._create(data)
        self.output_hash = hashlib.sha256(data).hexdigest()

    def _own_copy(self):
        """Bản sao còn nguyên như lúc chương trình ghi / The copy is exactly as this program wrote it."""
        try:
            return self.output is not None and hashlib.sha256(self.output.read_bytes()).hexdigest() == self.output_hash
        except OSError:
            return False

    def _replace(self, data):
        temporary = self.output.with_name(f"~{self.output.name}.tmp")
        try:
            temporary.write_bytes(data)
            os.replace(temporary, self.output)
            return True
        except PermissionError:
            return False  # bản sao đang mở trong Word, ghi sang tệp mới / the copy is open in Word, use a new file
        finally:
            temporary.unlink(missing_ok=True)

    def _create(self, data):
        """Tạo tệp mới, không bao giờ đè tệp có sẵn / Create a new file, never overwriting an existing one."""
        for index in count(1):
            target = self.path.with_name(f"{self.path.stem}{SUFFIX}{'' if index == 1 else f'_{index}'}{self.path.suffix}")
            try:
                file = target.open("xb")
            except FileExistsError:
                continue
            try:
                with file:
                    file.write(data)
            except OSError:
                target.unlink(missing_ok=True)
                raise
            self.output = target
            return
