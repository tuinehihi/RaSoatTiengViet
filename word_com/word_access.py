"""Word COM document access, selection and page layout."""
from contextlib import contextmanager, suppress
import ctypes
from ctypes import wintypes
from pathlib import Path
from threading import Lock
import os
import re
from uuid import UUID
from documents.document_types import Document, paragraphs
from word_com.word_mapping import clean, normalize_with_map, word_span, word_bounds, WordTextIndex, relocate_word_target, resolve_target, word_paragraph_starts
from word_com.word_runtime import LOG, log_error, serialized_word
WORD_FILE_LAYOUT = Lock()

from word_com.word_com_ranges import (content_text, range_text, normalized, resolve_com_range,
                             range_information)


def verified_com_range(doc, index, target):
    return resolve_com_range(doc, index, target)


def activate_word_window(doc):
    """Try foreground activation without changing the document or stealing focus forcibly."""
    import sys
    if sys.platform != 'win32':
        return False
    step = 'IMPORT'
    try:
        import win32gui
        import win32con
        step = 'WINDOW_HANDLE'
        try:
            hwnd = int(doc.ActiveWindow.Hwnd)
        except Exception:
            hwnd = int(doc.Application.Hwnd)
        # GetAncestor is not exposed by every pywin32 build.
        step = 'ROOT_WINDOW'
        root = ctypes.WinDLL('user32', use_last_error=True).GetAncestor
        root.argtypes = (wintypes.HWND, wintypes.UINT)
        root.restype = wintypes.HWND
        hwnd = root(hwnd, 2) or hwnd
        if not win32gui.IsWindow(hwnd):
            LOG.warning('FOREGROUND_INVALID_HANDLE')
            return False
        step = 'RESTORE'
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        step = 'ACTIVATE'
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception as exc:
            log_error('FOREGROUND_DENIED', exc)
        step = 'VERIFY'
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        step = 'FLASH'
        win32gui.FlashWindow(hwnd, True)
        LOG.info('FOREGROUND_FLASH')
    except Exception as exc:
        log_error('FOREGROUND_' + step, exc)
        LOG.warning('FOREGROUND_ERROR_DETAIL winerror=%s errno=%s',
                    getattr(exc, 'winerror', None), getattr(exc, 'errno', None))
    return False


def navigate_word_range(doc, paragraph, offset, original, expected, *, valid=lambda: True, snapshot=None):
    """Select verified text without modifying any document formatting."""
    current = content_text(doc)
    if snapshot is not None and current != snapshot:
        return "INVALID_OFFSET"
    snapshot = current
    index = WordTextIndex(snapshot, int(doc.Content.Start))
    if not index.bounds(paragraph, offset, original, expected):
        return 'INVALID_OFFSET'
    target = verified_com_range(doc, index, (paragraph, offset, original, expected))
    if target is None:
        LOG.warning('RANGE_MISMATCH paragraph=%s offset=%s', paragraph, offset)
        return 'RANGE_MISMATCH'
    bounds = int(target.Start), int(target.End)
    if not valid():
        return "STALE_SNAPSHOT"
    if content_text(doc) != snapshot:
        return "INVALID_OFFSET"
    doc.Activate()
    # Selection is the native visible marker; it never writes to the file.
    target.Select()
    try:
        doc.ActiveWindow.ScrollIntoView(target, True)
    except Exception as exc:
        log_error('SCROLL_FAILED', exc)
    foreground_ok = activate_word_window(doc)
    selection = doc.ActiveWindow.Selection
    # Selection.Range shares the retrieval policy used by the document reader.
    selected_range = getattr(selection, 'Range', selection)
    if int(selection.Start) != bounds[0] or int(selection.End) != bounds[1] or int(selection.StoryType) != 1 or normalized(selected_range) != original:
        return 'SELECTION_MISMATCH'
    if doc.ReadOnly or int(doc.ProtectionType) != -1:
        return 'READ_ONLY'
    return 'OK' if foreground_ok else 'OK_BACKGROUND'

def active_word_document(client, identity=None):
    doc = visible_word_document(client, identity)
    if doc is None:
        word = client.GetActiveObject("Word.Application")
        doc = word.ActiveDocument
        if identity is not None and not same_identity(str(doc.FullName), identity):
            return next((item for item in word.Documents if same_identity(str(item.FullName), identity)), None)
    return doc


@serialized_word(priority=0)
def jump_to_word(identity, expected_text, target, *, open_file=False, selection_span=None, valid=lambda: True):
    """Resolve against the current document and retry once if text changes."""
    try:
        if not valid():
            return "STALE_SNAPSHOT"
        with word_com() as client:
            try:
                doc = active_word_document(client, identity)
            except Exception as exc:
                if getattr(exc, 'hresult', None) in (-2147418111, -2147417846):
                    raise
                log_error('ACTIVE_DOCUMENT_LOOKUP', exc)
                doc = None
            if doc is None and open_file:
                # Open only the selected source file, with macros disabled.
                path = Path(identity)
                if not path.is_file() or path.suffix.lower() not in {'.doc', '.docx', '.docm'}:
                    return 'DOCUMENT_NOT_FOUND'
                try:
                    word = client.GetActiveObject('Word.Application')
                except Exception:
                    word = client.Dispatch('Word.Application')
                security = word.AutomationSecurity
                try:
                    word.AutomationSecurity = 3
                    doc = word.Documents.Open(str(path), ConfirmConversions=False,
                                              AddToRecentFiles=False, Visible=True)
                    word.Visible = True
                finally:
                    word.AutomationSecurity = security
            if doc is None or not same_identity(str(doc.FullName), identity):
                return 'DOCUMENT_NOT_FOUND'
            for _ in range(2):
                current = content_text(doc)
                resolved = relocate_word_target(expected_text, current, target)
                if not resolved:
                    return 'AMBIGUOUS_OR_STALE'
                if selection_span is not None:
                    number, offset, phrase, expected = resolved
                    a, b = selection_span
                    resolved = number, offset+a, phrase[a:b], expected
                result = navigate_word_range(doc, *resolved, valid=valid, snapshot=current)
                if result not in {'INVALID_OFFSET', 'RANGE_MISMATCH', 'SELECTION_MISMATCH'}:
                    return result
            return result
    except Exception as exc:
        log_error('COM_ERROR', exc)
        return 'COM_BUSY' if getattr(exc, 'hresult', None) in (-2147418111, -2147417846) else 'COM_ERROR'


def same_identity(left, right):
    return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))

@serialized_word
def word_issue_locations(identity, expected_text, anchors):
    """Read page and line at each issue without moving the user selection."""
    if not anchors:
        return {}
    with word_com() as client:
        doc = active_word_document(client, identity)
        if doc is None or not same_identity(str(doc.FullName), identity) or content_text(doc) != expected_text:
            LOG.info('LIVE_LAYOUT_SNAPSHOT_MISMATCH')
            return {}
        with suppress(Exception):
            doc.Repaginate()
        index = WordTextIndex(expected_text, int(doc.Content.Start))
        positions = {}
        for key, target in anchors.items():
            selected = verified_com_range(doc, index, target)
            if selected is not None:
                positions[key] = int(selected.Start)
        return word_range_information(doc, positions)


def word_range_information(doc, anchors, *, private_window=False):
    locations = {}
    for key, start in anchors.items():
        try:
            point = doc.Range(start, start)
            values = []
            for code in (3, 10):
                try:
                    value = range_information(point, code)
                    values.append(value if value > 0 else None)
                    if value <= 0:
                        LOG.info('LAYOUT_UNAVAILABLE start=%s code=%s value=%s', start, code, value)
                except Exception as exc:
                    log_error('LAYOUT_INFORMATION_' + str(code), exc)
                    values.append(None)
            # Only a private read-only window may move its selection for layout.
            # Never move the user's caret during background layout calculation.
            if private_window and any(value is None for value in values):
                try:
                    point.Select()
                    selection = doc.ActiveWindow.Selection
                    for i, code in enumerate((3, 10)):
                        if values[i] is None:
                            try:
                                value = range_information(selection, code)
                                if value > 0:
                                    values[i] = value
                                    LOG.info('LAYOUT_SELECTION_RECOVERED start=%s code=%s', start, code)
                            except Exception as exc:
                                log_error('LAYOUT_SELECTION_' + str(code), exc)
                except Exception as exc:
                    log_error('LAYOUT_PRIVATE_SELECT_FAILED', exc)
            locations[key] = tuple(values)
        except Exception as exc:
            log_error("LAYOUT_RANGE_FAILED", exc)
    return locations


@serialized_word(priority=20)
def word_file_locations(path, targets, cancelled, expected_text=None):
    """Compute file layout in a private read-only Word instance."""
    with WORD_FILE_LAYOUT:
        if cancelled.is_set():
            return {}
        with read_only_word(path) as doc:
            # Print layout is needed for reliable line metrics in the private instance.
            try:
                doc.ActiveWindow.View.Type = 3  # wdPrintView
            except Exception as exc:
                log_error('LAYOUT_VIEW_FAILED', exc)
            doc.Repaginate()
            current = content_text(doc)
            index = WordTextIndex(current, int(doc.Content.Start))
            anchors = {}
            for key, target in targets.items():
                if cancelled.is_set():
                    return {}
                resolved = relocate_word_target(expected_text, current, target)
                if resolved and (selected := verified_com_range(doc, index, resolved)) is not None:
                    anchors[key] = int(selected.Start)
            LOG.info('FILE_LAYOUT_RESOLVED requested=%s resolved=%s', len(targets), len(anchors))
            return word_range_information(doc, anchors, private_window=True)


def caret_token(text, offset):
    """Map Word's character offset to the token in the normalized paragraph."""
    parts = text.split("\r")
    starts = word_paragraph_starts(parts)
    index = max((number for number, start in enumerate(starts) if start <= offset), default=0)
    encoded = parts[index].encode("utf-16-le", errors="surrogatepass")
    line = encoded[:max(0, offset - starts[index]) * 2].decode("utf-16-le", errors="ignore")
    before = "\r".join(parts[:index] + [line])
    if not line or line[-1].isspace() or line[-1] == "\x07":
        return None
    normalized = clean(line.replace("\x07", " "))
    match = re.search(r"[^\W\d_]+$", normalized)
    return (f"Đoạn {before.count(chr(13)) + 1}", match.start()) if match else None


@contextmanager
def word_com():
    try:
        from win32com import client
    except ImportError as exc:
        raise RuntimeError("Thiếu pywin32. Hãy chạy bằng MoUngDung.py.") from exc
    # Dùng mã trả về của COM để chỉ giải phóng lượt khởi tạo do hàm này tạo.
    ole32 = ctypes.WinDLL("ole32")
    initialize = ole32.CoInitializeEx
    initialize.argtypes = (ctypes.c_void_p, wintypes.DWORD)
    initialize.restype = ctypes.c_long
    result = initialize(None, 2)  # COINIT_APARTMENTTHREADED
    if result not in (0, 1, -2147417850):  # RPC_E_CHANGED_MODE
        raise OSError(f"Không khởi tạo được COM của Word ({result}).")
    try:
        yield client
    finally:
        if result in (0, 1):
            ole32.CoUninitialize()


@serialized_word
def read_live_word(track_caret=False, previous=None):
    """Read the current document and caret without editing Word."""
    editing = None
    with word_com() as client:
        doc = word = None
        try:
            doc = visible_word_document(client)
            if doc is None:
                word = client.GetActiveObject("Word.Application")
                doc = word.ActiveDocument
            name, identity, text = str(doc.Name), str(doc.FullName), content_text(doc)
            if track_caret:
                with suppress(Exception):
                    selection = doc.ActiveWindow.Selection
                    if selection.StoryType == 1 and selection.Start == selection.End:
                        # Derive the caret from the actual COM prefix, not a guessed offset.
                        prefix = range_text(doc.Range(int(doc.Content.Start), int(selection.Start)))
                        from word_com.word_mapping import width
                        editing = caret_token(prefix, width(prefix))
        except Exception as exc:
            raise RuntimeError(
                "Đang chờ Word. Hãy mở một tài liệu trong Word trên máy, rồi chuyển sang cửa sổ này. "
                "Nếu Word đang mở hộp thoại, hãy đóng hộp thoại đó."
            ) from exc
        finally:
            doc = word = None
    parts = (previous.parts if previous and previous.identity == identity and previous.word_text == text
             else paragraphs(text))
    return Document(name, identity, parts, caret_token=editing, word_text=text)


def visible_word_document(client, identity=None):
    """Locate Word documents through native window automation."""
    import pythoncom
    import win32gui

    desktop_windows = []
    win32gui.EnumWindows(lambda hwnd, _: desktop_windows.append(hwnd) or True, None)
    foreground = win32gui.GetForegroundWindow()
    if foreground in desktop_windows:
        desktop_windows.remove(foreground)
        desktop_windows.insert(0, foreground)

    native_object = ctypes.OleDLL("oleacc").AccessibleObjectFromWindow
    native_object.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p,
                             ctypes.POINTER(ctypes.c_void_p))
    iid = (ctypes.c_ubyte * 16).from_buffer_copy(UUID(str(pythoncom.IID_IDispatch)).bytes_le)
    for window in desktop_windows:
        try:
            if not win32gui.IsWindowVisible(window) or win32gui.GetClassName(window) != "OpusApp":
                continue
            children = []
            win32gui.EnumChildWindows(window, lambda hwnd, _: children.append(hwnd) or True, None)
            for child in children:
                if win32gui.GetClassName(child) != "_WwG" or not win32gui.IsWindowVisible(child):
                    continue
                with suppress(OSError, pythoncom.com_error, AttributeError):
                    pointer = ctypes.c_void_p()
                    native_object(child, 0xFFFFFFF0, iid, ctypes.byref(pointer))  # OBJID_NATIVEOM
                    if not pointer:
                        continue
                    try:
                        dispatch = pythoncom.ObjectFromAddress(pointer.value, pythoncom.IID_IDispatch)
                    finally:
                        vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
                        ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtable[2])(pointer)
                    doc = client.Dispatch(dispatch).Document
                    if identity is None or same_identity(str(doc.FullName), identity):
                        return doc
        except OSError:
            continue  # A window may close during enumeration.
    return None


@contextmanager
def read_only_word(path):
    """Open a private read-only Word instance for extraction."""
    with word_com() as client:
        word = client.DispatchEx("Word.Application")
        doc = None
        try:
            word.AutomationSecurity = 3
            word.DisplayAlerts = 0
            doc = word.Documents.Open(
                str(path), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False,
                PasswordDocument=" ", Visible=False, OpenAndRepair=False, NoEncodingDialog=True,
            )
            yield doc
        finally:
            if doc is not None:
                with suppress(Exception):
                    invoke_word_method(doc, "Close", 0)
            doc = None
            with suppress(Exception):
                quit_word(word)
            word = None


@serialized_word
def read_legacy_word(path):
    """Read a saved Word document using the Word text model."""
    with read_only_word(path) as doc:
        text = content_text(doc)
        return Document(path.name, str(path), paragraphs(text), word_text=text)


def quit_word(word):
    invoke_word_method(word, "Quit", 0)


def invoke_word_method(obj, name, *arguments):
    import pythoncom

    dispatch = obj._oleobj_
    method = dispatch.GetIDsOfNames(0, name)
    dispatch.Invoke(method, 0, pythoncom.DISPATCH_METHOD, False, *arguments)


