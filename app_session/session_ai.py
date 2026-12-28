"""AI scheduling, cached results and model configuration for a review session."""
import json
from threading import Event, Thread
from time import monotonic
from checker.engine import DEFAULT_MODEL, Edit, OllamaUnavailable, local_models, relocate_edits, segments
from documents.library import correction_candidate, match_corrections
from documents.sources import word_file_locations, word_issue_locations
from word_com.word_runtime import log_error
from ai.spelling import SPELL_MODELS, VIT5_LABEL, VIT5_MODEL
from app_session.issue_rows import make_row, model_issue_key, row_key
from app_session.layout_pipeline import queue_layout
from language.language_quality import resolve_conflicts
from language.text_rules import merge_rules, rule_rows
from standards.profile_loader import PROFILE_IDS


class SessionAI:
    def schedule_ai(self, prior=None, when=None):
        """Cancel stale work and retain safely relocated suggestions."""
        self.cancel_ai.set()
        self.cancel_ai = Event()
        previous_layout, self.layout = self.layout, {}
        self.layout_pending = None
        self.layout_requested.clear()
        self.review_parts = tuple(segments(self.doc.parts)) if self.doc else ()
        priority = set()
        if prior and self.doc and prior.identity == self.doc.identity:
            previous = tuple(segments(prior.parts))
            # Prioritize changed paragraphs, not identical segments with shifted numbering.
            old_paragraphs = {(p.filepath,p.location):p.text for p in prior.parts}
            changed = {(p.filepath,p.location) for p in self.doc.parts
                       if old_paragraphs.get((p.filepath,p.location)) != p.text}
            priority = {p.text for p in self.review_parts if (p.filepath,p.location) in changed}
            dismissed = self.dismissed.get(self.doc.identity, set())
            old_text = {(p.filepath,p.location):p.text for p in prior.parts}
            new_text = {(p.filepath,p.location):p.text for p in self.doc.parts}
            for stage, old_rows in self.model_rows.items():
                retained = []
                for old_part, old_edit, part, edit in relocate_edits(old_rows, previous, self.review_parts, prior, self.doc):
                    if old_text.get((old_part.filepath,old_part.location)) != new_text.get((part.filepath,part.location)):
                        continue
                    old_key = model_issue_key(old_part, old_edit)
                    new_key = model_issue_key(part, edit)
                    if old_key in dismissed:
                        dismissed.add(new_key)
                    self.issue_registry.rebind(old_key, new_key)
                    # Keep the last display coordinates during live reflow.
                    # Navigation and edits always verify the current Word range.
                    if (self.doc.word_text is not None and old_part.paragraph == part.paragraph
                            and (old_part, old_edit) in previous_layout):
                        self.layout[part, edit] = previous_layout[old_part, old_edit]
                    retained.append((part, edit))
                self.model_rows[stage] = retained
            self.refresh_context(self.doc)
            if self.doc.word_text is not None:
                queue_layout(self, self.doc, self.cancel_ai,
                             [row for group in self.model_rows.values() for row in group])
        else:
            self.context = []
            self.issue_registry.clear()
            self.model_rows.clear()
        self.tasks.clear()
        self.model_progress.clear()
        self.ai_message = ""
        self.ai_complete = False
        if self.doc and self.doc.parts and self.mode:
            snapshot = self.doc
            local = self.spell_model != "ollama"
            deadline = when or monotonic()
            offline = self.missing_model == VIT5_MODEL
            self.tasks["ollama"] = (snapshot, VIT5_MODEL if offline else self.model,
                                    self.cancel_ai, deadline, local or offline, priority, None)
            self.model_progress["ollama"] = (False, "Đang chờ rà từ thiếu", "")
            if local or offline:
                self.tasks["spelling"] = (snapshot, self.spell_model if local else self.model,
                                          self.cancel_ai, deadline, False, priority, self.model if local and not offline else None)
                self.model_progress["spelling"] = (False, "Chính tả đang chờ", "")
            self.ai_message = "Đang chờ rà bằng mô hình…"


    def refresh_context(self, document):
        """Merge model results and publish stable issue IDs."""
        dismissed = self.dismissed.get(document.identity, ())
        order = {(part.filepath,part.location,part.paragraph): index for index, part in enumerate(document.parts)}
        rows = resolve_conflicts([item for source in ("spelling", "ollama") for item in self.model_rows.get(source, ())])
        rows = sorted(
            merge_rules(rows, self.model_rows.get("rules", ())),
            key=lambda item: (order.get((item[0].filepath,item[0].location,item[0].paragraph),len(order)),
                              item[0].offset+(item[1].start or 0)),
        )
        visible = {}
        candidates = set()
        for part, edit in rows:
            key = model_issue_key(part, edit)
            if key in self.applied or key in dismissed or self.is_accepted(part.text, edit.original, edit.suggestion, edit.kind, edit.start):
                continue
            if key not in visible:
                visible[key] = make_row(part, edit, self.layout)
            if candidate := correction_candidate(part, edit):
                candidates.add(candidate)
        self.context = list(visible.values())
        # Keep stable IDs for the current rows and bounded aliases for older UI keys.
        self.issue_registry.publish(self.dismiss_scope(), document, self.context, row_key)
        if candidates:
            tracked = self.tracked.setdefault(document.identity, set())
            tracked.update(match_corrections(document, candidates-tracked, confirmed=False))
            while len(tracked) > 2000:
                tracked.pop()


    def update_progress(self):
        """Merge the status of the model workers."""
        progress = [item for stage in ("spelling", "ollama")
                    if (item := self.model_progress.get(stage))]
        errors = [error for _, _, error in progress if error]
        pending = [message for finished, message, _ in progress if not finished]
        completed = [message for finished, message, _ in progress if finished and message]
        self.ai_complete = not pending and not errors
        self.ai_message = " · ".join(pending + errors) or " · ".join(completed) or "Mô hình đã rà xong"
        self.changed()


    def ai_loop(self, stage):
        """Process scheduled batches and publish results incrementally."""
        spelling = stage == "spelling"
        while True:
            with self.wake:
                if stage not in self.tasks:
                    self.wake.wait()
                    continue
                document, model, cancel, when, missing_only, priority, reviewer = self.tasks[stage]
                if (left := when - monotonic()) > 0:
                    self.wake.wait(left)
                    continue
                del self.tasks[stage]
                local_spelling = spelling and model in SPELL_MODELS and model != "ollama"
                using_vit5 = not spelling and model == VIT5_MODEL
                label = VIT5_LABEL if using_vit5 else SPELL_MODELS[model][0] if local_spelling else "Ollama"
                completion = f"{VIT5_LABEL} đã rà thiếu/thừa từ (chỉ hiện mẫu lỗi chắc chắn, không kiểm định LLM)" if using_vit5 else ""
                self.model_progress[stage] = (False, f"{label} đang xử lý", "")
                self.update_progress()
                use_dictionary, use_layout = self.dictionary_rules, self.layout_check

            # Quy tắc không cần mô hình nên hiện trước và vẫn có khi mô hình lỗi.
            # Rules need no model, so they show first and survive a model failure.
            if not spelling:
                try:
                    found = rule_rows(document, Edit, use_dictionary, use_layout)
                except Exception as exc:
                    log_error("TEXT_RULES_FAILED", exc)
                    found = []
                with self.wake:
                    if cancel.is_set():
                        continue
                    self.model_rows["rules"] = found
                    self.refresh_context(document)
                    self.changed()


            # Publish AI results immediately; layout is asynchronous and snapshot-bound.
            def publish(done, total, rows, reviewed=()):
                with self.wake:
                    if cancel.is_set():
                        return
                    self.model_rows[stage] = list(rows)
                    self.refresh_context(document)
                    # Hiện tên mô hình dự phòng nếu đã chuyển / Show the fallback model once switched.
                    active = getattr(self.corrector, "active", None) if local_spelling else None
                    name = f"{SPELL_MODELS[active][0]} (dự phòng)" if active not in (None, model) else label
                    message = completion if done >= total else f"{name} đang rà {done}/{total}"
                    self.model_progress[stage] = (done >= total, message, "")
                    self.update_progress()
                    # Live layout follows incremental results. File layout waits for both AI stages.
                    if document.word_text is not None or all(p[0] for p in self.model_progress.values()):
                        queue_layout(self, document, cancel, [r for group in self.model_rows.values() for r in group])


            try:
                try:
                    glossary = self.corrections.entries()
                except Exception:
                    glossary = ()
                with self.wake:
                    accepted = tuple(sorted(self.accepted_terms))
                options = {"priority": priority} if priority else {}
                if use_dictionary:
                    options["dictionary"] = True
                if local_spelling:
                    self.spell_scanner.scan(document, model, cancel, publish, glossary, accepted, corrector=self.corrector,
                                            spelling_reviewer=reviewer, **options)
                elif using_vit5:
                    self.scanner.scan(document, VIT5_MODEL, cancel, publish, missing_only=True,
                                      corrector=self.missing_corrector, **options)
                elif spelling:
                    self.spell_scanner.scan(document, model, cancel, publish, glossary, accepted,
                                            spelling_only=True, **options)
                else:
                    try:
                        if missing_only:
                            self.scanner.scan(document, model, cancel, publish, accepted=accepted,
                                              missing_only=True, **options)
                        else:
                            self.scanner.scan(document, model, cancel, publish, glossary, accepted, **options)
                    except OllamaUnavailable:
                        if cancel.is_set():
                            continue
                        label = VIT5_LABEL
                        completion = f"{VIT5_LABEL} đã rà thiếu/thừa từ bằng quy tắc bảo thủ vì Ollama không khả dụng"
                        if not missing_only:
                            completion += ". Rà chính tả bằng Ollama chưa chạy."
                        self.scanner.scan(document, VIT5_MODEL, cancel, publish, missing_only=True,
                                          corrector=self.missing_corrector, **options)
            except Exception as exc:
                with self.wake:
                    if not cancel.is_set():
                        message = f"{label}. {exc}"
                        self.model_progress[stage] = (True, "", message)
                        self.update_progress()
                        if all(p[0] for p in self.model_progress.values()):
                            queue_layout(self, document, cancel, [r for group in self.model_rows.values() for r in group])


    def options(self, values):
        """Apply and persist user settings."""
        with self.wake:
            previous = self.model, self.spell_model, self.missing_model, self.dictionary_rules, self.layout_check
            if values.get("model") in self.models:
                self.model = values["model"]
            spell = values.get("spell_model")
            missing = values.get("missing_model")
            dark_mode = values.get("dark_mode", self.dark_mode)
            settings = {"spell_model": spell if spell in SPELL_MODELS else self.spell_model,
                        "missing_model": missing if missing in ("auto", VIT5_MODEL) else self.missing_model,
                        "dark_mode": dark_mode if isinstance(dark_mode, bool) else self.dark_mode}
            saved = (self.spell_model, self.missing_model, self.dark_mode, self.dictionary_rules, self.layout_check,
                     self.standard)
            for name in ("dictionary_rules", "layout_check"):
                settings[name] = values[name] if isinstance(values.get(name), bool) else getattr(self, name)
            settings["standard"] = values["standard"] if values.get("standard") in PROFILE_IDS else self.standard
            if tuple(settings.values()) != saved:
                self.settings_path.write_text(json.dumps(settings), encoding="utf-8")
                self.spell_model = settings["spell_model"]
                self.missing_model = settings["missing_model"]
                self.dark_mode = settings["dark_mode"]
                self.dictionary_rules = settings["dictionary_rules"]
                self.layout_check = settings["layout_check"]
                self.standard = settings["standard"]
            self.pin = bool(values.get("pin", self.pin))
            if "ocr" in values and bool(values["ocr"]) != self.ocr:
                self.ocr = bool(values["ocr"])
            if previous != (self.model, self.spell_model, self.missing_model,
                            self.dictionary_rules, self.layout_check) and self.mode:
                self.schedule_ai()
            self.changed()


    def refresh_models(self):
        """Refresh installed Ollama models."""
        def read():
            try:
                available = local_models()
                if not available:
                    raise RuntimeError(f"Chưa có mô hình Ollama. Có thể chạy ollama pull {DEFAULT_MODEL}.")
                with self.wake:
                    self.models = available
                    self.model_message = ""
                    if self.model not in available:
                        self.model = available[0]
                        if self.mode:
                            self.schedule_ai()
                    self.changed()
            except Exception as exc:
                with self.wake:
                    self.model_message = str(exc)
                    self.changed()

        Thread(target=read, daemon=True).start()

