"""Incremental model scanning and bounded producer-consumer processing."""
from collections import OrderedDict, defaultdict
from dataclasses import replace
from functools import partial
import re
from time import monotonic
from language.grammar_checks import POLICY_VERSION, LOG, context_hints
from word_com.word_mapping import verified_offset
from language.text_rules import dictionary_edits
from language.language_quality import canonical_grammar, edit_identity, rule_candidates, review_window
from checker.scan_pipeline import batches, prefetch, ScanStats
from checker.runtime_options import options
from ai.llamacpp import is_llamacpp

class Scanner:
    def __init__(self):
        self.cache = OrderedDict()
        self.sentences = OrderedDict()
        self.review_cache = OrderedDict()
        self.spell_review_cache = OrderedDict()
        self.previous_snapshot = None
        self.last_sentence_complete = True

    def correct_sentences(self, corrector, model, sentences, cancelled):
        """Reuse exact model inputs, but never cache skipped generations."""
        self.last_sentence_complete = True
        results = {}
        unique = dict.fromkeys(sentences)
        for sentence in unique:
            key = model, sentence
            if key in self.sentences:
                self.sentences.move_to_end(key)
                results[sentence] = self.sentences[key]
        pending = [sentence for sentence in unique if sentence not in results]
        if pending and options().prefilter and model != "vit5":
            # Lọc trước: câu không có âm tiết đáng ngờ giữ nguyên / Prefilter: clean sentences stay unchanged.
            from language.syllables import suspicious
            results.update((sentence, sentence) for sentence in pending if not suspicious(sentence))
            pending = [sentence for sentence in pending if sentence not in results]
        if pending:
            corrected = corrector.correct(model, pending, cancelled)
            if corrected is None:
                return None
            if len(corrected) != len(pending):
                raise RuntimeError("Mô hình trả về sai số lượng câu.")
            limits = getattr(corrector, "last_limits", {})
            self.last_sentence_complete = not isinstance(limits, dict) or not any(limits.values())
            for sentence, text in zip(pending, corrected, strict=True):
                results[sentence] = text
                if self.last_sentence_complete:
                    self.sentences[model, sentence] = text
                    if len(self.sentences) > 1200:
                        self.sentences.popitem(last=False)
        return [results[sentence] for sentence in sentences]

    def scan(self, document, model, cancelled, publish, glossary=(), accepted=(), *,
             missing_only=False, spelling_only=False, corrector=None, priority=(), spelling_reviewer=None, dictionary=False):
        """Review batches and cache validated model edits."""
        from checker import engine as E
        if cancelled.is_set():
            return
        if corrector is None:
            E.check_model(model)
            if not missing_only:
                spelling_reviewer = model
        reviewer_checked = corrector is None
        reviewer_failed = False
        parts = list(E.segments(document.parts))
        texts = dict.fromkeys(part.text for part in parts)
        patterns = [(re.compile(r"(?<!\w)" + re.escape(old) + r"(?!\w)", re.I), (old, new))
                    for old, new in glossary if old not in accepted]
        hints = {text: tuple(pair for pattern, pair in patterns if pattern.search(text))[:12]
                 for text in texts}
        protected = [(re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)"), term) for term in accepted]
        keep = {text: tuple(term for pattern, term in protected if pattern.search(text))[:24] for text in texts}
        parent_parts = {(p.filepath, p.location, p.paragraph): p for p in document.parts}
        parents = {key: part.text for key, part in parent_parts.items()}
        contexts = context_hints(parts, parents)
        parent_sets = defaultdict(set)
        for part in parts:
            parent_sets[part.text].add(parents[(part.filepath, part.location, part.paragraph)])
        keys = {text: (POLICY_VERSION, options().strict_spelling, model, missing_only, spelling_only, spelling_reviewer, dictionary, text, hints[text], keep[text], contexts[text],
                       tuple(sorted(parent_sets[text])))
                for text in texts}
        results = {text: self.cache[key] for text, key in keys.items() if key in self.cache}
        pending = [text for text in texts if text not in results]
        pending.sort(key=lambda text: text not in priority)
        total = len(pending)

        # Reuse semantic decisions only across changed snapshots of the same source.
        previous = self.previous_snapshot
        incremental = previous is not None and previous.identity == document.identity and previous != document
        decisions, review_state = {}, {}
        grammar_model = model if corrector is None else spelling_reviewer
        config = options()
        stats = ScanStats(model, len(texts), len(results))
        occurrences_by_text = defaultdict(list)
        for part in parts:
            occurrences_by_text[part.text].append(part)
        visible_by_part = defaultdict(list)
        consumed = set()

        seen_effects = set()

        def report(processed):
            # Validate new occurrences only; keep accumulated output in source order.
            nonlocal reviewer_checked, reviewer_failed
            pending_review, candidates, spell_pending = {}, [], []
            for text in results:
                if text in consumed:
                    continue
                consumed.add(text)
                for part in occurrences_by_text[text]:
                    parent_id = (part.filepath, part.location, part.paragraph)
                    parent = parents[parent_id]
                    if parent[part.offset:part.offset+len(part.text)] != part.text:
                        continue
                    for edit in results[text]:
                        absolute = replace(edit, start=part.offset+edit.start)
                        if verified_offset(parent, absolute.original, absolute.start) is None:
                            continue
                        effect = (parent_id, edit_identity(absolute))
                        if effect in seen_effects:
                            continue
                        if edit.kind == "chinh_ta":
                            # Validate and review each occurrence against its actual paragraph.
                            if not E.spelling_context_allows(parent, absolute.start, absolute.original, absolute.suggestion):
                                continue
                            seen_effects.add(effect)
                            if not E.spelling_needs_review(parent,absolute):
                                visible_by_part[part].append((part,replace(edit,evidence="structural")))
                            else:
                                key = (POLICY_VERSION,spelling_reviewer,parent,edit_identity(absolute))
                                spell_pending.append((part,edit,parent,absolute,key))
                            continue
                        absolute = canonical_grammar(parent, absolute)
                        if absolute is None:
                            continue
                        seen_effects.add(effect)
                        # Display and navigate using the real parent, not a clipped segment.
                        key = (POLICY_VERSION, grammar_model, parent, edit_identity(absolute))
                        if key not in decisions:
                            if incremental and key in self.review_cache:
                                decisions[key] = self.review_cache[key]
                                stats.reused += 1
                            else:
                                pending_review[key] = (parent, absolute)
                        candidates.append((part, parent_parts[parent_id], absolute, key))
            # Review spelling on whole paragraphs; cache only actual model verdicts.
            unresolved = {}
            for _,_,parent,absolute,key in spell_pending:
                if key not in self.spell_review_cache:
                    unresolved[key] = (parent,absolute)
            eligible = {key:window for key,value in unresolved.items() if (window:=review_window(*value)) is not None}
            if eligible and spelling_reviewer and not reviewer_failed and not cancelled.is_set():
                started = monotonic()
                try:
                    if not reviewer_checked:
                        E.check_model(spelling_reviewer)
                        reviewer_checked = True
                    keys_for_spell = list(eligible)
                    # Bound each request's context; one long paragraph cannot crowd out others.
                    batch = []
                    size = 0
                    def verify_group(group):
                        if not group or cancelled.is_set():
                            return
                        texts = [eligible[key][0] for key in group]
                        edits = [(eligible[key][1],) for key in group]
                        checked = E.review_spelling(spelling_reviewer,texts,edits)
                        if cancelled.is_set():
                            return
                        for key,result in zip(group,checked,strict=True):
                            self.spell_review_cache[key] = (bool(result), "semantic_window" if len(eligible[key][0]) < len(key[2]) else "semantic")
                            self.spell_review_cache.move_to_end(key)
                            if len(self.spell_review_cache)>3000:
                                self.spell_review_cache.popitem(last=False)
                        stats.reviewed += len(group)
                    for key in keys_for_spell:
                        cost = len(eligible[key][0])*3+200
                        if batch and (len(batch)>=8 or size+cost>4800):
                            verify_group(batch)
                            batch,size = [],0
                        batch.append(key)
                        size += cost
                    verify_group(batch)
                except (RuntimeError,KeyError,TypeError,ValueError):
                    reviewer_failed = True
                    LOG.warning("SPELL_REVIEW_UNAVAILABLE model=%s",spelling_reviewer)
                stats.review_seconds += monotonic()-started
            for part,edit,parent,absolute,key in spell_pending:
                if key in self.spell_review_cache:
                    accepted_decision,evidence = self.spell_review_cache[key]
                    if accepted_decision:
                        visible_by_part[part].append((part,replace(edit,evidence=evidence)))
                elif not config.strict_spelling:
                    visible_by_part[part].append((part,replace(edit,evidence="unverified")))
            if pending_review and not cancelled.is_set():
                started = monotonic()
                review_keys = list(pending_review)
                allowed = E.review_candidates(E.request_ollama, grammar_model,
                                            list(pending_review.values()), cancelled, review_state)
                stats.review_seconds += monotonic()-started
                stats.reviewed += len(review_keys)
                verified = review_state.get("verified", set())
                for i, key in enumerate(review_keys):
                    tier = ("semantic_window" if i in review_state.get("windowed",set()) else "semantic") if i in verified else "rule"
                    decisions[key] = (i in allowed,tier)
                    # Never persist rule fallback or incomplete review decisions.
                    if i in verified and not cancelled.is_set():
                        self.review_cache[key] = decisions[key]
                        self.review_cache.move_to_end(key)
                        if len(self.review_cache) > 3000:
                            self.review_cache.popitem(last=False)
            for segment, parent_part, edit, key in candidates:
                accepted_decision, evidence = decisions.get(key, (False, ""))
                if accepted_decision:
                    visible_by_part[segment].append((parent_part, replace(edit, evidence=evidence)))
            if not cancelled.is_set():
                visible = [row for part in parts for row in visible_by_part.get(part, ())]
                publish(processed, total, visible, results.keys())

        def detect(batch):
            started = monotonic()
            if corrector:
                groups = [list(E.sentence_spans(text)) for text in batch]
                if missing_only:
                    groups = [[(start, sentence) for start, sentence in group if E.vit5_sentence(sentence)]
                              for group in groups]
                sentences = [sentence for group in groups for _, sentence in group]
                if model == E.BARTPHO_MODEL:
                    sentences = [E.bartpho_tone(text.translate(E.BARTPHO_PUNCTUATION)) for text in sentences]
                corrected = self.correct_sentences(corrector, model, sentences, cancelled)
                if corrected is None:
                    return
                outputs = iter(corrected)
                extract = partial(E.missing_edits, expand=False) if missing_only else partial(E.spelling_edits, bartpho=model == E.BARTPHO_MODEL)
                scanned = [tuple(edit for start, sentence in group
                                 for edit in extract(sentence, next(outputs), start)) for group in groups]
            elif missing_only:
                scanned = E.scan_batch(model, batch, hints, keep, missing_only=True, contexts=contexts, expand=False)
            elif spelling_only:
                scanned = E.scan_batch(model, batch, hints, keep, spelling_only=True, contexts=contexts, expand=False)
            else:
                scanned = E.scan_batch(model, batch, hints, keep, contexts=contexts, expand=False)
            if not spelling_only and (missing_only or corrector is None):
                scanned = [tuple(edits)+tuple(rule_candidates(text, E.Edit)) for text, edits in zip(batch, scanned, strict=True)]
            if dictionary and not missing_only:
                # Cặp dễ nhầm đi qua cùng bước kiểm định với mô hình; vùng mô hình đã sửa thì nhường mô hình.
                # Ambiguous pairs share the model's review step and yield wherever the model already proposed an edit.
                scanned = [tuple(edits)+tuple(
                    pair for pair in dictionary_edits(text, E.Edit, "context")
                    if not any(edit.start < pair.start+len(pair.original) and pair.start < edit.start+len(edit.original)
                               for edit in edits)) for text, edits in zip(batch, scanned, strict=True)]
            stats.detect_seconds += monotonic()-started
            return scanned, (not corrector or self.last_sentence_complete)

        report(0)
        processed = 0
        last_report = None
        # Mỗi tiến trình nhận đủ một lô / Give every worker process one full microbatch.
        count = config.local_batch*config.scan_parallel if corrector else 6
        groups = batches(pending, count, 350*count if corrector else 1350)
        for batch, output in prefetch(groups, detect, cancelled,
                                       enabled=bool(config.prefetch and (config.device == "cpu" if corrector
                                                                         else is_llamacpp(model))),
                                       workers=1 if corrector else 2):
            if cancelled.is_set() or output is None:
                break
            scanned, complete = output
            LOG.info("SCAN_BATCH model=%s segments=%s candidates=%s", model, len(batch), sum(map(len, scanned)))
            for text, edits in zip(batch, scanned, strict=True):
                results[text] = edits
                # Store raw candidates only; review decisions have their own bounded cache.
                if complete:
                    self.cache[keys[text]] = edits
                    self.cache.move_to_end(keys[text])
                    if len(self.cache)>3000:
                        self.cache.popitem(last=False)
            processed += len(batch)
            now = monotonic()
            if not cancelled.is_set() and (processed == total or last_report is None or now - last_report >= 0.2):
                report(processed)
                last_report = monotonic()
        if not cancelled.is_set() and processed == total:
            self.previous_snapshot = document
        stats.finish(cancelled.is_set())
        self.last_stats = stats

