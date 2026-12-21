"""Resolve Word character positions independently of extracted text length."""
from word_com.word_mapping import normalize_with_map, width
from word_com.word_runtime import LOG, log_error


def range_text(rng):
    """Use consistent retrieval settings without changing the Word view."""
    try:
        mode = rng.TextRetrievalMode
        mode.IncludeFieldCodes = False
        mode.IncludeHiddenText = False
    except AttributeError:
        pass  # Lightweight test doubles lack retrieval settings.
    value = rng.Text
    return "" if value is None else str(value)


def normalized(rng):
    return normalize_with_map(range_text(rng))[0]


def content_text(doc):
    return range_text(doc.Content)


def prefix_boundary(doc, start, end, raw, units):
    """Find a real COM boundary by matching the extracted story prefix.

    Word can omit internal characters from Range.Text. Binary search is only
    used after the arithmetic mapping fails; every result is checked exactly.
    """
    wanted = raw.encode('utf-16-le', errors='surrogatepass')[:2*units]
    lo, hi = start, end
    while lo < hi:
        mid = (lo + hi) // 2
        prefix = range_text(doc.Range(start, mid))
        if width(prefix) < units:
            lo = mid + 1
        else:
            hi = mid
    prefix = range_text(doc.Range(start, lo)).encode('utf-16-le', errors='surrogatepass')
    return lo if prefix == wanted else None


def verify_candidate(doc, candidate, start, end, expected, offset, original):
    """Verify the exact occurrence, including its full paragraph context."""
    a, b = int(candidate.Start), int(candidate.End)
    if not start <= a < b <= end:
        return False
    return (normalized(doc.Range(start, a)) == expected[:offset].strip()
            and normalized(candidate) == original
            and normalized(doc.Range(b, end)) == expected[offset+len(original):].strip())


def resolve_com_range(doc, index, target):
    """Fast arithmetic path, then exact story-prefix mapping on demand."""
    paragraph, offset, original, expected = target
    bounds = index.bounds(*target)
    if not bounds:
        LOG.info('RANGE_INVALID_TARGET paragraph=%s offset=%s', paragraph, offset)
        return None
    raw = index.parts[paragraph-1]
    cell = paragraph > 1 and raw.startswith('\x07')
    start = index.starts[paragraph-1]
    end = start + width(raw)
    try:
        base = int(doc.Content.Start)
        # Check the preceding raw story as well: identical paragraphs must not
        # be mistaken for each other when COM offsets drift.
        prefix = range_text(doc.Range(base, start))
        # A part led by '\x07' starts at the cell mark itself, so the prefix
        # Range stops before that mark's '\r'.
        wanted = '\r'.join(index.parts[:paragraph-1]) + ('\r' if paragraph > 1 and not cell else '')
        # Hidden Word positions shorten the visible prefix. Try the missing
        # distance once in Word units, then require the exact prefix as usual.
        drift = 0
        if len(prefix) < len(wanted) and wanted.startswith(prefix):
            missing = wanted[len(prefix):]
            drift = width(missing) - missing.count('\r\x07')
            prefix = range_text(doc.Range(base, start + drift))
        a, b = start + drift, end + drift
        if prefix == wanted and normalized(doc.Range(a, b)) == expected:
            candidate = doc.Range(bounds[0] + drift, bounds[1] + drift)
            if verify_candidate(doc, candidate, a, b, expected, offset, original):
                return candidate
    except Exception as exc:
        log_error('RANGE_FAST_EXCEPTION', exc)
    LOG.info('RANGE_FAST_MISMATCH paragraph=%s offset=%s', paragraph, offset)
    # Use the exact story prefix, not a guessed Paragraphs collection index.
    # This preserves occurrence identity even for identical table cells.
    try:
        content = doc.Content
        base, limit = int(content.Start), int(content.End)
        story = range_text(content)
        if story != '\r'.join(index.parts):
            LOG.info('RANGE_STORY_CHANGED paragraph=%s', paragraph)
            return None
        # prefix_boundary counts Range.Text units, so use text offsets here.
        text_start = index.text_starts[paragraph-1]
        # Word has no boundary between '\r' and '\x07'. Start the context
        # after the complete marker. The other offsets already include it.
        context_start = text_start + 1 if cell else text_start
        units = (context_start, text_start + width(raw),
                 text_start + (bounds[0] - start), text_start + (bounds[1] - start))
        positions = [prefix_boundary(doc, base, limit, story, n) for n in units]
        if any(p is None for p in positions):
            LOG.warning('RANGE_PREFIX_UNRESOLVED paragraph=%s', paragraph)
            return None
        a, b, c, d = positions
        candidate = doc.Range(c, d)
        if normalized(doc.Range(a, b)) == expected and verify_candidate(doc, candidate, a, b, expected, offset, original):
            LOG.info('RANGE_PREFIX_RECOVERED paragraph=%s offset=%s', paragraph, offset)
            return candidate
        LOG.warning('RANGE_CONTEXT_MISMATCH paragraph=%s offset=%s', paragraph, offset)
    except Exception as exc:
        log_error('RANGE_PREFIX_EXCEPTION', exc)
    return None


def range_information(rng, code):
    """Support both generated and dynamic pywin32 indexed properties."""
    try:
        return int(rng.Information(code))
    except (AttributeError, TypeError):
        # Word exposes Information as an indexed property, not always a method.
        import pythoncom
        dispatch = rng._oleobj_
        dispid = dispatch.GetIDsOfNames(0, 'Information')
        return int(dispatch.Invoke(dispid, 0, pythoncom.DISPATCH_PROPERTYGET, True, code))
