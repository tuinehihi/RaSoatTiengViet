"""Kiểm tra phần thử nghiệm: âm tiết, llama.cpp, chạy song song, lọc trước.
Tests for the experiments: syllables, llama.cpp adapter, parallel correction, prefilter."""
from threading import Event
from unittest import mock
import os
import unittest

from ai import llamacpp
from ai.spelling import ParallelCorrector
from checker.scanner import Scanner
from language.syllables import suspicious, valid_syllable


class SyllableTests(unittest.TestCase):
    def test_valid_and_invalid(self):
        for word in ("nghiêng", "quyết", "giữa", "gì", "khuya", "người", "thuở", "xoong", "Việt", "ủy"):
            self.assertTrue(valid_syllable(word), word)
        for word in ("ác" + "x", "kan", "ghô", "ngha", "át" + "s", "at", "qan", "nhiêmm"):
            self.assertFalse(valid_syllable(word), word)

    def test_suspicious_skips_numbers_acronyms_foreign(self):
        self.assertFalse(suspicious("Báo cáo năm 2025 của UBND gửi qua email."))
        self.assertTrue(suspicious("Đơn vị hoàn thàng nhiệmm vụ."))
        self.assertFalse(suspicious("Đơn vị hoàn thàng nhiệmm vụ.", extra_valid={"thàng", "nhiệmm"}))


class LlamaCppTests(unittest.TestCase):
    def test_translates_ollama_payload(self):
        server = llamacpp.LlamaServer()
        sent = {}

        def call(path, payload=None, timeout=10):
            sent.update(path=path, payload=payload)
            return {"choices": [{"message": {"content": '{"loi": []}'}, "finish_reason": "length"}]}

        with mock.patch.object(server, "ensure"), mock.patch.object(server, "_call", call):
            answer = server.generate({"model": "llamacpp:x", "system": "S", "prompt": "P", "format": {"type": "object"},
                                      "options": {"temperature": 0, "num_predict": 99}}, 30)
        self.assertEqual(sent["path"], "/v1/chat/completions")
        self.assertEqual(sent["payload"]["max_tokens"], 99)
        self.assertEqual(sent["payload"]["response_format"]["json_schema"]["schema"], {"type": "object"})
        self.assertFalse(sent["payload"]["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(answer, {"response": '{"loi": []}', "done": True, "done_reason": "length"})

    def test_lists_gguf_without_embeddings(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "llama-server.exe").write_bytes(b"")
            for name in ("qwen-4b.gguf", "qwen3-embedding.gguf", "mmproj-x.gguf"):
                (base / name).write_bytes(b"")
            with mock.patch.dict(os.environ, {"RSV_LLAMACPP_SERVER": str(base / "llama-server.exe"),
                                              "RSV_LLAMACPP_MODELS": folder}):
                self.assertEqual(list(llamacpp.model_files()), ["llamacpp:qwen-4b"])


class FakeWorker:
    def __init__(self, *args):
        self.calls, self.last_limits = [], {}

    def correct(self, model, texts, cancelled):
        self.calls.append(list(texts))
        self.last_limits = {"input_limit": 0, "output_limit": 1}
        return [text.upper() for text in texts]

    def release(self):
        pass

    def close(self):
        pass


class ParallelTests(unittest.TestCase):
    def test_splits_and_keeps_order(self):
        with mock.patch("ai.spelling.LocalCorrector", FakeWorker):
            parallel = ParallelCorrector(".", "w", 3)
        texts = [f"câu {index}" for index in range(7)]
        self.assertEqual(parallel.correct("nom", texts, Event()), [text.upper() for text in texts])
        self.assertEqual([len(worker.calls[0]) for worker in parallel.workers], [3, 3, 1])
        self.assertEqual(parallel.last_limits["output_limit"], 3)


class PrefilterTests(unittest.TestCase):
    def test_clean_sentences_skip_the_model(self):
        worker = FakeWorker()
        env = {"RSV_PREFILTER": "1"}
        with mock.patch.dict(os.environ, env):
            result = Scanner().correct_sentences(worker, "nom", ["Đơn vị hoàn thành nhiệm vụ.", "Đơn vị hoàn thànhh."], Event())
        self.assertEqual(result, ["Đơn vị hoàn thành nhiệm vụ.", "ĐƠN VỊ HOÀN THÀNHH."])
        self.assertEqual(worker.calls, [["Đơn vị hoàn thànhh."]])


if __name__ == "__main__":
    unittest.main()
