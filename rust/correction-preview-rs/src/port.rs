//! Tạo phần xem trước đề xuất và giữ nguyên cách đánh dấu của Python.

#![forbid(unsafe_code)]

use serde_json::{Value, json};
use std::collections::HashMap;
use std::ops::Range;

fn python_type(value: &Value) -> &str {
    match value {
        Value::Null => "NoneType",
        Value::Bool(_) => "bool",
        Value::Number(number) if number.is_f64() => "float",
        Value::Number(_) => "int",
        Value::String(_) => "str",
        Value::Array(_) => "list",
        Value::Object(_) if value.get("$tuple").is_some() => "tuple",
        Value::Object(_) if value.get("$int").is_some() => "int",
        Value::Object(_) if value.get("$bytes").is_some() => "bytes",
        Value::Object(_) if value.get("$set").is_some() => "set",
        Value::Object(_) if value.get("$utf16").is_some() => "str",
        Value::Object(_) => value
            .get("$object")
            .and_then(Value::as_str)
            .unwrap_or("dict"),
    }
}

fn attr<'a>(value: &'a Value, name: &str) -> Result<&'a Value, String> {
    value
        .get("attrs")
        .filter(|_| value.get("$object").is_some())
        .and_then(|attrs| attrs.get(name))
        .ok_or_else(|| {
            format!(
                "AttributeError: '{}' object has no attribute '{name}'",
                python_type(value)
            )
        })
}

fn string(value: &Value) -> Result<&str, String> {
    value.as_str().ok_or_else(|| {
        format!(
            "TypeError: expected string or bytes-like object, got '{}'",
            python_type(value)
        )
    })
}

fn python_space(ch: char) -> bool {
    ch.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&ch)
}

fn words(text: &str) -> Vec<(Range<usize>, &str)> {
    let mut out = Vec::new();
    let mut start = None;
    for (position, ch) in text.char_indices() {
        if ch.is_alphanumeric() || ch == '_' {
            start.get_or_insert(position);
        } else if let Some(first) = start.take() {
            out.push((first..position, &text[first..position]));
        }
    }
    if let Some(first) = start {
        out.push((first..text.len(), &text[first..]));
    }
    out
}

fn fold(text: &str) -> String {
    if text.is_ascii() {
        return text.to_ascii_lowercase();
    }
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        if let Some(expansion) = casefold_override(ch) {
            out.push_str(expansion);
        } else {
            out.extend(ch.to_lowercase());
        }
    }
    out
}

fn added_spans(original: &str, suggestion: &str) -> Vec<Range<usize>> {
    let folded = fold(original);
    let before = words(&folded);
    let mut index = 0;
    let mut added: Vec<Range<usize>> = Vec::new();
    for (span, token) in words(suggestion) {
        if before
            .get(index)
            .is_some_and(|(_, old)| *old == fold(token))
        {
            index += 1;
        } else if let Some(last) = added.last_mut()
            && suggestion[last.end..span.start].chars().all(python_space)
        {
            last.end = span.end;
        } else {
            added.push(span);
        }
    }
    if index == before.len() {
        added
    } else {
        Vec::new()
    }
}

// SequenceMatcher chọn khớp dài nhất, ưu tiên vị trí sớm trong cả hai dãy.
fn changed_spans(original: &str, suggestion: &str) -> Vec<Range<usize>> {
    let a = words(original);
    let b = words(suggestion);
    if b.is_empty() {
        return Vec::new();
    }
    if a.len() <= 1 && b.len() == 1 {
        return if a.first().is_some_and(|(_, token)| *token == b[0].1) {
            Vec::new()
        } else {
            std::iter::once(b[0].0.clone()).collect()
        };
    }
    let mut positions: HashMap<&str, Vec<usize>> = HashMap::new();
    for (index, (_, word)) in b.iter().enumerate() {
        positions.entry(word).or_default().push(index);
    }
    let mut pending = vec![(0, a.len(), 0, b.len())];
    let mut matches = Vec::new();
    while let Some((a_start, a_end, b_start, b_end)) = pending.pop() {
        let (mut x, mut y, mut size) = (a_start, b_start, 0);
        let mut previous = HashMap::new();
        for (i, (_, word)) in a.iter().enumerate().take(a_end).skip(a_start) {
            let mut current = HashMap::new();
            for &j in positions.get(word).into_iter().flatten() {
                if j < b_start {
                    continue;
                }
                if j >= b_end {
                    break;
                }
                let length = previous.get(&j).copied().unwrap_or(0) + 1;
                current.insert(j + 1, length);
                if length > size {
                    (x, y, size) = (i + 1 - length, j + 1 - length, length);
                }
            }
            previous = current;
        }
        if size > 0 {
            matches.push((x, y, size));
            if a_start < x && b_start < y {
                pending.push((a_start, x, b_start, y));
            }
            if x + size < a_end && y + size < b_end {
                pending.push((x + size, a_end, y + size, b_end));
            }
        }
    }
    matches.sort_unstable();
    matches.push((a.len(), b.len(), 0));
    let mut changed = Vec::new();
    let mut cursor = 0;
    for (_, offset, length) in matches {
        if cursor < offset {
            changed.push(b[cursor].0.start..b[offset - 1].0.end);
        }
        cursor = offset + length;
    }
    changed
}

fn char_byte(text: &str, count: i64) -> usize {
    let index = if count < 0 {
        text.chars()
            .count()
            .saturating_sub(count.unsigned_abs() as usize)
    } else {
        count as usize
    };
    if text.is_ascii() {
        return index.min(text.len());
    }
    text.char_indices()
        .nth(index)
        .map_or(text.len(), |(byte, _)| byte)
}

fn sentence_bounds(text: &str, start: i64, end: i64) -> (usize, usize) {
    let mut source = text.char_indices().peekable();
    let mut left = 0;
    let mut codepoints = 0;
    while let Some((_, ch)) = source.next() {
        codepoints += 1;
        if matches!(ch, '.' | '!' | '?' | '…') {
            while source
                .peek()
                .is_some_and(|&(_, ch)| matches!(ch, '.' | '!' | '?' | '…'))
            {
                source.next();
                codepoints += 1;
            }
            while source
                .peek()
                .is_some_and(|&(_, ch)| matches!(ch, '”' | '’' | '"' | ')' | ']'))
            {
                source.next();
                codepoints += 1;
            }
            if source.peek().is_none_or(|&(_, ch)| python_space(ch)) {
                let boundary = source.peek().map_or(text.len(), |&(index, _)| index);
                if codepoints <= start {
                    left = boundary;
                } else if codepoints >= end {
                    return (left, boundary);
                }
            }
        }
    }
    (left, text.len())
}

fn context<'a>(
    excerpt: &'a Value,
    original: &str,
    start: &Value,
) -> Result<(&'a str, &'a str), String> {
    if start.is_null() {
        let text = excerpt.as_str().ok_or_else(|| {
            format!(
                "AttributeError: '{}' object has no attribute 'count'",
                python_type(excerpt)
            )
        })?;
        let mut found = text.match_indices(original);
        if let Some((position, _)) = found.next()
            && found.next().is_none()
        {
            return Ok(sentence_context(
                text,
                original,
                text[..position].chars().count() as i64,
            ));
        }
        return Ok(("", ""));
    }
    let offset = start
        .as_i64()
        .or_else(|| start.as_bool().map(i64::from))
        .ok_or_else(|| {
            format!(
                "TypeError: unsupported operand type(s) for +: '{}' and 'int'",
                python_type(start)
            )
        })?;
    let text = excerpt.as_str().ok_or_else(|| {
        format!(
            "TypeError: object of type '{}' has no len()",
            python_type(excerpt)
        )
    })?;
    Ok(sentence_context(text, original, offset))
}

fn sentence_context<'a>(text: &'a str, original: &str, offset: i64) -> (&'a str, &'a str) {
    let end = offset.saturating_add(original.chars().count() as i64);
    let (left, right) = sentence_bounds(text, offset, end);
    let start = char_byte(text, offset);
    let stop = char_byte(text, end);
    let prefix = text
        .get(left..start)
        .unwrap_or("")
        .trim_start_matches(python_space);
    let suffix = text.get(stop..right).unwrap_or("");
    (prefix, suffix)
}

fn push_piece(parts: &mut Vec<Value>, text: &str, marked: bool) {
    if !text.is_empty() {
        parts.push(json!({"$tuple": [text, marked]}));
    }
}

/// Tạo câu xem trước, trả về các cặp chữ và trạng thái tô vàng.
pub fn correction_preview(excerpt: Value, edit: Value) -> Result<Value, String> {
    let kind = attr(&edit, "kind")?.as_str().unwrap_or("");
    let original = string(attr(&edit, "original")?)?;
    let suggestion = string(attr(&edit, "suggestion")?)?;
    let (shown, spans) = match kind {
        "thieu_tu" => (suggestion, added_spans(original, suggestion)),
        "thua_tu" => (original, added_spans(suggestion, original)),
        _ => (suggestion, changed_spans(original, suggestion)),
    };
    let mut parts = Vec::new();
    if !spans.is_empty() {
        let (prefix, suffix) = context(&excerpt, original, attr(&edit, "start")?)?;
        push_piece(&mut parts, prefix, false);
        let mut cursor = 0;
        for span in spans {
            push_piece(&mut parts, &shown[cursor..span.start], false);
            push_piece(&mut parts, &shown[span.clone()], true);
            cursor = span.end;
        }
        if suffix.is_empty() {
            push_piece(&mut parts, &shown[cursor..], false);
        } else {
            let tail = [shown.get(cursor..).unwrap_or(""), suffix].concat();
            push_piece(&mut parts, &tail, false);
        }
    }
    Ok(json!({"$tuple": parts}))
}

// Unicode 15.1.0: full case folding overrides lowercase.
fn casefold_override(ch: char) -> Option<&'static str> {
    Some(match ch {
        '\u{b5}' => "\u{3bc}",
        '\u{df}' => "\u{73}\u{73}",
        '\u{149}' => "\u{2bc}\u{6e}",
        '\u{17f}' => "\u{73}",
        '\u{1f0}' => "\u{6a}\u{30c}",
        '\u{345}' => "\u{3b9}",
        '\u{390}' => "\u{3b9}\u{308}\u{301}",
        '\u{3b0}' => "\u{3c5}\u{308}\u{301}",
        '\u{3c2}' => "\u{3c3}",
        '\u{3d0}' => "\u{3b2}",
        '\u{3d1}' => "\u{3b8}",
        '\u{3d5}' => "\u{3c6}",
        '\u{3d6}' => "\u{3c0}",
        '\u{3f0}' => "\u{3ba}",
        '\u{3f1}' => "\u{3c1}",
        '\u{3f5}' => "\u{3b5}",
        '\u{587}' => "\u{565}\u{582}",
        '\u{13a0}' => "\u{13a0}",
        '\u{13a1}' => "\u{13a1}",
        '\u{13a2}' => "\u{13a2}",
        '\u{13a3}' => "\u{13a3}",
        '\u{13a4}' => "\u{13a4}",
        '\u{13a5}' => "\u{13a5}",
        '\u{13a6}' => "\u{13a6}",
        '\u{13a7}' => "\u{13a7}",
        '\u{13a8}' => "\u{13a8}",
        '\u{13a9}' => "\u{13a9}",
        '\u{13aa}' => "\u{13aa}",
        '\u{13ab}' => "\u{13ab}",
        '\u{13ac}' => "\u{13ac}",
        '\u{13ad}' => "\u{13ad}",
        '\u{13ae}' => "\u{13ae}",
        '\u{13af}' => "\u{13af}",
        '\u{13b0}' => "\u{13b0}",
        '\u{13b1}' => "\u{13b1}",
        '\u{13b2}' => "\u{13b2}",
        '\u{13b3}' => "\u{13b3}",
        '\u{13b4}' => "\u{13b4}",
        '\u{13b5}' => "\u{13b5}",
        '\u{13b6}' => "\u{13b6}",
        '\u{13b7}' => "\u{13b7}",
        '\u{13b8}' => "\u{13b8}",
        '\u{13b9}' => "\u{13b9}",
        '\u{13ba}' => "\u{13ba}",
        '\u{13bb}' => "\u{13bb}",
        '\u{13bc}' => "\u{13bc}",
        '\u{13bd}' => "\u{13bd}",
        '\u{13be}' => "\u{13be}",
        '\u{13bf}' => "\u{13bf}",
        '\u{13c0}' => "\u{13c0}",
        '\u{13c1}' => "\u{13c1}",
        '\u{13c2}' => "\u{13c2}",
        '\u{13c3}' => "\u{13c3}",
        '\u{13c4}' => "\u{13c4}",
        '\u{13c5}' => "\u{13c5}",
        '\u{13c6}' => "\u{13c6}",
        '\u{13c7}' => "\u{13c7}",
        '\u{13c8}' => "\u{13c8}",
        '\u{13c9}' => "\u{13c9}",
        '\u{13ca}' => "\u{13ca}",
        '\u{13cb}' => "\u{13cb}",
        '\u{13cc}' => "\u{13cc}",
        '\u{13cd}' => "\u{13cd}",
        '\u{13ce}' => "\u{13ce}",
        '\u{13cf}' => "\u{13cf}",
        '\u{13d0}' => "\u{13d0}",
        '\u{13d1}' => "\u{13d1}",
        '\u{13d2}' => "\u{13d2}",
        '\u{13d3}' => "\u{13d3}",
        '\u{13d4}' => "\u{13d4}",
        '\u{13d5}' => "\u{13d5}",
        '\u{13d6}' => "\u{13d6}",
        '\u{13d7}' => "\u{13d7}",
        '\u{13d8}' => "\u{13d8}",
        '\u{13d9}' => "\u{13d9}",
        '\u{13da}' => "\u{13da}",
        '\u{13db}' => "\u{13db}",
        '\u{13dc}' => "\u{13dc}",
        '\u{13dd}' => "\u{13dd}",
        '\u{13de}' => "\u{13de}",
        '\u{13df}' => "\u{13df}",
        '\u{13e0}' => "\u{13e0}",
        '\u{13e1}' => "\u{13e1}",
        '\u{13e2}' => "\u{13e2}",
        '\u{13e3}' => "\u{13e3}",
        '\u{13e4}' => "\u{13e4}",
        '\u{13e5}' => "\u{13e5}",
        '\u{13e6}' => "\u{13e6}",
        '\u{13e7}' => "\u{13e7}",
        '\u{13e8}' => "\u{13e8}",
        '\u{13e9}' => "\u{13e9}",
        '\u{13ea}' => "\u{13ea}",
        '\u{13eb}' => "\u{13eb}",
        '\u{13ec}' => "\u{13ec}",
        '\u{13ed}' => "\u{13ed}",
        '\u{13ee}' => "\u{13ee}",
        '\u{13ef}' => "\u{13ef}",
        '\u{13f0}' => "\u{13f0}",
        '\u{13f1}' => "\u{13f1}",
        '\u{13f2}' => "\u{13f2}",
        '\u{13f3}' => "\u{13f3}",
        '\u{13f4}' => "\u{13f4}",
        '\u{13f5}' => "\u{13f5}",
        '\u{13f8}' => "\u{13f0}",
        '\u{13f9}' => "\u{13f1}",
        '\u{13fa}' => "\u{13f2}",
        '\u{13fb}' => "\u{13f3}",
        '\u{13fc}' => "\u{13f4}",
        '\u{13fd}' => "\u{13f5}",
        '\u{1c80}' => "\u{432}",
        '\u{1c81}' => "\u{434}",
        '\u{1c82}' => "\u{43e}",
        '\u{1c83}' => "\u{441}",
        '\u{1c84}' => "\u{442}",
        '\u{1c85}' => "\u{442}",
        '\u{1c86}' => "\u{44a}",
        '\u{1c87}' => "\u{463}",
        '\u{1c88}' => "\u{a64b}",
        '\u{1e96}' => "\u{68}\u{331}",
        '\u{1e97}' => "\u{74}\u{308}",
        '\u{1e98}' => "\u{77}\u{30a}",
        '\u{1e99}' => "\u{79}\u{30a}",
        '\u{1e9a}' => "\u{61}\u{2be}",
        '\u{1e9b}' => "\u{1e61}",
        '\u{1e9e}' => "\u{73}\u{73}",
        '\u{1f50}' => "\u{3c5}\u{313}",
        '\u{1f52}' => "\u{3c5}\u{313}\u{300}",
        '\u{1f54}' => "\u{3c5}\u{313}\u{301}",
        '\u{1f56}' => "\u{3c5}\u{313}\u{342}",
        '\u{1f80}' => "\u{1f00}\u{3b9}",
        '\u{1f81}' => "\u{1f01}\u{3b9}",
        '\u{1f82}' => "\u{1f02}\u{3b9}",
        '\u{1f83}' => "\u{1f03}\u{3b9}",
        '\u{1f84}' => "\u{1f04}\u{3b9}",
        '\u{1f85}' => "\u{1f05}\u{3b9}",
        '\u{1f86}' => "\u{1f06}\u{3b9}",
        '\u{1f87}' => "\u{1f07}\u{3b9}",
        '\u{1f88}' => "\u{1f00}\u{3b9}",
        '\u{1f89}' => "\u{1f01}\u{3b9}",
        '\u{1f8a}' => "\u{1f02}\u{3b9}",
        '\u{1f8b}' => "\u{1f03}\u{3b9}",
        '\u{1f8c}' => "\u{1f04}\u{3b9}",
        '\u{1f8d}' => "\u{1f05}\u{3b9}",
        '\u{1f8e}' => "\u{1f06}\u{3b9}",
        '\u{1f8f}' => "\u{1f07}\u{3b9}",
        '\u{1f90}' => "\u{1f20}\u{3b9}",
        '\u{1f91}' => "\u{1f21}\u{3b9}",
        '\u{1f92}' => "\u{1f22}\u{3b9}",
        '\u{1f93}' => "\u{1f23}\u{3b9}",
        '\u{1f94}' => "\u{1f24}\u{3b9}",
        '\u{1f95}' => "\u{1f25}\u{3b9}",
        '\u{1f96}' => "\u{1f26}\u{3b9}",
        '\u{1f97}' => "\u{1f27}\u{3b9}",
        '\u{1f98}' => "\u{1f20}\u{3b9}",
        '\u{1f99}' => "\u{1f21}\u{3b9}",
        '\u{1f9a}' => "\u{1f22}\u{3b9}",
        '\u{1f9b}' => "\u{1f23}\u{3b9}",
        '\u{1f9c}' => "\u{1f24}\u{3b9}",
        '\u{1f9d}' => "\u{1f25}\u{3b9}",
        '\u{1f9e}' => "\u{1f26}\u{3b9}",
        '\u{1f9f}' => "\u{1f27}\u{3b9}",
        '\u{1fa0}' => "\u{1f60}\u{3b9}",
        '\u{1fa1}' => "\u{1f61}\u{3b9}",
        '\u{1fa2}' => "\u{1f62}\u{3b9}",
        '\u{1fa3}' => "\u{1f63}\u{3b9}",
        '\u{1fa4}' => "\u{1f64}\u{3b9}",
        '\u{1fa5}' => "\u{1f65}\u{3b9}",
        '\u{1fa6}' => "\u{1f66}\u{3b9}",
        '\u{1fa7}' => "\u{1f67}\u{3b9}",
        '\u{1fa8}' => "\u{1f60}\u{3b9}",
        '\u{1fa9}' => "\u{1f61}\u{3b9}",
        '\u{1faa}' => "\u{1f62}\u{3b9}",
        '\u{1fab}' => "\u{1f63}\u{3b9}",
        '\u{1fac}' => "\u{1f64}\u{3b9}",
        '\u{1fad}' => "\u{1f65}\u{3b9}",
        '\u{1fae}' => "\u{1f66}\u{3b9}",
        '\u{1faf}' => "\u{1f67}\u{3b9}",
        '\u{1fb2}' => "\u{1f70}\u{3b9}",
        '\u{1fb3}' => "\u{3b1}\u{3b9}",
        '\u{1fb4}' => "\u{3ac}\u{3b9}",
        '\u{1fb6}' => "\u{3b1}\u{342}",
        '\u{1fb7}' => "\u{3b1}\u{342}\u{3b9}",
        '\u{1fbc}' => "\u{3b1}\u{3b9}",
        '\u{1fbe}' => "\u{3b9}",
        '\u{1fc2}' => "\u{1f74}\u{3b9}",
        '\u{1fc3}' => "\u{3b7}\u{3b9}",
        '\u{1fc4}' => "\u{3ae}\u{3b9}",
        '\u{1fc6}' => "\u{3b7}\u{342}",
        '\u{1fc7}' => "\u{3b7}\u{342}\u{3b9}",
        '\u{1fcc}' => "\u{3b7}\u{3b9}",
        '\u{1fd2}' => "\u{3b9}\u{308}\u{300}",
        '\u{1fd3}' => "\u{3b9}\u{308}\u{301}",
        '\u{1fd6}' => "\u{3b9}\u{342}",
        '\u{1fd7}' => "\u{3b9}\u{308}\u{342}",
        '\u{1fe2}' => "\u{3c5}\u{308}\u{300}",
        '\u{1fe3}' => "\u{3c5}\u{308}\u{301}",
        '\u{1fe4}' => "\u{3c1}\u{313}",
        '\u{1fe6}' => "\u{3c5}\u{342}",
        '\u{1fe7}' => "\u{3c5}\u{308}\u{342}",
        '\u{1ff2}' => "\u{1f7c}\u{3b9}",
        '\u{1ff3}' => "\u{3c9}\u{3b9}",
        '\u{1ff4}' => "\u{3ce}\u{3b9}",
        '\u{1ff6}' => "\u{3c9}\u{342}",
        '\u{1ff7}' => "\u{3c9}\u{342}\u{3b9}",
        '\u{1ffc}' => "\u{3c9}\u{3b9}",
        '\u{ab70}' => "\u{13a0}",
        '\u{ab71}' => "\u{13a1}",
        '\u{ab72}' => "\u{13a2}",
        '\u{ab73}' => "\u{13a3}",
        '\u{ab74}' => "\u{13a4}",
        '\u{ab75}' => "\u{13a5}",
        '\u{ab76}' => "\u{13a6}",
        '\u{ab77}' => "\u{13a7}",
        '\u{ab78}' => "\u{13a8}",
        '\u{ab79}' => "\u{13a9}",
        '\u{ab7a}' => "\u{13aa}",
        '\u{ab7b}' => "\u{13ab}",
        '\u{ab7c}' => "\u{13ac}",
        '\u{ab7d}' => "\u{13ad}",
        '\u{ab7e}' => "\u{13ae}",
        '\u{ab7f}' => "\u{13af}",
        '\u{ab80}' => "\u{13b0}",
        '\u{ab81}' => "\u{13b1}",
        '\u{ab82}' => "\u{13b2}",
        '\u{ab83}' => "\u{13b3}",
        '\u{ab84}' => "\u{13b4}",
        '\u{ab85}' => "\u{13b5}",
        '\u{ab86}' => "\u{13b6}",
        '\u{ab87}' => "\u{13b7}",
        '\u{ab88}' => "\u{13b8}",
        '\u{ab89}' => "\u{13b9}",
        '\u{ab8a}' => "\u{13ba}",
        '\u{ab8b}' => "\u{13bb}",
        '\u{ab8c}' => "\u{13bc}",
        '\u{ab8d}' => "\u{13bd}",
        '\u{ab8e}' => "\u{13be}",
        '\u{ab8f}' => "\u{13bf}",
        '\u{ab90}' => "\u{13c0}",
        '\u{ab91}' => "\u{13c1}",
        '\u{ab92}' => "\u{13c2}",
        '\u{ab93}' => "\u{13c3}",
        '\u{ab94}' => "\u{13c4}",
        '\u{ab95}' => "\u{13c5}",
        '\u{ab96}' => "\u{13c6}",
        '\u{ab97}' => "\u{13c7}",
        '\u{ab98}' => "\u{13c8}",
        '\u{ab99}' => "\u{13c9}",
        '\u{ab9a}' => "\u{13ca}",
        '\u{ab9b}' => "\u{13cb}",
        '\u{ab9c}' => "\u{13cc}",
        '\u{ab9d}' => "\u{13cd}",
        '\u{ab9e}' => "\u{13ce}",
        '\u{ab9f}' => "\u{13cf}",
        '\u{aba0}' => "\u{13d0}",
        '\u{aba1}' => "\u{13d1}",
        '\u{aba2}' => "\u{13d2}",
        '\u{aba3}' => "\u{13d3}",
        '\u{aba4}' => "\u{13d4}",
        '\u{aba5}' => "\u{13d5}",
        '\u{aba6}' => "\u{13d6}",
        '\u{aba7}' => "\u{13d7}",
        '\u{aba8}' => "\u{13d8}",
        '\u{aba9}' => "\u{13d9}",
        '\u{abaa}' => "\u{13da}",
        '\u{abab}' => "\u{13db}",
        '\u{abac}' => "\u{13dc}",
        '\u{abad}' => "\u{13dd}",
        '\u{abae}' => "\u{13de}",
        '\u{abaf}' => "\u{13df}",
        '\u{abb0}' => "\u{13e0}",
        '\u{abb1}' => "\u{13e1}",
        '\u{abb2}' => "\u{13e2}",
        '\u{abb3}' => "\u{13e3}",
        '\u{abb4}' => "\u{13e4}",
        '\u{abb5}' => "\u{13e5}",
        '\u{abb6}' => "\u{13e6}",
        '\u{abb7}' => "\u{13e7}",
        '\u{abb8}' => "\u{13e8}",
        '\u{abb9}' => "\u{13e9}",
        '\u{abba}' => "\u{13ea}",
        '\u{abbb}' => "\u{13eb}",
        '\u{abbc}' => "\u{13ec}",
        '\u{abbd}' => "\u{13ed}",
        '\u{abbe}' => "\u{13ee}",
        '\u{abbf}' => "\u{13ef}",
        '\u{fb00}' => "\u{66}\u{66}",
        '\u{fb01}' => "\u{66}\u{69}",
        '\u{fb02}' => "\u{66}\u{6c}",
        '\u{fb03}' => "\u{66}\u{66}\u{69}",
        '\u{fb04}' => "\u{66}\u{66}\u{6c}",
        '\u{fb05}' => "\u{73}\u{74}",
        '\u{fb06}' => "\u{73}\u{74}",
        '\u{fb13}' => "\u{574}\u{576}",
        '\u{fb14}' => "\u{574}\u{565}",
        '\u{fb15}' => "\u{574}\u{56b}",
        '\u{fb16}' => "\u{57e}\u{576}",
        '\u{fb17}' => "\u{574}\u{56d}",
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::{added_spans, changed_spans, correction_preview};
    use serde_json::json;

    #[test]
    fn highlights_the_change_between_sentence_boundaries() {
        let edit = json!({"$object": "Edit", "attrs": {
            "kind": "chinh_ta", "original": "chinh", "suggestion": "chính", "start": 14
        }});
        let value =
            correction_preview(json!("Đã hết.  Việc chinh xong! Tiếp."), edit).expect("preview");
        assert_eq!(
            value,
            json!({"$tuple": [
                {"$tuple": ["Việc ", false]}, {"$tuple": ["chính", true]}, {"$tuple": [" xong!", false]}
            ]})
        );
    }

    #[test]
    fn groups_inserted_words_and_folds_full_unicode() {
        let spans = added_spans("a STRASSE z", "a một hai Straße z");
        assert_eq!(spans.len(), 1);
        assert_eq!(spans.first(), Some(&(2..11)));
        assert!(added_spans("a b", "a c").is_empty());
    }

    #[test]
    fn uses_the_first_match_when_words_repeat() {
        let spans = changed_spans("a b a", "a a b");
        assert_eq!(spans.len(), 1);
        assert_eq!(spans.first(), Some(&(0..1)));
    }
}
