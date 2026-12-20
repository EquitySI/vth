//! A panel as one byte string and back, exactly (Spec 06, section 3.5). Internal: the look-ahead
//! check sends each evaluation process its panel this way instead of as Python lists.
//!
//! Layout, little-endian: the 8 bytes `VTPANEL1`, the row count (`u64`), the column count
//! (`u32`), then per column its name (`u32` length and UTF-8), its kind (`u8`), a validity byte
//! per row (0 null, 1 a value) and its values: 8 bytes per row for `datetime` (UTC nanoseconds),
//! floats and integers, a byte per row (0 or 1) for booleans, and for text `rows + 1` offsets
//! (`u64`) followed by the UTF-8 bytes. A null holds zero bytes, the number 0 or `false`. Nothing
//! may follow the last column.
//!
//! A panel whose trading day is not the UTC day (`DataFrame::with_day_offset`, set from a run's
//! profile) starts with `VTPANEL2` instead, followed by its day offset (`i64` nanoseconds, never
//! 0), and then the same layout. A panel on the UTC day is written as `VTPANEL1`, so its bytes
//! are those of a panel with no profile.

use polars::prelude::{Column, DataFrame as PlFrame, NamedFrom, Series as PlSeries};
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use vt_core::error::{VtError, VtResult};
use vt_core::panel::datetime_series;
use vt_core::schema::COL_DATETIME;
use vt_frame::{DataFrame, Values};

use crate::dataframe::PyDataFrame;
use crate::errors::VtPyResult;

const MAGIC: &[u8; 8] = b"VTPANEL1";
const MAGIC_DAY: &[u8; 8] = b"VTPANEL2";
const DAY_NS: i64 = 86_400_000_000_000;
const DATETIME: u8 = 1;
const FLOAT: u8 = 2;
const INT: u8 = 3;
const BOOL: u8 = 4;
const TEXT: u8 = 5;

fn bad(what: &str) -> VtError {
    VtError::data(format!("the panel bytes are not valid: {what}."))
}

/// The bytes of `df` in the layout of this module.
pub fn encode(df: &DataFrame) -> VtResult<Vec<u8>> {
    let rows = df.n_rows();
    let names = df.columns();
    let mut out = Vec::with_capacity(24 + rows * names.len() * 9);
    let offset = df.day_offset_ns();
    if offset == 0 {
        out.extend_from_slice(MAGIC);
    } else {
        out.extend_from_slice(MAGIC_DAY);
        out.extend_from_slice(&offset.to_le_bytes());
    }
    out.extend_from_slice(&(rows as u64).to_le_bytes());
    out.extend_from_slice(
        &u32::try_from(names.len())
            .map_err(|_| bad("too many columns"))?
            .to_le_bytes(),
    );
    for name in &names {
        let values = df.column(name)?.values()?;
        out.extend_from_slice(
            &u32::try_from(name.len())
                .map_err(|_| bad("name too long"))?
                .to_le_bytes(),
        );
        out.extend_from_slice(name.as_bytes());
        match values {
            Values::Datetime(v) => put_fixed(&mut out, DATETIME, &v, |x| x.to_le_bytes()),
            Values::F64(v) => put_fixed(&mut out, FLOAT, &v, |x| x.to_le_bytes()),
            Values::I64(v) => put_fixed(&mut out, INT, &v, |x| x.to_le_bytes()),
            Values::Bool(v) => {
                out.push(BOOL);
                put_validity(&mut out, &v);
                out.extend(v.iter().map(|x| u8::from(x.unwrap_or(false))));
            }
            Values::Str(v) => {
                out.push(TEXT);
                put_validity(&mut out, &v);
                let mut end = 0u64;
                out.extend_from_slice(&end.to_le_bytes());
                for item in &v {
                    end += item.as_ref().map_or(0, |s| s.len() as u64);
                    out.extend_from_slice(&end.to_le_bytes());
                }
                for item in v.iter().flatten() {
                    out.extend_from_slice(item.as_bytes());
                }
            }
        }
    }
    Ok(out)
}

fn put_validity<T>(out: &mut Vec<u8>, values: &[Option<T>]) {
    out.extend(values.iter().map(|x| u8::from(x.is_some())));
}

fn put_fixed<T: Copy + Default>(
    out: &mut Vec<u8>,
    kind: u8,
    values: &[Option<T>],
    bytes: impl Fn(T) -> [u8; 8],
) {
    out.push(kind);
    put_validity(out, values);
    for item in values {
        out.extend_from_slice(&bytes(item.unwrap_or_default()));
    }
}

/// Reads the bytes in order; every read is checked against what is left.
struct Reader<'a> {
    data: &'a [u8],
    at: usize,
}

impl<'a> Reader<'a> {
    fn take(&mut self, size: usize, what: &str) -> VtResult<&'a [u8]> {
        let end = self.at.checked_add(size).ok_or_else(|| bad(what))?;
        let part = self
            .data
            .get(self.at..end)
            .ok_or_else(|| bad(&format!("{what} is cut short")))?;
        self.at = end;
        Ok(part)
    }

    fn u8(&mut self, what: &str) -> VtResult<u8> {
        self.take(1, what)?
            .first()
            .copied()
            .ok_or_else(|| bad(what))
    }

    fn u32(&mut self, what: &str) -> VtResult<u32> {
        let raw = <[u8; 4]>::try_from(self.take(4, what)?).map_err(|_| bad(what))?;
        Ok(u32::from_le_bytes(raw))
    }

    fn u64(&mut self, what: &str) -> VtResult<u64> {
        let raw = <[u8; 8]>::try_from(self.take(8, what)?).map_err(|_| bad(what))?;
        Ok(u64::from_le_bytes(raw))
    }

    fn validity(&mut self, rows: usize, name: &str) -> VtResult<Vec<bool>> {
        let raw = self.take(rows, &format!("the validity of '{name}'"))?;
        raw.iter()
            .map(|b| match b {
                0 => Ok(false),
                1 => Ok(true),
                _ => Err(bad(&format!("a validity byte of '{name}' is not 0 or 1"))),
            })
            .collect()
    }

    fn words(&mut self, rows: usize, name: &str) -> VtResult<Vec<[u8; 8]>> {
        let size = rows.checked_mul(8).ok_or_else(|| bad("the row count"))?;
        let raw = self.take(size, &format!("the values of '{name}'"))?;
        Ok(raw.as_chunks::<8>().0.to_vec())
    }
}

fn with_nulls<T: Default + PartialEq>(
    valid: &[bool],
    values: Vec<T>,
    name: &str,
) -> VtResult<Vec<Option<T>>> {
    valid
        .iter()
        .zip(values)
        .map(|(ok, v)| match (ok, v == T::default()) {
            (true, _) => Ok(Some(v)),
            (false, true) => Ok(None),
            (false, false) => Err(bad(&format!("a null of '{name}' holds a value"))),
        })
        .collect()
}

fn text_column(
    reader: &mut Reader<'_>,
    valid: &[bool],
    name: &str,
) -> VtResult<Vec<Option<String>>> {
    let rows = valid.len();
    let mut offsets = Vec::with_capacity(rows + 1);
    for _ in 0..=rows {
        let at = reader.u64(&format!("the offsets of '{name}'"))?;
        offsets.push(usize::try_from(at).map_err(|_| bad("an offset"))?);
    }
    if offsets.first() != Some(&0) || offsets.windows(2).any(|w| w.first() > w.last()) {
        return Err(bad(&format!(
            "the offsets of '{name}' do not start at 0 and rise"
        )));
    }
    let size = offsets.last().copied().unwrap_or(0);
    let raw = reader.take(size, &format!("the text of '{name}'"))?;
    let mut out = Vec::with_capacity(rows);
    for (ok, span) in valid.iter().zip(offsets.windows(2)) {
        let (start, end) = match span {
            [start, end] => (*start, *end),
            _ => return Err(bad(name)),
        };
        let part = raw.get(start..end).ok_or_else(|| bad(name))?;
        let text = std::str::from_utf8(part).map_err(|_| bad(&format!("'{name}' is not UTF-8")))?;
        if !ok && !text.is_empty() {
            return Err(bad(&format!("a null of '{name}' holds text")));
        }
        out.push(ok.then(|| text.to_owned()));
    }
    Ok(out)
}

/// The panel of `data` (see [`encode`]) with the bar `interval`; every rule of a panel is
/// checked again, so bytes that do not make a valid, sorted panel are an error.
pub fn decode(data: &[u8], interval: &str) -> VtResult<DataFrame> {
    let mut reader = Reader { data, at: 0 };
    let offset = match reader.take(MAGIC.len(), "the header")? {
        magic if magic == MAGIC => 0,
        magic if magic == MAGIC_DAY => day_offset(&mut reader)?,
        _ => return Err(bad("the header is not VTPANEL1 or VTPANEL2")),
    };
    let rows = usize::try_from(reader.u64("the row count")?).map_err(|_| bad("the row count"))?;
    if rows > data.len() {
        return Err(bad("the row count is larger than the bytes"));
    }
    let count = reader.u32("the column count")?;
    let mut columns: Vec<Column> = Vec::new();
    let mut seen: Vec<String> = Vec::new();
    for _ in 0..count {
        let length = reader.u32("a column name")? as usize;
        let raw = reader.take(length, "a column name")?;
        let name = std::str::from_utf8(raw)
            .map_err(|_| bad("a column name is not UTF-8"))?
            .to_owned();
        if seen.contains(&name) {
            return Err(bad(&format!("column '{name}' comes twice")));
        }
        let kind = reader.u8("a column kind")?;
        let valid = reader.validity(rows, &name)?;
        let series = match kind {
            DATETIME => {
                if name != COL_DATETIME || valid.contains(&false) {
                    return Err(bad(
                        "only 'datetime' is a datetime column, and it has no null",
                    ));
                }
                let ns = reader
                    .words(rows, &name)?
                    .into_iter()
                    .map(i64::from_le_bytes)
                    .collect();
                datetime_series(&name, ns)?
            }
            FLOAT => {
                let bits: Vec<u64> = reader
                    .words(rows, &name)?
                    .into_iter()
                    .map(u64::from_le_bytes)
                    .collect();
                let checked = with_nulls(&valid, bits, &name)?;
                let values: Vec<Option<f64>> =
                    checked.into_iter().map(|b| b.map(f64::from_bits)).collect();
                PlSeries::new(name.as_str().into(), values)
            }
            INT => {
                let values = reader
                    .words(rows, &name)?
                    .into_iter()
                    .map(i64::from_le_bytes)
                    .collect();
                PlSeries::new(name.as_str().into(), with_nulls(&valid, values, &name)?)
            }
            BOOL => {
                let raw = reader.take(rows, &format!("the values of '{name}'"))?;
                let values = raw
                    .iter()
                    .map(|b| match b {
                        0 => Ok(false),
                        1 => Ok(true),
                        _ => Err(bad(&format!("a boolean of '{name}' is not 0 or 1"))),
                    })
                    .collect::<VtResult<Vec<bool>>>()?;
                PlSeries::new(name.as_str().into(), with_nulls(&valid, values, &name)?)
            }
            TEXT => PlSeries::new(
                name.as_str().into(),
                text_column(&mut reader, &valid, &name)?,
            ),
            _ => return Err(bad(&format!("column '{name}' has an unknown kind {kind}"))),
        };
        seen.push(name);
        columns.push(series.into());
    }
    if reader.at != data.len() {
        return Err(bad("bytes follow the last column"));
    }
    let frame = PlFrame::new(rows, columns).map_err(|e| bad(&e.to_string()))?;
    let df = DataFrame::new(frame, Some(interval))?;
    if offset == 0 {
        return Ok(df);
    }
    df.with_day_offset(offset)
}

/// The day offset after `VTPANEL2`: not 0 (that panel is written as `VTPANEL1`) and less than
/// one day either way.
fn day_offset(reader: &mut Reader<'_>) -> VtResult<i64> {
    let raw = <[u8; 8]>::try_from(reader.take(8, "the day offset")?)
        .map_err(|_| bad("the day offset"))?;
    let offset = i64::from_le_bytes(raw);
    if offset == 0 || offset.unsigned_abs() >= DAY_NS.unsigned_abs() {
        return Err(bad(&format!(
            "the day offset {offset} ns is 0 or a whole day or more"
        )));
    }
    Ok(offset)
}

/// The bytes of a panel (see the module). Internal: for the look-ahead check.
#[pyfunction]
pub fn _panel_to_bytes<'py>(
    py: Python<'py>,
    df: PyRef<'py, PyDataFrame>,
) -> VtPyResult<Bound<'py, PyBytes>> {
    let frame = df.0.clone();
    let data = py.detach(move || encode(&frame))?;
    Ok(PyBytes::new(py, &data))
}

/// The panel of bytes made by `_panel_to_bytes`, with the bar `interval`. Internal: for the
/// look-ahead check.
#[pyfunction]
pub fn _panel_from_bytes(py: Python<'_>, data: &[u8], interval: &str) -> VtPyResult<PyDataFrame> {
    let data = data.to_vec();
    let interval = interval.to_owned();
    let df = py.detach(move || decode(&data, &interval))?;
    Ok(PyDataFrame(df))
}
