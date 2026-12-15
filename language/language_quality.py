"""Source-bound linguistic checks and narrow, auditable Vietnamese rules."""
from dataclasses import replace
import re
from language.grammar_checks import changed_spans, validate_grammar, expand_insertion, conservative_accept, MISSING_RULES
from language.vietnamese_words import words, lexical_span

def corrected_text(text, edit):
    return text[:edit.start]+edit.suggestion+text[edit.start+len(edit.original):]


def edit_identity(edit):
    """Compare semantic edit effects, ignoring model rationale and anchor size."""
    old, new = edit.original, edit.suggestion
    if edit.kind in ('thieu_tu','thua_tu'):
        long, short = (new, old) if edit.kind == 'thieu_tu' else (old, new)
        spans = changed_spans(short, long)
        if spans:
            a,b = spans[0]
            # Use the exact character operation, including the adjacent separator.
            for lo,hi in ((a,b),(max(0,a-1),b),(a,min(len(long),b+1))):
                if long[:lo]+long[hi:] == short:
                    return edit.kind, edit.start+lo, '' if edit.kind=='thieu_tu' else long[lo:hi], long[lo:hi] if edit.kind=='thieu_tu' else ''
    # Reduce unchanged common prefix and suffix for spelling anchors.
    lo = 0
    while lo < min(len(old),len(new)) and old[lo] == new[lo]:
        lo += 1
    a,b = len(old),len(new)
    while a>lo and b>lo and old[a-1]==new[b-1]:
        a-=1; b-=1
    return edit.kind, edit.start+lo, old[lo:a], new[lo:b]


def lexical_insertion_allowed(text, edit):
    """Do not insert into an intact known compound (e.g. quản lý)."""
    if edit.kind != 'thieu_tu':
        return True
    _, pos, _, _ = edit_identity(edit)
    return not any(w.start < pos < w.end and ' ' in w.text for w in words(text))


def canonical_grammar(parent, edit):
    """Use full source context even when the original model segment is clipped."""
    if not validate_grammar(parent, edit) or not lexical_insertion_allowed(parent, edit):
        return None
    if edit.kind != 'thieu_tu':
        return edit
    expanded = expand_insertion(parent, edit)
    if expanded is not None:
        return expanded
    # Very long clauses: take a compact span around the actual insertion, not the whole clause.
    _, pos, _, inserted = edit_identity(edit)
    if not inserted:
        return None
    units = words(parent)
    before = [w for w in units if w.end <= pos][-4:]
    after = [w for w in units if w.start >= pos][:4]
    if not before or not after:
        return None
    lo,hi = lexical_span(parent, before[0].start, after[-1].end)
    if not lo <= pos <= hi or hi-lo > 420:
        return None
    candidate = replace(edit, start=lo, original=parent[lo:hi],
                        suggestion=parent[lo:pos]+inserted+parent[pos:hi])
    return candidate if validate_grammar(parent,candidate) and corrected_text(parent,candidate)==corrected_text(parent,edit) else None


def rule_candidates(text, edit_type):
    """Propose high-precision patterns, still subject to source and semantic guards."""
    for pattern, suggestion in MISSING_RULES:
        for match in re.finditer(pattern, text):
            edit = edit_type('thieu_tu',match.group(),suggestion,'Mẫu thiếu từ có quy tắc.',match.start())
            if validate_grammar(text,edit):
                yield edit
    # Limit duplicate blocks; retain punctuation and protected meaning.
    units = list(re.finditer(r'\w+',text))
    for i in range(len(units)):
        for n in range(min(4,(len(units)-i)//2),0,-1):
            group = units[i:i+2*n]
            if [x.group() for x in group[:n]] != [x.group() for x in group[n:]]:
                continue
            if not all(text[a.end():b.start()].isspace() for a,b in zip(group,group[1:])):
                continue
            start,pivot,end = group[0].start(),group[n-1].end(),group[-1].end()
            edit = edit_type('thua_tu',text[start:end],text[start:pivot],'Từ hoặc cụm từ lặp liền kề.',start)
            if validate_grammar(text,edit) and conservative_accept(text,edit):
                yield edit
                break


def resolve_conflicts(rows):
    """Deduplicate exact effects and suppress overlapping incompatible alternatives."""
    by_source = {}
    for part,edit in rows:
        absolute = replace(edit,start=part.offset+edit.start) if edit.start is not None else None
        if absolute is None:
            continue
        key = part.filepath,part.location,part.paragraph
        effect = edit_identity(absolute)
        group = by_source.setdefault(key,{})
        existing = group.get(effect)
        strength = {'semantic':4,'semantic_window':3,'rule':2,'structural':1,'unverified':0,'':0}
        if existing is None or strength.get(edit.evidence,0)>strength.get(existing[1].evidence,0):
            group[effect] = part,edit
    output = []
    for group in by_source.values():
        effects = list(group)
        conflicted = set()
        for i,left in enumerate(effects):
            _,a,old_a,_ = left
            b = a+len(old_a)
            for right in effects[i+1:]:
                _,c,old_c,_ = right
                d = c+len(old_c)
                if max(a,c)<min(b,d) or (a==b and c<=a<=d) or (c==d and a<=c<=b):
                    conflicted.update((left,right))
        output.extend(row for effect,row in group.items() if effect not in conflicted)
    return output


def review_window(text, edit, max_chars=1800):
    """Keep a complete sentence plus nearby sentences for long paragraphs."""
    if len(text) <= max_chars:
        return text,edit
    # Do not cut a grammatical sentence solely to fit a prompt budget.
    boundaries = [0]+[m.end() for m in re.finditer(r'[.!?…]+(?=\s|$)',text)]+[len(text)]
    boundaries = sorted(set(boundaries))
    end = edit.start+len(edit.original)
    left = max(i for i,p in enumerate(boundaries) if p<=edit.start)
    right = next((i for i,p in enumerate(boundaries) if p>=end),len(boundaries)-1)
    if right<=left or boundaries[right]-boundaries[left]>max_chars:
        return None
    # Add one whole adjacent sentence on each side when budget permits.
    if left and boundaries[right]-boundaries[left-1]<=max_chars:
        left -= 1
    if right+1<len(boundaries) and boundaries[right+1]-boundaries[left]<=max_chars:
        right += 1
    lo,hi = boundaries[left],boundaries[right]
    while lo<edit.start and text[lo].isspace():
        lo+=1
    return text[lo:hi],replace(edit,start=edit.start-lo)
