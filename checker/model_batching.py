"""Actual-token microbatches and conservative recovery of oversized sentences."""
import re
from checker.runtime_options import options
from language.vietnamese_words import words


def window_spans(text, tokenizer, prefix, limit, grammar=False):
    """Split at genuine clause boundaries; never silently truncate model inputs."""
    def length(value):
        return len(tokenizer.encode(prefix+value, add_special_tokens=True, truncation=False))
    if length(text) <= limit:
        return [(0,len(text))]
    # Grammar needs a complete clause. Spelling can also use lexical boundaries.
    boundaries = {m.end() for m in re.finditer(r'[;:,.!?…]+(?=\s|$)',text)}
    if not grammar:
        boundaries.update(w.end for w in words(text) if w.end == len(text) or text[w.end:w.end+1].isspace())
    boundaries.add(len(text))
    boundaries = sorted(boundaries)
    spans, start = [], 0
    while start < len(text):
        # Binary search assumes approximate monotonicity; every chosen window is rechecked.
        available = [p for p in boundaries if p > start]
        lo,hi,best = 0,len(available)-1,None
        while lo <= hi:
            mid = (lo+hi)//2
            end = available[mid]
            if length(text[start:end]) <= limit:
                best = end
                lo = mid+1
            else:
                hi = mid-1
        if best is None:
            return None
        spans.append((start,best))
        start = best
        while start < len(text) and text[start].isspace():
            start += 1
    return spans


def windowed_generation(generate, tokenizer, texts, prefix, limit, grammar=False):
    """Bucket inputs by actual tokens; keep a sentence unchanged if any window fails."""
    config = options()
    output = list(texts)
    jobs, owners, invalid = [], {}, set()
    counts = {'input_limit':0,'output_limit':0}
    for i,text in enumerate(texts):
        spans = window_spans(text,tokenizer,prefix,limit,grammar)
        if not spans:
            counts['input_limit'] += 1
            invalid.add(i)
            continue
        owners[i] = spans
        for j,(a,b) in enumerate(spans):
            chunk = text[a:b]
            n = len(tokenizer.encode(prefix+chunk,add_special_tokens=True,truncation=False))
            jobs.append((n,i,j,chunk))
    jobs.sort(key=lambda x:x[0])
    results = {}
    group = []
    def flush():
        if not group:
            return
        status = []
        decoded, limits = generate([job[3] for job in group], status)
        for key in counts:
            counts[key] += limits[key]
        for (_,i,j,_),value,valid in zip(group,decoded,status,strict=True):
            results[i,j] = value
            if not valid:
                invalid.add(i)
        group.clear()
    for job in jobs:
        if group and (len(group)>=config.local_batch or job[0]*(len(group)+1)>config.token_budget):
            flush()
        group.append(job)
    flush()
    for i,spans in owners.items():
        if i in invalid:
            continue
        cursor, chunks = 0, []
        for j,(a,b) in enumerate(spans):
            chunks.extend((texts[i][cursor:a],results[i,j]))
            cursor = b
        chunks.append(texts[i][cursor:])
        output[i] = ''.join(chunks)
    return output,counts
