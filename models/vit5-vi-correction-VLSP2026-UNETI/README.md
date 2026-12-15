---
language: vi
license: mit
base_model: VietAI/vit5-base
tags: [text2text-generation, grammatical-error-correction, vietnamese]
pipeline_tag: text2text-generation
---

# vit5-vi-correction-VLSP2026-UNETI

ViT5-base fine-tune để sửa lỗi câu tiếng Việt (thiếu từ, thừa/sai từ, sai cấu trúc, dấu câu).

## Kết quả trên tập test (442 câu)

| | Không sửa | Model |
|---|---|---|
| Exact match | 0.319 | 0.835 |
| CER | 2.70% | 1.72% |
| WER | 4.20% | 2.05% |
| F0.5 | – | 0.860 |
| Over-correction | – | 4.3% |

## Cách dùng

```python
import unicodedata, re
from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

repo = "TungCan/vit5-vi-correction-VLSP2026-UNETI"
tok = AutoTokenizer.from_pretrained(repo)
model = AutoModelForSeq2SeqLM.from_pretrained(repo).eval()

def normalize_text(s):
    s = unicodedata.normalize("NFC", str(s))
    return re.sub(r"\s+", " ", s).strip()

text = normalize_text("Toyota vẫn giữ giá bán bán và kiểu dáng Camry 2027.")
enc = tok(text, return_tensors="pt", truncation=True, max_length=512)
out = model.generate(**enc, max_new_tokens=int(enc["input_ids"].shape[1] * 1.3) + 10)
print(tok.decode(out[0], skip_special_tokens=True))
```

Chi tiết tiền xử lý: xem `inference_config.json`.
