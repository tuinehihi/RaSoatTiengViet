"""WebView2 frontend bridge and background proofreading session."""

import json
from threading import Condition, Event, Lock, Thread
from time import monotonic

from checker.engine import DEFAULT_MODEL, Scanner, added_word_spans
from documents.library import Corrections, FileSelection, accepted_original, is_accepted_issue, match_corrections
from documents.sources import APP_DIR, find_tesseract, jump_to_word, read_live_word
from word_com.word_runtime import LOG, log_error
from word_com.word_edits import apply_groups, edit_groups
from app_session.issue_registry import IssueRegistry, navigation_result
from app_session.issue_rows import row_key
from app_session.session_ai import SessionAI
from app_session.session_format import FormatReview
from standards.profile_loader import PROFILE_IDS
from app_session.layout_pipeline import layout_loop
from ai import llamacpp
from ai.spelling import SPELL_MODELS, VIT5_MODEL, LocalCorrector, default_spell_model, installed, make_corrector


from common.paths import RESOURCE_DIR
# Mã worker chạy mô hình ngoài tiến trình / Out-of-process model worker script.
WORKER = RESOURCE_DIR / "ai" / "spelling_worker.py"
WORD_POLL = 0.22
WORD_IDLE = 0.65


class Session(SessionAI):
    def __init__(self, corrections_path=APP_DIR / "TuDienCaNhan.sqlite3"):
        """Initialize session state and background AI workers."""
        self.wake = Condition()
        self.generation = 0
        self.revision = 0
        self.snapshot_version = 0
        self.mode = None
        self.path = None
        self.doc = None
        self.context = []
        self.issue_registry = IssueRegistry()
        self.navigation = navigation_result("IDLE")
        self.word_action = Lock()
        self.dismissed = {}
        self.applied = {}
        self.tasks = {}
        self.model_progress = {}
        self.model_rows = {}
        self.layout = {}
        self.layout_pending = None
        self.layout_inflight = None
        self.layout_requested = set()
        self.review_parts = ()
        self.cancel_ai = Event()
        self.scanner = Scanner()
        self.spell_scanner = Scanner()
        self.corrector = make_corrector(APP_DIR, WORKER)  # song song khi bật RSV_SCAN_PARALLEL / parallel with RSV_SCAN_PARALLEL
        self.missing_corrector = LocalCorrector(APP_DIR, WORKER)
        self.corrections = Corrections(corrections_path)
        self.tracked = {}
        self.dictionary_message = ""
        self.dictionary_count = 0
        self.accepted_terms = set()
        try:
            self.dictionary_count = len(self.corrections.entries())
            self.accepted_terms = set(self.corrections.accepted())
        except Exception:
            self.dictionary_message = "Chưa đọc được từ điển cá nhân."
        self.status = "Sẵn sàng"
        self.phase = "idle"
        self.ai_message = ""
        self.ai_complete = False
        # Ưu tiên GGUF chạy bằng llama.cpp, không có thì dùng Ollama / Prefer llama.cpp GGUF, else Ollama.
        self.model = llamacpp.default_model() or DEFAULT_MODEL
        self.models = (self.model,)
        self.model_message = ""
        self.settings_path = corrections_path.with_suffix(".settings.json")
        self.spell_model = default_spell_model(APP_DIR)  # ProtonX → NRL → Nôm → Ollama
        self.missing_model = "auto"
        self.dark_mode = False
        self.standard = "nd30"  # chuẩn thể thức người dùng chọn / the formatting standard the user picks
        self.dictionary_rules = self.layout_check = True
        try:
            saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
            saved_spell = saved.get("spell_model") if isinstance(saved, dict) else saved
            # Bỏ qua mô hình đã gỡ khỏi bộ cài / Ignore models no longer installed.
            if saved_spell == "ollama" or saved_spell in SPELL_MODELS and installed(APP_DIR, saved_spell):
                self.spell_model = saved_spell
            if isinstance(saved, dict) and saved.get("missing_model") == VIT5_MODEL and installed(APP_DIR, VIT5_MODEL):
                self.missing_model = VIT5_MODEL
            if isinstance(saved, dict):
                self.dark_mode = saved.get("dark_mode") is True
                self.dictionary_rules = saved.get("dictionary_rules") is not False
                self.layout_check = saved.get("layout_check") is not False
                if saved.get("standard") in PROFILE_IDS:
                    self.standard = saved["standard"]
        except (OSError, ValueError, TypeError):
            pass
        self.pin = False
        try:
            find_tesseract()
            self.ocr = True
        except RuntimeError:
            self.ocr = False
        Thread(target=layout_loop, args=(self,), name="LayoutWorker", daemon=True).start()
        for stage in ("spelling", "ollama"):
            Thread(target=self.ai_loop, args=(stage,), daemon=True).start()
        self.format = FormatReview(self)

    def changed(self):
        self.revision += 1
        self.wake.notify_all()

    def state(self, after):
        """Return a versioned snapshot to the frontend."""
        with self.wake:
            if after == self.revision:
                return None
            scope = self.dismiss_scope()
            laying_out = bool(self.layout_pending or self.layout_inflight is self.cancel_ai) and not self.cancel_ai.is_set()
            missing_layout = laying_out and any(
                None in self.layout.get(row, (None, None)) for row in self.layout_requested)
            ai_message = self.ai_message + (" · Đang xác định trang/dòng" if missing_layout else "")
            return {
                "revision": self.revision, "mode": self.mode, "phase": self.phase,
                "source": self.doc.name if self.doc else self.path.name if self.path else "",
                "notes": self.doc.notes if self.doc else (), "status": self.status,
                "ai_message": ai_message, "ai_complete": self.ai_complete, "layout_pending": laying_out, "rows": self.context,
                "dismiss_scope": scope, "navigation": self.navigation, "format_version": self.format.version,
                "has_dismissed": bool(self.applied or (self.doc and self.dismissed.get(self.doc.identity))),
                "settings": {"model": self.model, "models": self.models,
                             "spell_model": self.spell_model,
                             "missing_model": self.missing_model,
                             "ocr": self.ocr, "pin": self.pin, "dark_mode": self.dark_mode,
                             "dictionary_rules": self.dictionary_rules, "layout_check": self.layout_check,
                             "standard": self.standard,
                             "model_message": self.model_message,
                             "dictionary_count": self.dictionary_count,
                             "accepted_count": len(self.accepted_terms),
                             "dictionary_message": self.dictionary_message},
            }

    def dismiss_scope(self):
        """Bind UI actions to a document snapshot."""
        return str(hash((self.generation, self.snapshot_version, self.doc.identity))) if self.doc else None

    def apply_suggestions(self, scope, issue_ids):
        stale = {"count": 0, "message": "Danh sách đã thay đổi. Hãy chọn lại đề xuất."}
        with self.word_action:
            with self.wake:
                if (not self.doc or self.mode not in ("file", "word") or scope != self.dismiss_scope()
                        or not isinstance(issue_ids, list) or not issue_ids
                        or not all(isinstance(i, str) for i in issue_ids)):
                    return stale
                ids = set(issue_ids)
                rows = [r for r in self.context if r["issue_id"] in ids]
                if len(rows) != len(ids):
                    return stale
                files = self.mode == "file"
                groups = edit_groups(self.doc, rows, self.applied.values(), files)

            def valid():
                with self.wake:
                    return scope == self.dismiss_scope() and ids <= self.issue_registry.active.keys()

            done, warning = apply_groups(groups, files, valid)
            with self.wake:
                if done and scope == self.dismiss_scope():
                    self.applied.update((row_key(r), r) for r in rows if r["issue_id"] in done)
                    self.context = [r for r in self.context if r["issue_id"] not in done]
                    self.issue_registry.publish(scope, self.doc, self.context, row_key)
                    self.changed()
            message = f"Đã áp dụng {len(done)}/{len(ids)} đề xuất."
            if done:
                message += " Lưu trong Word để giữ thay đổi."
            if len(done) < len(ids):
                message += " " + (warning or "Đã bỏ qua vị trí không khớp hoặc chồng lấn. Hãy rà lại.")
            return {"count": len(done), "message": message}

    def dismiss(self, scope, key):
        with self.word_action:
            return self.dismiss_issue(scope, key)

    def dismiss_issue(self, scope, key):
        with self.wake:
            if not self.doc or scope != self.dismiss_scope() or not isinstance(key, list):
                return False
            key = tuple(key)
            remaining = [row for row in self.context if row_key(row) != key]
            if len(remaining) == len(self.context):
                return False
            identity = self.doc.identity
            self.dismissed.setdefault(identity, set()).add(key)
            self.context = remaining
            self.issue_registry.publish(scope, self.doc, self.context, row_key)
            tracked = self.tracked.get(self.doc.identity)
            if tracked and key[1] == "chinh_ta":
                tracked.difference_update(
                    item for item in tuple(tracked)
                    if item[0] == key[0] and item[2:4] == key[2:4]
                )
            self.changed()
        return True

    def confirm_correct(self, scope, key):
        with self.word_action:
            return self.confirm_issue(scope, key)

    def confirm_issue(self, scope, key):
        with self.wake:
            if not self.doc or scope != self.dismiss_scope() or not isinstance(key, list):
                return False
            row = next((row for row in self.context if row_key(row) == tuple(key)), None)
            if row is None:
                return False
            term = accepted_original(row["excerpt"], row["original"], row["start"])
            try:
                self.corrections.accept(term)
            except Exception:
                self.dictionary_message = "Chưa lưu được từ đã xác nhận vào từ điển cá nhân."
                self.changed()
                return False
            self.accepted_terms.add(term)
            self.dictionary_message = ""
            identity = self.doc.identity
            removed = {row_key(candidate) for candidate in self.context if row_key(candidate) == tuple(key) or self.is_accepted(
                candidate["excerpt"], candidate["original"], candidate["suggestion"], candidate["kind"],
                candidate["start"],
            )}
            self.context = [candidate for candidate in self.context if row_key(candidate) not in removed]
            self.issue_registry.publish(scope, self.doc, self.context, row_key)
            tracked = self.tracked.get(self.doc.identity)
            if tracked:
                tracked.difference_update(item for item in tuple(tracked) if self.is_accepted(
                    item[1] + item[2] + item[4], item[2], item[3], "chinh_ta"
                ))
            self.dismissed.setdefault(self.doc.identity, set()).add(tuple(key))
            self.changed()
        return True

    def is_accepted(self, excerpt, original, suggestion, kind, start=None):
        return is_accepted_issue(excerpt, original, suggestion, kind, self.accepted_terms, start)


    def start(self, mode, path=None, preserve=False):
        """Start a new generation and invalidate old UI actions."""
        if path is not None and not isinstance(path, FileSelection):
            path = FileSelection((path,))
        with self.wake:
            self.generation += 1
            self.issue_registry.clear()
            self.navigation = navigation_result("IDLE")
            generation = self.generation
            self.mode, self.path = mode, path
            self.applied.clear()
            self.doc = None
            if not preserve:
                self.tracked.clear()
            self.schedule_ai()
            self.phase = "loading"
            self.status = "Đang kết nối Word…" if mode == "word" else "Đang đọc tệp…"
            self.changed()
        Thread(target=self.watch, args=(generation, mode, path), daemon=True).start()

    def retry(self):
        with self.wake:
            mode, path = self.mode, self.path
            if mode:
                self.start(mode, path, preserve=True)

    def stop(self):
        """Cancel queued review work and retire issue IDs."""
        with self.wake:
            self.generation += 1
            self.issue_registry.clear()
            self.mode = None
            self.cancel_ai.set()
            self.tasks.clear()
            self.phase = "stopped"
            self.status = "Đã dừng rà soát"
            self.ai_message = ""
            self.ai_complete = False
            self.changed()
        self.corrector.release()
        self.missing_corrector.release()

    def watch(self, generation, mode, path):
        """Poll source changes and schedule a new review."""
        prior = None
        pending = None
        deadline = 0
        files = {}
        previous_ocr = None
        idle_polls = 0
        while True:
            with self.wake:
                if generation != self.generation:
                    return
                ocr = self.ocr
            try:
                reextracted = False
                if mode == "word":
                    document = read_live_word(track_caret=True, previous=prior)
                else:
                    document = path.read(ocr, files)
                    reextracted = previous_ocr is not None and ocr != previous_ocr
                    previous_ocr = ocr
                now = monotonic()
                doc_changed = document != prior
                token_finished = False
                if mode == "word" and doc_changed and prior and document.identity == prior.identity:
                    pending = document.caret_token
                    if pending:
                        before = next((part.text for part in prior.parts if part.location == pending[0]), "")
                        after = next((part.text for part in document.parts if part.location == pending[0]), "")
                        if before == after:
                            pending = None
                    deadline = now + WORD_IDLE
                elif mode == "word" and pending and (document.caret_token != pending or now >= deadline):
                    pending = None
                    token_finished = True
                elif doc_changed:
                    pending = None
                if doc_changed or token_finished:
                    with self.wake:
                        if generation != self.generation:
                            return
                        if reextracted:
                            self.tracked.pop(document.identity, None)
                        elif not pending:
                            self.learn(document)
                        if doc_changed:
                            self.applied.clear()
                            self.doc = document
                            self.snapshot_version += 1
                            self.phase = "active" if document.parts else "empty"
                            if mode == "word":
                                self.status = "Đang theo dõi Word"
                            elif document.parts:
                                self.status = "Đang theo dõi tệp đã lưu"
                            else:
                                self.status = "Tệp chưa có chữ để rà"
                            self.schedule_ai(prior, deadline if pending else None)
                            self.changed()
                        elif self.tasks:
                            for stage, task in self.tasks.items():
                                self.tasks[stage] = (*task[:3], now, *task[4:])
                            self.wake.notify_all()
                    prior = document
            except Exception as exc:
                log_error("WATCH_READ_FAILED", exc)
                with self.wake:
                    if generation != self.generation:
                        return
                    message = str(exc)
                    if self.status != message:
                        self.phase = "waiting" if mode == "word" else "error"
                        self.status = message
                        self.doc = None
                        self.schedule_ai()
                        self.changed()
                prior = pending = None
                self._pause(generation, 0.65 if mode == "word" else 1.4)
                continue
            # Reduce COM traffic during long idle periods, but poll quickly while typing.
            idle_polls = 0 if doc_changed or pending else min(idle_polls+1, 12)
            self._pause(generation, min(0.75, WORD_POLL+idle_polls*0.045) if mode == "word" else 1.4)

    def _pause(self, generation, seconds):
        until = monotonic() + seconds
        with self.wake:
            while generation == self.generation and (left := until - monotonic()) > 0:
                self.wake.wait(left)

    def learn(self, document):
        """Save corrections confirmed by document changes."""
        candidates = self.tracked.get(document.identity, set())
        if not candidates:
            return
        confirmed = match_corrections(document, candidates, confirmed=True)
        if not confirmed:
            return
        try:
            self.corrections.save({(original, suggestion) for _, _, original, suggestion, _ in confirmed})
            self.dictionary_count = len(self.corrections.entries())
            self.dictionary_message = ""
            candidates.difference_update(confirmed)
            self.changed()
        except Exception:
            self.dictionary_message = "Chưa lưu được cặp sửa vào từ điển cá nhân."
            self.changed()


    def navigate(self, scope, key):
        """Preserve the existing bool/string API used by the installed frontend."""
        result = self.navigate_detail(scope, key)
        if result['code'] == 'READ_ONLY':
            return 'readonly'
        if result['code'] == 'DOCUMENT_NOT_FOUND':
            return 'document'
        return result['success']

    def navigate_detail(self, scope, key):
        with self.word_action:
            with self.wake:
                generation = self.generation
            try:
                code = self.navigate_issue(scope, key)
            except Exception as exc:
                log_error('NAVIGATION_EXCEPTION', exc)
                code = 'COM_ERROR'
            result = navigation_result(code)
            LOG.info('NAVIGATION_RESULT code=%s generation=%s', code, generation)
            with self.wake:
                if generation == self.generation:
                    self.navigation = result
                    self.changed()
            return result

    def navigate_issue(self, scope, key):
        """Validate the UI request and build a Word navigation target."""
        with self.wake:
            doc = self.doc
            if not doc:
                return 'STALE_SNAPSHOT'
            if self.mode not in {'word', 'file'}:
                return 'UNSUPPORTED_MODE'
            # Resolve only active issues; legacy keys can alias a relocated issue.
            entry = self.issue_registry.get(scope, key)
            if entry is None:
                return 'STALE_SNAPSHOT'
            row = entry.row
            if row_key(row) in self.dismissed.get(doc.identity, ()):
                return 'STALE_SNAPSHOT'
            if not row['paragraph'] or row['anchor'] < 0:
                return 'UNSUPPORTED_SOURCE' if not row['paragraph'] else 'INVALID_OFFSET'
            filepath = row.get('filepath')
            if self.mode == 'file' and not filepath:
                return 'UNSUPPORTED_SOURCE'
            identity = filepath if self.mode == 'file' else doc.identity
            expected = next((part.text for part in doc.parts
                             if part.paragraph == row['paragraph'] and part.location == row['location']
                             and part.filepath == filepath), None)
            if expected is None:
                return 'STALE_SNAPSHOT'
            start, original = row['anchor'], row['original']
            if expected[start:start+len(original)] != original:
                return 'INVALID_OFFSET'
            selection_span = None
            if row['kind'] == 'thua_tu':
                removed = added_word_spans(row['suggestion'], original)
                if len(removed) == 1:
                    selection_span = removed[0]
            target = row['paragraph'], start, original, expected
            snapshot = doc.word_text if self.mode == 'word' else dict(doc.word_sources).get(filepath)
            open_file = self.mode == 'file'
            generation = self.generation
            LOG.info('NAVIGATION_REQUEST issue=%s paragraph=%s offset=%s mode=%s',
                     row['issue_id'], target[0], target[1], self.mode)
        return jump_to_word(identity, snapshot, target, open_file=open_file, selection_span=selection_span,
                            valid=lambda: self.generation == generation)

    def dictionary(self):
        with self.wake:
            return {"accepted": self.corrections.accepted(), "corrections": self.corrections.entries()}

    def change_dictionary(self, table, old, new):
        with self.wake:
            if not self.corrections.change(table, old, new):
                return False
            self.accepted_terms = set(self.corrections.accepted())
            self.dictionary_count = len(self.corrections.entries())
            self.dictionary_message = ""
            self.tracked.clear()
            if self.doc and self.mode:
                self.schedule_ai()
            self.changed()
            return True
