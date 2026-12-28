"""WebView2 API and application entry point."""
from app_session.session import Session
# Preserve the public row helpers used by existing integrations.
from app_session.issue_rows import make_row, row_key
from documents.library import FileSelection
from time import sleep
from documents.sources import APP_DIR
from common.paths import RESOURCE_DIR as ASSET_DIR
from updater.service import Updater

class Desktop:
    def __init__(self, webview):
        self._webview = webview
        self._session = Session()
        self._window = None
        # Cập nhật qua GitHub Release / Updates via GitHub Releases.
        self._updater = Updater()

    def state(self, after=-1):
        return self._session.state(after)

    def navigate(self, scope, key):
        return self._session.navigate(scope, key)

    def navigate_detail(self, scope, key):
        return self._session.navigate_detail(scope, key)

    def dictionary(self):
        return self._session.dictionary()

    def change_dictionary(self, table, old, new):
        return self._session.change_dictionary(table, old, new)

    def dismiss(self, scope, key):
        return self._session.dismiss(scope, key)

    def apply_suggestions(self, scope, issue_ids):
        return self._session.apply_suggestions(scope, issue_ids)

    # Thể thức văn bản / Document formatting
    def format_state(self):
        return self._session.format.state()

    def format_preview(self, version, group=None, issue_id=None):
        return self._session.format.preview(version, group, issue_id)

    def format_save(self, version, group=None, issue_id=None):
        return self._session.format.save(version, group, issue_id)

    def format_dismiss(self, version, group):
        return self._session.format.dismiss(version, group)

    def format_navigate(self, version, group, issue_id):
        return self._session.format.navigate(version, group, issue_id)

    def format_undo(self):
        return self._session.format.undo()

    def confirm_correct(self, scope, key):
        return self._session.confirm_correct(scope, key)

    def follow_word(self):
        self._session.start("word")

    def pick_file(self):
        selection = self._choose(
            self._webview.FileDialog.OPEN, allow_multiple=True,
            file_types=("Tài liệu Word và PDF (*.docx;*.docm;*.doc;*.pdf)",),
        )
        if selection:
            self._session.start("file", FileSelection(selection))

    def pick_folder(self):
        selection = self._choose(self._webview.FileDialog.FOLDER)
        if selection:
            self._session.start("file", FileSelection(folder=selection[0]))

    def _choose(self, dialog_type, **options):
        from System import Action

        selected = None

        def show():
            nonlocal selected
            selected = self._window.create_file_dialog(dialog_type, **options)

        self._window.native.Invoke(Action(show))
        return selected

    def retry(self):
        self._session.retry()

    def stop(self):
        self._session.stop()

    def options(self, values):
        if isinstance(values, dict):
            if "pin" in values:
                self._pin_window(bool(values["pin"]))
            self._session.options(values)

    def _pin_window(self, pinned):
        import win32con
        import win32gui

        handle = int(self._window.native.Handle.ToInt64())
        win32gui.SetWindowPos(
            handle, win32con.HWND_TOPMOST if pinned else win32con.HWND_NOTOPMOST, 0, 0, 0, 0,
            win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
            | win32con.SWP_NOOWNERZORDER | win32con.SWP_ASYNCWINDOWPOS,
        )

    def update_state(self):
        return self._updater.state()

    def check_update(self):
        return self._updater.check()

    def suggest_update(self):
        return self._updater.check(automatic=True)

    def start_update(self):
        # Tải xong thì đóng cửa sổ để script thay tệp / Close the window once downloads finish so the script can swap files.
        return self._updater.start(on_ready=lambda: self._window.destroy())

    def refresh_models(self):
        self._session.refresh_models()

    def copy(self, text):
        import win32clipboard

        if not isinstance(text, str) or len(text) > 8000:
            return False
        for _ in range(4):
            try:
                win32clipboard.OpenClipboard()
                break
            except Exception:
                sleep(0.05)
        else:
            return False
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
            return True
        finally:
            win32clipboard.CloseClipboard()


def run():
    import webview
    from webview.guilib import initialize

    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    # Chọn cổng cục bộ mới cho mỗi phiên để WebView2 không lấy tài nguyên từ bản cũ.
    webview.settings["DEFAULT_HTTP_PORT"] = None
    if initialize("edgechromium").renderer != "edgechromium":
        raise RuntimeError("Cần cài Microsoft Edge WebView2 Runtime để mở ứng dụng.")
    desktop = Desktop(webview)
    # Mở với chiều rộng nhỏ nhất để đặt cạnh Word / Open at the minimum width to sit beside Word.
    desktop._window = webview.create_window(
        "Rà soát tiếng Việt", str(ASSET_DIR / "ui" / "index.html"),
        js_api=desktop, width=390, height=700, min_size=(390, 470), background_color="#f4f6f4",
    )
    desktop.refresh_models()
    try:
        webview.start(gui="edgechromium", private_mode=False,
                      storage_path=str(APP_DIR / ".webview"), icon=str(ASSET_DIR / "assets" / "RaSoatTiengViet.ico"))
    finally:
        desktop._session.stop()
        desktop._session.corrector.close()
        desktop._session.missing_corrector.close()


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        import ctypes
        import traceback

        (APP_DIR / "LoiKhoiDong.log").write_text(traceback.format_exc(), encoding="utf-8")
        ctypes.windll.user32.MessageBoxW(
            None, f"Không mở được ứng dụng WebView2.\n{exc}\n\nChi tiết trong LoiKhoiDong.log.",
            "Rà soát tiếng Việt", 0x10,
        )
