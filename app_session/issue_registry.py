"""Bounded, session-scoped issue IDs and backwards-compatible key aliases."""
from collections import OrderedDict
from dataclasses import dataclass
from uuid import uuid4


@dataclass
class Entry:
    row: dict


class IssueRegistry:
    def __init__(self, alias_limit=10000):
        self.alias_limit = alias_limit
        self.clear()

    def clear(self):
        self.scope = None
        self.active = {}
        self.aliases = OrderedDict()
        self.pending = {}

    def rebind(self, old_key, new_key):
        # Only the verified relocation path may carry an ID across snapshots.
        issue_id = self.aliases.get((self.scope, old_key))
        if issue_id in self.active:
            self.pending[new_key] = issue_id

    def publish(self, scope, document, rows, row_key):
        old_active, active = self.active, {}
        for row in rows:
            key = row_key(row)
            issue_id = self.pending.get(key) or self.aliases.get((scope, key))
            if not issue_id or issue_id not in old_active or issue_id in active:
                issue_id = uuid4().hex
            row['issue_id'] = issue_id
            active[issue_id] = Entry(row)
            self.aliases[(scope, key)] = issue_id
            self.aliases[(scope, issue_id)] = issue_id
            self.aliases.move_to_end((scope, key))
            self.aliases.move_to_end((scope, issue_id))
        self.scope = scope
        self.pending.clear()
        self.active = active
        # Remove aliases for retired issues; old scopes survive only for retained IDs.
        self.aliases = OrderedDict((key, ident) for key, ident in self.aliases.items() if ident in active)
        while len(self.aliases) > max(self.alias_limit, 2*len(rows)):
            self.aliases.popitem(last=False)

    def get(self, scope, key):
        if isinstance(key, (list, tuple)) and len(key) == 6:
            key = tuple(key)
        elif not isinstance(key, str):
            return None
        try:
            return self.active.get(self.aliases.get((scope, key)))
        except TypeError:
            return None


MESSAGES = {
    'IDLE': 'Chưa thực hiện định vị.',
    'OK': 'Đã chọn vị trí cần sửa trong Word.',
    'OK_BACKGROUND': 'Đã chọn lỗi. Hãy chuyển sang cửa sổ Word (Alt+Tab) để xem vùng chọn.',
    'READ_ONLY': 'Đã chọn vị trí lỗi; tài liệu đang được bảo vệ hoặc chỉ đọc.',
    'DOCUMENT_NOT_FOUND': 'Không tìm thấy đúng tài liệu Word.',
    'STALE_SNAPSHOT': 'Đề xuất đã thay đổi hoặc hết hiệu lực. Hãy chọn lại lỗi hiện tại.',
    'INVALID_OFFSET': 'Vị trí lỗi không còn hợp lệ. Hãy rà lại tài liệu.',
    'AMBIGUOUS_OR_STALE': 'Không thể xác minh duy nhất vị trí lỗi. Hãy rà lại tài liệu.',
    'RANGE_MISMATCH': 'Nội dung vùng Word không khớp đề xuất.',
    'SELECTION_MISMATCH': 'Word chưa chọn đúng vùng lỗi. Hãy thử lại.',
    'COM_BUSY': 'Word đang bận. Hãy đóng hộp thoại và thử lại.',
    'COM_ERROR': 'Không điều khiển được Word. Xem nhật ký định vị.',
    'UNSUPPORTED_MODE': 'Chế độ này không hỗ trợ định vị.',
    'UNSUPPORTED_SOURCE': 'Nguồn này không phải đoạn văn Word có thể định vị.',
}


def navigation_result(code):
    return {'success': code in {'OK', 'OK_BACKGROUND', 'READ_ONLY'}, 'code': code,
            'message': MESSAGES.get(code, 'Không thể định vị.')}
