"""Hugging Face pipeline shipped with the released model: model, then keep_source and the phrase rules, line by line.

Copied with phrase_rules.py and phrase_rules.json into the model repo (build/hf_release/...), whose config.json names it
under "custom_pipelines". Users then run:

    from transformers import pipeline
    fix = pipeline(model="protonx-models/protonx-legal-tc-v1.4", trust_remote_code=True)
    fix("Độc lập - Tuyền - Hạnh phúc")                # 'Độc lập - Tự do - Hạnh phúc'
    fix(["dòng 1", "dòng 2"], rules=False)            # model only
"""

from __future__ import annotations

from pathlib import Path

from transformers import Pipeline

from .phrase_rules import PhraseRules, keep_source

PREFIX = "sửa câu: "
MAX_SOURCE_TOKENS = 256


class TextCorrectionPipeline(Pipeline):
    """Corrects each non-empty line on its own (the model was trained on single lines of up to 128 output tokens).

    Arguments when calling: rules (default True) runs keep_source (uppercase names and long numbers the model replaced are
    put back) and the fixed-phrase rules after the model; num_beams (default 4) and max_new_tokens (default 128).
    A string gives a string; a list of strings gives a list."""

    _rules = None

    def phrase_rules(self) -> PhraseRules:
        if self._rules is None:
            source = self.model.config._name_or_path
            path = Path(source) / "phrase_rules.json"
            if not path.exists():
                from huggingface_hub import hf_hub_download
                path = hf_hub_download(source, "phrase_rules.json", revision=getattr(self.model.config, "_commit_hash", None))
            self._rules = PhraseRules(path)
        return self._rules

    def _sanitize_parameters(self, rules=None, num_beams=None, max_new_tokens=None, **kwargs):
        forward = {name: value for name, value in (("num_beams", num_beams), ("max_new_tokens", max_new_tokens)) if value is not None}
        return {}, forward, ({"rules": rules} if rules is not None else {})

    def preprocess(self, line):
        inputs = self.tokenizer(PREFIX + line, return_tensors=self.framework, truncation=True, max_length=MAX_SOURCE_TOKENS)
        return {**inputs, "source": line}

    def _forward(self, inputs, num_beams=4, max_new_tokens=128):
        source = inputs.pop("source")
        ids = self.model.generate(**inputs, num_beams=num_beams, max_new_tokens=max_new_tokens, do_sample=False,
                                  early_stopping=num_beams > 1)
        return {"ids": ids, "source": source}

    def postprocess(self, outputs, rules=True):
        text = self.tokenizer.decode(outputs["ids"][0], skip_special_tokens=True).strip()
        if rules:
            text = self.phrase_rules().apply(keep_source(outputs["source"], text)[0])
        return text

    def __call__(self, inputs, **kwargs):
        single = isinstance(inputs, str)
        texts = [inputs] if single else list(inputs)
        lines = [line.strip() for text in texts for line in text.splitlines() or [""]]
        todo = [line for line in lines if line]
        fixed = iter(super().__call__(todo, **kwargs) if todo else [])
        out, position = [], 0
        for text in texts:
            count = len(text.splitlines() or [""])
            out.append("\n".join(next(fixed) if line else "" for line in lines[position:position + count]))
            position += count
        return out[0] if single else out
