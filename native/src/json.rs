//! Write JSON values exactly as msgspec writes them.
//!
//! Django-Bolt encodes its responses with msgspec. A native route must give
//! the same bytes, so each writer here follows msgspec: which characters it
//! escapes, and how it prints a datetime, a date and a UUID.

/// A value that cannot be written as Python would write it, for example a
/// date after the year 9999. psycopg raises for such a value, and Django-Bolt
/// answers 500.
#[derive(Debug, PartialEq, Eq)]
pub struct OutOfRange;

const HEX: &[u8; 16] = b"0123456789abcdef";

/// For each byte: 0 to copy it, `u` for a `\u00XX` escape, or the letter of a short escape.
const ESCAPE: [u8; 256] = {
    let mut table = [0u8; 256];
    let mut byte = 0;
    while byte < 0x20 {
        table[byte] = b'u';
        byte += 1;
    }
    table[0x08] = b'b';
    table[0x09] = b't';
    table[0x0a] = b'n';
    table[0x0c] = b'f';
    table[0x0d] = b'r';
    table[b'"' as usize] = b'"';
    table[b'\\' as usize] = b'\\';
    table
};

/// Write UTF-8 text as a JSON string. Only `"`, `\` and the control
/// characters below U+0020 are escaped. Other characters are copied.
pub fn write_string(out: &mut Vec<u8>, text: &[u8]) {
    out.push(b'"');
    let mut copied = 0;
    for (position, &byte) in text.iter().enumerate() {
        let escape = ESCAPE[byte as usize];
        if escape == 0 {
            continue;
        }
        out.extend_from_slice(&text[copied..position]);
        if escape == b'u' {
            out.extend_from_slice(b"\\u00");
            out.push(HEX[(byte >> 4) as usize]);
            out.push(HEX[(byte & 0x0f) as usize]);
        } else {
            out.push(b'\\');
            out.push(escape);
        }
        copied = position + 1;
    }
    out.extend_from_slice(&text[copied..]);
    out.push(b'"');
}

pub fn write_int(out: &mut Vec<u8>, value: i64) {
    out.extend_from_slice(itoa::Buffer::new().format(value).as_bytes());
}

pub fn write_bool(out: &mut Vec<u8>, value: bool) {
    out.extend_from_slice(if value { b"true" } else { b"false" });
}

/// Write `value` in decimal, with zeros in front up to `width` digits.
fn write_padded(out: &mut Vec<u8>, value: u32, width: usize) {
    let mut digits = [b'0'; 10];
    let mut rest = value;
    let mut position = digits.len();
    while rest > 0 {
        position -= 1;
        digits[position] = b'0' + (rest % 10) as u8;
        rest /= 10;
    }
    let start = (digits.len() - width).min(position);
    out.extend_from_slice(&digits[start..]);
}

/// PostgreSQL counts days and microseconds from 2000-01-01. Unix counts from 1970-01-01.
const DAYS_FROM_1970_TO_2000: i64 = 10_957;
const MICROS_PER_DAY: i64 = 86_400_000_000;

/// The year, month and day of a count of days since 1970-01-01, in the
/// proleptic Gregorian calendar (Howard Hinnant's `civil_from_days`).
fn civil_from_days(days: i64) -> (i64, u32, u32) {
    let shifted = days + 719_468;
    let era = shifted.div_euclid(146_097);
    let day_of_era = shifted.rem_euclid(146_097);
    let year_of_era =
        (day_of_era - day_of_era / 1_460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let month_index = (5 * day_of_year + 2) / 153;
    let day = (day_of_year - (153 * month_index + 2) / 5 + 1) as u32;
    let month = (if month_index < 10 {
        month_index + 3
    } else {
        month_index - 9
    }) as u32;
    let year = year_of_era + era * 400 + i64::from(month <= 2);
    (year, month, day)
}

/// Write `YYYY-MM-DD`, with no quotes. Python has the years 1 to 9999 only.
fn write_civil_date(out: &mut Vec<u8>, days_since_2000: i64) -> Result<(), OutOfRange> {
    let (year, month, day) = civil_from_days(days_since_2000 + DAYS_FROM_1970_TO_2000);
    if !(1..=9999).contains(&year) {
        return Err(OutOfRange);
    }
    write_padded(out, year as u32, 4);
    out.push(b'-');
    write_padded(out, month, 2);
    out.push(b'-');
    write_padded(out, day, 2);
    Ok(())
}

/// Write a PostgreSQL `date`: days since 2000-01-01.
pub fn write_date(out: &mut Vec<u8>, days_since_2000: i32) -> Result<(), OutOfRange> {
    // The two ends of the range are `infinity` and `-infinity`.
    if days_since_2000 == i32::MAX || days_since_2000 == i32::MIN {
        return Err(OutOfRange);
    }
    out.push(b'"');
    write_civil_date(out, i64::from(days_since_2000))?;
    out.push(b'"');
    Ok(())
}

/// Write a PostgreSQL `timestamptz`: microseconds since 2000-01-01 UTC.
///
/// msgspec writes a UTC datetime as `YYYY-MM-DDTHH:MM:SS`, then `.ffffff`
/// when the microseconds are not zero, then `Z`.
pub fn write_timestamptz(out: &mut Vec<u8>, micros_since_2000: i64) -> Result<(), OutOfRange> {
    if micros_since_2000 == i64::MAX || micros_since_2000 == i64::MIN {
        return Err(OutOfRange);
    }
    let days = micros_since_2000.div_euclid(MICROS_PER_DAY);
    let in_day = micros_since_2000.rem_euclid(MICROS_PER_DAY);
    let seconds = (in_day / 1_000_000) as u32;
    let micros = (in_day % 1_000_000) as u32;

    out.push(b'"');
    write_civil_date(out, days)?;
    out.push(b'T');
    write_padded(out, seconds / 3_600, 2);
    out.push(b':');
    write_padded(out, seconds / 60 % 60, 2);
    out.push(b':');
    write_padded(out, seconds % 60, 2);
    if micros != 0 {
        out.push(b'.');
        write_padded(out, micros, 6);
    }
    out.extend_from_slice(b"Z\"");
    Ok(())
}

/// Write a UUID as `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`, in lower case.
pub fn write_uuid(out: &mut Vec<u8>, bytes: &[u8; 16]) {
    out.push(b'"');
    for (position, &byte) in bytes.iter().enumerate() {
        if matches!(position, 4 | 6 | 8 | 10) {
            out.push(b'-');
        }
        out.push(HEX[(byte >> 4) as usize]);
        out.push(HEX[(byte & 0x0f) as usize]);
    }
    out.push(b'"');
}

#[cfg(test)]
mod tests {
    use super::*;

    fn string(text: &str) -> String {
        let mut out = Vec::new();
        write_string(&mut out, text.as_bytes());
        String::from_utf8(out).unwrap()
    }

    fn timestamp(micros: i64) -> Result<String, OutOfRange> {
        let mut out = Vec::new();
        write_timestamptz(&mut out, micros)?;
        Ok(String::from_utf8(out).unwrap())
    }

    fn date(days: i32) -> Result<String, OutOfRange> {
        let mut out = Vec::new();
        write_date(&mut out, days)?;
        Ok(String::from_utf8(out).unwrap())
    }

    #[test]
    fn a_string_escapes_what_msgspec_escapes() {
        assert_eq!(string("plain"), r#""plain""#);
        assert_eq!(string("a\"b\\c"), r#""a\"b\\c""#);
        assert_eq!(string("\u{8}\t\n\u{c}\r"), r#""\b\t\n\f\r""#);
        assert_eq!(
            string("\u{0}\u{1}\u{b}\u{1f}"),
            r#""\u0000\u0001\u000b\u001f""#
        );
        // These are copied: the slash, DEL, and each character that is not ASCII.
        assert_eq!(string("/\u{7f}é\u{2028}😀"), "\"/\u{7f}é\u{2028}😀\"");
    }

    #[test]
    fn a_timestamp_has_six_digits_of_microseconds_or_none() {
        assert_eq!(timestamp(0).unwrap(), r#""2000-01-01T00:00:00Z""#);
        assert_eq!(timestamp(1).unwrap(), r#""2000-01-01T00:00:00.000001Z""#);
        assert_eq!(
            timestamp(120_000).unwrap(),
            r#""2000-01-01T00:00:00.120000Z""#
        );
        assert_eq!(timestamp(-1).unwrap(), r#""1999-12-31T23:59:59.999999Z""#);
        assert_eq!(
            timestamp(849_522_600_000_000).unwrap(),
            r#""2026-12-02T10:30:00Z""#
        );
    }

    #[test]
    fn a_timestamp_outside_the_years_of_python_is_an_error() {
        // 0001-01-01T00:00:00Z and 9999-12-31T23:59:59.999999Z
        assert_eq!(
            timestamp(-63_082_281_600_000_000).unwrap(),
            r#""0001-01-01T00:00:00Z""#
        );
        assert_eq!(
            timestamp(252_455_615_999_999_999).unwrap(),
            r#""9999-12-31T23:59:59.999999Z""#
        );
        assert_eq!(timestamp(-63_082_281_600_000_001), Err(OutOfRange));
        assert_eq!(timestamp(252_455_616_000_000_000), Err(OutOfRange));
        assert_eq!(timestamp(i64::MAX), Err(OutOfRange));
        assert_eq!(timestamp(i64::MIN), Err(OutOfRange));
    }

    #[test]
    fn a_date_pads_its_year() {
        assert_eq!(date(0).unwrap(), r#""2000-01-01""#);
        assert_eq!(date(59).unwrap(), r#""2000-02-29""#);
        assert_eq!(date(-730_119).unwrap(), r#""0001-01-01""#);
        assert_eq!(date(2_921_939).unwrap(), r#""9999-12-31""#);
        assert_eq!(date(-730_120), Err(OutOfRange));
        assert_eq!(date(2_921_940), Err(OutOfRange));
        assert_eq!(date(i32::MAX), Err(OutOfRange));
    }

    #[test]
    fn a_uuid_is_lower_case_with_hyphens() {
        let mut out = Vec::new();
        write_uuid(
            &mut out,
            &[
                0xAB, 0xCD, 0xEF, 0xAB, 0xCD, 0xEF, 0xAB, 0xCD, 0xEF, 0xAB, 0xCD, 0xEF, 0xAB, 0xCD,
                0xEF, 0xAB,
            ],
        );
        assert_eq!(out, br#""abcdefab-cdef-abcd-efab-cdefabcdefab""#);
    }

    #[test]
    fn an_int_and_a_bool() {
        let mut out = Vec::new();
        write_int(&mut out, i64::MIN);
        out.push(b' ');
        write_bool(&mut out, true);
        assert_eq!(out, b"-9223372036854775808 true");
    }
}
