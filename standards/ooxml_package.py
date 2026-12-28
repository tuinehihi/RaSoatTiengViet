"""Mở gói DOCX chỉ để đọc / Read-only access to a DOCX package."""
import hashlib
from io import BytesIO
from pathlib import Path
import posixpath
from zipfile import BadZipFile, ZipFile

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
# Chặn tệp nén độc hại / Guard against decompression bombs.
MAX_PART = 100 * 1024 * 1024


class PackageError(ValueError):
    """Tệp không kiểm tra thể thức được / The file cannot be inspected."""


def q(name):
    return f"{{{W}}}{name}"


def child_value(node, name):
    """Giá trị w:val của phần tử con / The w:val of a named child."""
    child = node.find(q(name)) if node is not None else None
    return child.get(q("val")) if child is not None else None


def is_on(node):
    """Thuộc tính bật/tắt của Word; thiếu w:val nghĩa là bật / Word on/off value; no w:val means on."""
    return node.get(q("val"), "1").lower() not in ("0", "false", "off")


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Package:
    """Ảnh chụp một tệp DOCX trong bộ nhớ, nên tệp gốc không bị khóa / In-memory snapshot, so the source is never locked."""

    def __init__(self, path, data=None):
        """data là nội dung đã có trong bộ nhớ, dùng khi xem trước / data is in-memory content, used for previews."""
        self.path = Path(path)
        if self.path.suffix.lower() not in (".docx", ".docm"):
            raise PackageError("Chỉ kiểm tra thể thức cho tệp DOCX hoặc DOCM.")
        data = self.path.read_bytes() if data is None else data
        self.data = data
        self.sha256 = hashlib.sha256(data).hexdigest()
        try:
            self.archive = ZipFile(BytesIO(data))
        except BadZipFile as exc:
            raise PackageError("Tệp Word bị hỏng hoặc được đặt mật khẩu.") from exc
        self.names = set(self.archive.namelist())
        self._xml = {}
        self.main = next((target for kind, target in self.relationships("").values() if kind == "officeDocument"), None)
        self.document = self.xml(self.main) if self.main else None
        if self.document is None:
            raise PackageError("Tệp Word không có phần nội dung chính.")
        if self.document.tag != q("document") or self.document.find(q("body")) is None:
            raise PackageError("Định dạng Word này chưa được hỗ trợ (có thể là Strict Open XML).")
        # Chữ ký số nằm trong thư mục riêng của gói / Digital signatures live in their own folder.
        self.signed = any(name.lower().startswith("_xmlsignatures/") for name in self.names)

    def xml(self, name):
        """Đọc một phần XML, không tải thực thể hay mạng / Parse a part without entities or network access."""
        if name not in self._xml:
            root = None
            if name in self.names:
                if self.archive.getinfo(name).file_size > MAX_PART:
                    raise PackageError("Tệp Word quá lớn để kiểm tra thể thức.")
                parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
                try:
                    root = etree.fromstring(self.archive.read(name), parser)
                except (etree.XMLSyntaxError, BadZipFile, RuntimeError) as exc:
                    raise PackageError(f"Không đọc được phần {name} trong tệp Word.") from exc
            self._xml[name] = root
        return self._xml[name]

    def relationships(self, part):
        """{rId: (loại, tên phần)} của một phần / Internal relationships of a part."""
        folder, base = posixpath.split(part)
        root = self.xml(posixpath.join(folder, "_rels", f"{base}.rels"))
        found = {}
        for rel in root if root is not None else ():
            if not isinstance(rel.tag, str) or rel.get("TargetMode") == "External":
                continue
            target = rel.get("Target", "")
            target = target[1:] if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            found[rel.get("Id")] = rel.get("Type", "").rsplit("/", 1)[-1], target
        return found

    def related(self, kind):
        """Phần XML liên kết với nội dung chính theo loại / XML part linked from the main document by type."""
        return next((self.xml(target) for found, target in self.relationships(self.main).values() if found == kind), None)
