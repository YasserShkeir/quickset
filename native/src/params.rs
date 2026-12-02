//! Read the path and query parameters of a request as Django-Bolt reads them.
//!
//! A Python route gets its parameters from Django-Bolt, which decodes the
//! query string, limits the length of each value and converts the typed
//! values. A native route gets the raw request, so this module does the same
//! steps with the same rules, and answers with the same 422 body. The rules
//! are those of `bolt-core` (`router.rs`, `request_pipeline.rs` and
//! `type_coercion.rs`) at the commit that `Cargo.toml` pins.

use std::borrow::Cow;
use std::collections::HashMap;

use crate::spec::{ParamKind, ParamSource, ParamSpec};

/// A text of at most this length is an `int` whenever it parses as an `i64`.
/// A longer one must also pass the digit limit, as in Django-Bolt.
const SHORT_INT_TEXT: usize = 640;

/// The value of one parameter.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Value {
    Int(i64),
    /// An integer that does not fit an `i64`. Only its sign matters: it is
    /// outside the range of every integer column.
    BigInt {
        negative: bool,
    },
    Str(String),
    Bool(bool),
}

/// A value that Django-Bolt refuses, with the text of its 422 response.
#[derive(Debug, PartialEq, Eq)]
pub struct Refused {
    pub detail: String,
}

/// Decode one query key or value: `+` is a space and `%XX` is a byte. A `%`
/// that starts no escape stays. Bytes that are not UTF-8 become U+FFFD.
pub fn decode_query_component(raw: &str) -> Cow<'_, str> {
    let bytes = raw.as_bytes();
    if !bytes.iter().any(|&byte| byte == b'%' || byte == b'+') {
        return Cow::Borrowed(raw);
    }
    let mut decoded = Vec::with_capacity(bytes.len());
    let mut position = 0;
    while position < bytes.len() {
        match bytes[position] {
            b'+' => {
                decoded.push(b' ');
                position += 1;
            }
            b'%' => match (
                hex_digit(bytes.get(position + 1)),
                hex_digit(bytes.get(position + 2)),
            ) {
                (Some(high), Some(low)) => {
                    decoded.push((high << 4) | low);
                    position += 3;
                }
                _ => {
                    decoded.push(b'%');
                    position += 1;
                }
            },
            byte => {
                decoded.push(byte);
                position += 1;
            }
        }
    }
    match String::from_utf8(decoded) {
        Ok(text) => Cow::Owned(text),
        Err(error) => Cow::Owned(String::from_utf8_lossy(error.as_bytes()).into_owned()),
    }
}

fn hex_digit(byte: Option<&u8>) -> Option<u8> {
    match *byte? {
        digit @ b'0'..=b'9' => Some(digit - b'0'),
        letter @ b'a'..=b'f' => Some(letter - b'a' + 10),
        letter @ b'A'..=b'F' => Some(letter - b'A' + 10),
        _ => None,
    }
}

/// The number of bytes of a raw value after its percent-decoding. The length
/// limit counts these bytes: the decoded text can be longer, because a byte
/// that is not UTF-8 becomes the three bytes of U+FFFD.
fn percent_decoded_len(raw: &[u8]) -> usize {
    let mut escapes = 0;
    let mut position = 0;
    while position < raw.len() {
        if raw[position] == b'%'
            && hex_digit(raw.get(position + 1)).is_some()
            && hex_digit(raw.get(position + 2)).is_some()
        {
            escapes += 1;
            position += 3;
        } else {
            position += 1;
        }
    }
    raw.len() - 2 * escapes
}

/// The last value of each query key, as `QueryDict[key]` gives it: the
/// decoded text, and the number of bytes that the client sent for it.
///
/// A pair with no `=` has an empty value. An empty pair is skipped.
pub fn parse_query(query: &str) -> HashMap<Cow<'_, str>, (Cow<'_, str>, usize)> {
    let mut values = HashMap::new();
    for pair in query.split('&').filter(|pair| !pair.is_empty()) {
        let (key, value) = pair.split_once('=').unwrap_or((pair, ""));
        values.insert(
            decode_query_component(key),
            (
                decode_query_component(value),
                percent_decoded_len(value.as_bytes()),
            ),
        );
    }
    values
}

fn refuse(label: &str, name: &str, message: &str) -> Refused {
    Refused {
        detail: format!("{label} '{name}': {message}"),
    }
}

fn too_long(label: &str, name: &str, sent: usize, max: usize) -> Refused {
    refuse(
        label,
        name,
        &format!("Parameter too long: {sent} bytes (max {max} bytes)"),
    )
}

/// Parse an `int` as Python's `int()` parses ASCII text: an optional sign,
/// then digits. No whitespace, no underscore, no other digits.
fn parse_int(text: &str, max_digits: usize) -> Result<Value, String> {
    let parsed = text.parse::<i64>();
    if let Ok(value) = parsed
        && text.len() <= SHORT_INT_TEXT
    {
        return Ok(Value::Int(value));
    }
    let digits = text.strip_prefix(['+', '-']).unwrap_or(text);
    if digits.is_empty() || !digits.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(format!(
            "Invalid integer '{text}': expected a whole number such as 42 or -7"
        ));
    }
    if digits.len() > max_digits {
        return Err(format!(
            "Invalid integer '{text}': more than {max_digits} digits"
        ));
    }
    Ok(match parsed {
        Ok(value) => Value::Int(value),
        // Each character is a digit, so only an overflow gets here.
        Err(_) => Value::BigInt {
            negative: text.starts_with('-'),
        },
    })
}

fn parse_bool(text: &str) -> Result<Value, String> {
    let is_one_of = |tokens: [&str; 4]| tokens.iter().any(|token| text.eq_ignore_ascii_case(token));
    if is_one_of(["true", "1", "yes", "on"]) {
        Ok(Value::Bool(true))
    } else if is_one_of(["false", "0", "no", "off"]) {
        Ok(Value::Bool(false))
    } else {
        Err(format!(
            "Invalid boolean '{text}': expected true/false/1/0/yes/no/on/off"
        ))
    }
}

fn convert(
    spec: &ParamSpec,
    text: &str,
    label: &str,
    max_int_digits: usize,
) -> Result<Value, Refused> {
    let converted = match spec.kind {
        ParamKind::Str => return Ok(Value::Str(text.to_owned())),
        ParamKind::Int => parse_int(text, max_int_digits),
        ParamKind::Bool => parse_bool(text),
    };
    converted.map_err(|message| refuse(label, &spec.name, &message))
}

/// The limits of Django-Bolt that apply to each value.
pub struct Limits {
    pub max_param_length: usize,
    pub max_int_digits: usize,
}

/// Read every parameter of a route from one request, in the order of `specs`.
///
/// `path_param` gives a path parameter by its name, already percent-decoded
/// by Django-Bolt. `defaults` holds the default of each optional parameter.
pub fn read_params<'r>(
    specs: &[ParamSpec],
    defaults: &[Option<Value>],
    limits: &Limits,
    path_param: impl Fn(&str) -> Option<&'r [u8]>,
    query: &str,
) -> Result<Vec<Value>, Refused> {
    // Django-Bolt checks the path first, then the query. In each, it limits
    // the length of a value before it converts it.
    let mut values: Vec<Option<Value>> = specs.iter().map(|_| None).collect();
    for (slot, spec) in values.iter_mut().zip(specs) {
        if spec.source != ParamSource::Path {
            continue;
        }
        if let Some(raw) = path_param(&spec.name) {
            let text = String::from_utf8_lossy(raw);
            if text.len() > limits.max_param_length {
                return Err(too_long(
                    "Path parameter",
                    &spec.name,
                    text.len(),
                    limits.max_param_length,
                ));
            }
            *slot = Some(convert(
                spec,
                &text,
                "Path parameter",
                limits.max_int_digits,
            )?);
        }
    }

    // The length limit applies to every query value, also to one that the
    // route does not declare.
    let sent = parse_query(query);
    for (name, (text, sent_len)) in &sent {
        if text.len() > limits.max_param_length && *sent_len > limits.max_param_length {
            return Err(too_long(
                "Query parameter",
                name,
                *sent_len,
                limits.max_param_length,
            ));
        }
    }
    for (slot, spec) in values.iter_mut().zip(specs) {
        if spec.source != ParamSource::Query {
            continue;
        }
        if let Some((text, _)) = sent.get(spec.name.as_str()) {
            *slot = Some(convert(
                spec,
                text,
                "Query parameter",
                limits.max_int_digits,
            )?);
        }
    }

    // A value that is missing is found last, by the Python part of Django-Bolt,
    // in the order of the function parameters.
    let mut complete = Vec::with_capacity(specs.len());
    for ((value, spec), default) in values.into_iter().zip(specs).zip(defaults) {
        match value.or_else(|| default.clone()) {
            Some(value) => complete.push(value),
            None => {
                let source = if spec.source == ParamSource::Path {
                    "path"
                } else {
                    "query"
                };
                return Err(Refused {
                    detail: format!("Missing required {source} parameter: {}", spec.name),
                });
            }
        }
    }
    Ok(complete)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn spec(name: &str, kind: ParamKind, source: ParamSource, required: bool) -> ParamSpec {
        ParamSpec {
            name: name.to_owned(),
            kind,
            source,
            required,
            default: None,
        }
    }

    const LIMITS: Limits = Limits {
        max_param_length: 16,
        max_int_digits: 4300,
    };

    fn read(
        specs: &[ParamSpec],
        defaults: &[Option<Value>],
        query: &str,
    ) -> Result<Vec<Value>, Refused> {
        read_params(specs, defaults, &LIMITS, |_| None, query)
    }

    #[test]
    fn a_query_component_decodes_as_a_form_value() {
        assert_eq!(decode_query_component("a+b%20c"), "a b c");
        assert_eq!(decode_query_component("%2B"), "+");
        assert_eq!(decode_query_component("100%"), "100%");
        assert_eq!(decode_query_component("%zz"), "%zz");
        assert_eq!(decode_query_component("%FF"), "\u{fffd}");
        assert_eq!(decode_query_component("%E6%97%A5"), "日");
    }

    #[test]
    fn the_last_value_of_a_key_wins() {
        let parsed = parse_query("a=1&b&&a=2&=x&c=");
        assert_eq!(parsed["a"].0, "2");
        assert_eq!(parsed["b"].0, "");
        assert_eq!(parsed[""].0, "x");
        assert_eq!(parsed["c"].0, "");
        assert_eq!(parsed.len(), 4);
    }

    #[test]
    fn an_int_is_read_as_python_reads_it() {
        assert_eq!(parse_int("42", 4300), Ok(Value::Int(42)));
        assert_eq!(parse_int("+5", 4300), Ok(Value::Int(5)));
        assert_eq!(parse_int("-007", 4300), Ok(Value::Int(-7)));
        assert_eq!(
            parse_int("9223372036854775808", 4300),
            Ok(Value::BigInt { negative: false })
        );
        assert_eq!(
            parse_int("-9223372036854775809", 4300),
            Ok(Value::BigInt { negative: true })
        );
        for text in ["", "+", "abc", "5.0", "1_000", " 5", "5 ", "+-5", "٣"] {
            assert_eq!(
                parse_int(text, 4300),
                Err(format!(
                    "Invalid integer '{text}': expected a whole number such as 42 or -7"
                )),
            );
        }
        // The digit limit applies only to a text that is not a plain 64-bit integer.
        assert_eq!(parse_int("12345", 4), Ok(Value::Int(12345)));
        let long = "9".repeat(25);
        assert_eq!(
            parse_int(&long, 20),
            Err(format!("Invalid integer '{long}': more than 20 digits"))
        );
    }

    #[test]
    fn a_bool_takes_eight_words_in_any_case() {
        for text in ["true", "TRUE", "1", "yes", "On"] {
            assert_eq!(parse_bool(text), Ok(Value::Bool(true)));
        }
        for text in ["false", "0", "NO", "off"] {
            assert_eq!(parse_bool(text), Ok(Value::Bool(false)));
        }
        assert!(parse_bool("").is_err() && parse_bool("t").is_err() && parse_bool("on ").is_err());
    }

    #[test]
    fn a_missing_value_takes_the_default_or_is_refused() {
        let specs = [
            spec("q", ParamKind::Str, ParamSource::Query, true),
            spec("page", ParamKind::Int, ParamSource::Query, false),
        ];
        let defaults = [None, Some(Value::Int(1))];
        assert_eq!(
            read(&specs, &defaults, "q=x"),
            Ok(vec![Value::Str("x".to_owned()), Value::Int(1)])
        );
        assert_eq!(
            read(&specs, &defaults, "page=2"),
            Err(Refused {
                detail: "Missing required query parameter: q".to_owned()
            }),
        );
    }

    #[test]
    fn a_bad_value_is_refused_before_a_missing_one() {
        let specs = [
            spec("q", ParamKind::Str, ParamSource::Query, true),
            spec("page", ParamKind::Int, ParamSource::Query, true),
        ];
        assert_eq!(
            read(&specs, &[None, None], "page=x"),
            Err(Refused {
                detail: "Query parameter 'page': Invalid integer 'x': expected a whole number such as 42 or -7"
                    .to_owned()
            }),
        );
    }

    #[test]
    fn each_value_has_a_length_limit_also_when_the_route_does_not_declare_it() {
        let specs = [spec("q", ParamKind::Str, ParamSource::Query, false)];
        let defaults = [Some(Value::Str(String::new()))];
        assert!(read(&specs, &defaults, "q=0123456789abcdef").is_ok());
        assert_eq!(
            read(&specs, &defaults, "other=0123456789abcdefg"),
            Err(Refused {
                detail: "Query parameter 'other': Parameter too long: 17 bytes (max 16 bytes)"
                    .to_owned()
            }),
        );
        // Sixteen bytes were sent. Their text is longer, because each becomes U+FFFD.
        assert!(
            read(
                &specs,
                &defaults,
                &"q="
                    .chars()
                    .chain("%FF".repeat(16).chars())
                    .collect::<String>()
            )
            .is_ok()
        );
    }

    #[test]
    fn a_path_value_is_converted_with_its_own_label() {
        let specs = [spec("id", ParamKind::Int, ParamSource::Path, true)];
        assert_eq!(
            read_params(&specs, &[None], &LIMITS, |name| (name == "id").then_some(&b"x"[..]), ""),
            Err(Refused {
                detail: "Path parameter 'id': Invalid integer 'x': expected a whole number such as 42 or -7"
                    .to_owned()
            }),
        );
    }
}
