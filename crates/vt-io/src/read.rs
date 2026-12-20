//! Reads one dataset file into a panel (Spec 27, section 11.6).
//!
//! A Parquet file is scanned with the symbol and time cuts pushed into the scan, so the row groups
//! of other symbols and times are not decoded. A CSV file is read whole. Either way the panel has
//! `datetime` (UTC nanoseconds, a time without a zone is UTC), `symbol` (text) and every numeric
//! column of the file as `f64`, in the order of the file; other columns are left out.
//!
//! The file is opened once. A writer replaces a dataset by a rename, so a reader sees the old file
//! or the new one, never parts of both.

use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{Cursor, Read, Seek};
use std::panic::{self, AssertUnwindSafe};
use std::path::Path;

use polars::io::csv::read::CsvReadOptions;
use polars::prelude::{ArrowDataType, *};
use vt_core::error::{VtError, VtResult};
use vt_core::panel::datetime_series;
use vt_frame::DataFrame as PanelFrame;

mod input;
pub use input::{folder_files, read_panel_file, PanelRead, NAIVE_TIMES};

/// The columns every dataset has.
const REQUIRED: [&str; 7] = [
    "datetime", "symbol", "open", "high", "low", "close", "volume",
];

/// Up to this many symbols the scan tests each of them; above it the scan keeps their range and
/// the exact symbols are picked afterwards.
const PUSHED_SYMBOLS: usize = 64;

/// What to read of a dataset.
#[derive(Debug, Clone, Default)]
pub struct DatasetCut {
    /// Keep these symbols; every symbol when empty.
    pub symbols: Vec<String>,
    /// Keep bars that end at or after this time, in UTC nanoseconds.
    pub start: Option<i64>,
    /// Keep bars that end at or before this time, in UTC nanoseconds.
    pub end: Option<i64>,
}

/// The file being read, as errors name it.
struct Named<'a> {
    path: &'a Path,
}

impl Named<'_> {
    fn file(&self) -> String {
        self.path
            .file_name()
            .map_or_else(String::new, |n| n.to_string_lossy().into_owned())
    }

    fn id(&self) -> String {
        self.path
            .file_stem()
            .map_or_else(String::new, |n| n.to_string_lossy().into_owned())
    }

    fn unreadable(&self, why: impl std::fmt::Display) -> VtError {
        VtError::data(format!(
            "cannot read {}: {why}. Check that it is a valid file.",
            self.file()
        ))
    }

    fn open(&self) -> VtResult<File> {
        // checked before the open: opening a pipe would wait for a writer for ever
        let meta = fs::metadata(self.path).map_err(|e| self.unreadable(e))?;
        if !meta.is_file() {
            return Err(self.unreadable("it is not a regular file"));
        }
        File::open(self.path).map_err(|e| self.unreadable(e))
    }
}

/// The dataset file `path` as a panel, cut by symbols and time.
pub fn load_dataset(path: &Path, cut: &DatasetCut, interval: Option<&str>) -> VtResult<PanelFrame> {
    let named = Named { path };
    // the decoders of a damaged file may panic instead of returning an error
    let rows = panic::catch_unwind(AssertUnwindSafe(|| read_rows(&named, cut)))
        .map_err(|_| named.unreadable("it is damaged"))??;
    PanelFrame::normalize(&rows, interval)
}

fn read_rows(named: &Named<'_>, cut: &DatasetCut) -> VtResult<DataFrame> {
    let parquet = named.path.extension().is_some_and(|x| x == "parquet");
    let scan = if parquet {
        scan_parquet(named)?
    } else {
        read_csv(named)?.lazy()
    };
    cut_rows(named, scan, cut)
}

/// Whether the Polars of this build holds an Arrow type.
fn held(dtype: &ArrowDataType) -> bool {
    use ArrowDataType as T;
    match dtype {
        T::UInt8 | T::UInt16 | T::Int128 | T::UInt128 | T::Float16 => false,
        T::Decimal(..) | T::Decimal32(..) | T::Decimal64(..) | T::Decimal256(..) => false,
        T::FixedSizeList(..) => false,
        T::List(field) | T::LargeList(field) | T::Map(field, _) => held(&field.dtype),
        T::Struct(fields) => fields.iter().all(|f| held(&f.dtype)),
        T::Dictionary(_, value, _) => held(value),
        T::Extension(extension) => held(&extension.inner),
        _ => true,
    }
}

/// The detail of an error that says the file may still be read by Python's Polars, which holds
/// more types than this build.
pub(crate) const PYTHON_ONLY: &str = "python_only";

/// Refuses, from the footer, what the scan cannot take. A damaged footer may place a column chunk
/// outside the file, and the scan slices the mapped file by those places without a check. A column
/// of a type this build does not hold is named in the detail [`PYTHON_ONLY`].
fn check_footer(named: &Named<'_>, file: &mut File) -> VtResult<()> {
    let length = file.metadata().map_err(|e| named.unreadable(e))?.len();
    let copy = file.try_clone().map_err(|e| named.unreadable(e))?;
    let mut reader = ParquetReader::new(copy);
    let metadata = reader.get_metadata().map_err(|e| named.unreadable(e))?;
    let outside = metadata
        .row_groups
        .iter()
        .flat_map(|group| group.parquet_columns())
        .any(|chunk| chunk.byte_range().end > length);
    if outside {
        return Err(named.unreadable("it is damaged: a column lies outside the file"));
    }
    let schema = reader.schema().map_err(|e| named.unreadable(e))?;
    if let Some((name, _)) = schema.iter().find(|(_, field)| !held(&field.dtype)) {
        let why = format!(
            "column '{name}' is a u8, u16, 128-bit, half-float, decimal or fixed-size array, \
             which the Rust reader does not hold"
        );
        return Err(named
            .unreadable(why)
            .with_detail(PYTHON_ONLY, name.to_string()));
    }
    file.rewind().map_err(|e| named.unreadable(e))
}

fn scan_parquet(named: &Named<'_>) -> VtResult<LazyFrame> {
    let mut file = named.open()?;
    check_footer(named, &mut file)?;
    let sources = ScanSources::Files(vec![file].into());
    // one open file is one dataset: its folder is not read as partition columns
    let args = ScanArgsParquet {
        hive_options: HiveOptions {
            enabled: Some(false),
            ..HiveOptions::default()
        },
        ..ScanArgsParquet::default()
    };
    LazyFrame::scan_parquet_sources(sources, args).map_err(|e| named.unreadable(e))
}

fn read_csv(named: &Named<'_>) -> VtResult<DataFrame> {
    let mut bytes = Vec::new();
    named
        .open()?
        .read_to_end(&mut bytes)
        .map_err(|e| named.unreadable(e))?;
    CsvReadOptions::default()
        .into_reader_with_file_handle(Cursor::new(bytes))
        .finish()
        // an integer past 64 bits is a 128-bit column to Python's Polars
        .map_err(|e| named.unreadable(e).with_detail(PYTHON_ONLY, "csv"))
}

/// `a OR b OR ...` as a shallow tree, so a long list does not nest deeply.
fn any(mut parts: Vec<Expr>) -> Option<Expr> {
    while parts.len() > 1 {
        let mut next = Vec::with_capacity(parts.len().div_ceil(2));
        let mut rest = parts.into_iter();
        while let Some(first) = rest.next() {
            next.push(match rest.next() {
                Some(second) => first.or(second),
                None => first,
            });
        }
        parts = next;
    }
    parts.pop()
}

/// The part of the symbol cut the scan applies.
fn symbol_predicate(symbols: &[String], dtype: &DataType) -> Option<Expr> {
    let column = if dtype == &DataType::String {
        col("symbol")
    } else {
        col("symbol").cast(DataType::String)
    };
    if symbols.len() <= PUSHED_SYMBOLS {
        let parts = symbols
            .iter()
            .map(|s| column.clone().eq(lit(s.clone())))
            .collect();
        return any(parts);
    }
    let low = symbols.iter().min()?.clone();
    let high = symbols.iter().max()?.clone();
    Some(column.clone().gt_eq(lit(low)).and(column.lt_eq(lit(high))))
}

/// Nanoseconds in one step of a time unit.
fn unit_ns(unit: TimeUnit) -> i64 {
    match unit {
        TimeUnit::Nanoseconds => 1,
        TimeUnit::Microseconds => 1_000,
        TimeUnit::Milliseconds => 1_000_000,
    }
}

/// The time cut of a column the scan can compare as it is stored: a datetime or an integer. A
/// missing time is kept, so that it is reported and not silently dropped.
fn time_predicate(cut: &DatasetCut, dtype: &DataType) -> Option<Expr> {
    if cut.start.is_none() && cut.end.is_none() {
        return None;
    }
    let (column, step, literal_type) = match dtype {
        DataType::Datetime(unit, _) => (col("datetime"), unit_ns(*unit), Some(dtype.clone())),
        DataType::Int64 => (col("datetime"), 1, None),
        other if other.is_integer() => (col("datetime").cast(DataType::Int64), 1, None),
        _ => return None,
    };
    let value = |v: i64| match &literal_type {
        Some(dtype) => lit(v).cast(dtype.clone()),
        None => lit(v),
    };
    let mut keep: Option<Expr> = None;
    if let Some(start) = cut.start {
        // the first stored step at or after the start
        let first = start.div_euclid(step) + i64::from(start.rem_euclid(step) != 0);
        keep = Some(column.clone().gt_eq(value(first)));
    }
    if let Some(end) = cut.end {
        let upto = column.clone().lt_eq(value(end.div_euclid(step)));
        keep = Some(match keep {
            Some(from) => from.and(upto),
            None => upto,
        });
    }
    keep.map(|k| col("datetime").is_null().or(k))
}

fn missing_times() -> VtError {
    VtError::data(
        "column 'datetime' has missing values. Drop or fix those rows; every bar needs a time.",
    )
}

/// The `datetime` column as UTC nanoseconds.
fn utc_ns(named: &Named<'_>, column: &Column) -> VtResult<Vec<i64>> {
    if column.null_count() == column.len() && !column.is_empty() {
        return Err(missing_times());
    }
    let times = match column.dtype() {
        DataType::String => parse_times(named, column)?,
        _ => column.clone(),
    };
    let (physical, step) = match times.dtype() {
        DataType::Datetime(unit, _) => (times.to_physical_repr(), unit_ns(*unit)),
        dtype if dtype.is_integer() => (times.clone(), 1),
        other => {
            return Err(VtError::data(format!(
                "column 'datetime' has type {other:?}. Use a UTC datetime, an ISO string or UTC \
                 nanoseconds."
            )))
        }
    };
    if physical.null_count() > 0 {
        return Err(missing_times());
    }
    let out_of_range =
        || named.unreadable("a time is outside the years 1678 to 2261 that nanoseconds hold");
    let numbers = physical
        .strict_cast(&DataType::Int64)
        .map_err(|_| out_of_range())?;
    let numbers = numbers.i64().map_err(|e| named.unreadable(e))?;
    numbers
        .iter()
        .map(|v| v.and_then(|v| v.checked_mul(step)).ok_or_else(out_of_range))
        .collect()
}

/// Text times (ISO 8601; without an offset they are UTC), by the rules of Polars.
fn parse_times(named: &Named<'_>, column: &Column) -> VtResult<Column> {
    let parsed = DataFrame::new(column.len(), vec![column.clone()])
        .map_err(|e| named.unreadable(e))?
        .lazy()
        .select([col("datetime").str().to_datetime(
            None,
            Some(TimeZone::UTC),
            StrptimeOptions::default(),
            lit("raise"),
        )])
        .collect()
        .map_err(|e| {
            VtError::data(format!(
                "cannot read column 'datetime' as times: {e}. Use a UTC datetime, an ISO string or \
                 UTC nanoseconds."
            ))
        })?;
    parsed
        .column("datetime")
        .cloned()
        .map_err(|e| named.unreadable(e))
}

/// The error of a cut that leaves no bar of the dataset file `path`.
pub(crate) fn no_rows(path: &Path) -> VtError {
    VtError::data(format!(
        "dataset '{}' has no rows for the chosen symbols and period. Widen the range or pick other \
         symbols.",
        Named { path }.id()
    ))
}

/// Applies the cut to a scan and returns the panel columns of the rows that are left.
fn cut_rows(named: &Named<'_>, mut scan: LazyFrame, cut: &DatasetCut) -> VtResult<DataFrame> {
    let schema = scan.collect_schema().map_err(|e| named.unreadable(e))?;
    let missing: Vec<&str> = REQUIRED
        .into_iter()
        .filter(|name| !schema.contains(name))
        .collect();
    if !missing.is_empty() {
        return Err(VtError::data(format!(
            "missing column(s) {}. A panel needs {}.",
            missing.join(", "),
            REQUIRED.join(", ")
        )));
    }

    let mut kept: Vec<Expr> = vec![col("datetime"), col("symbol")];
    for (name, dtype) in schema.iter() {
        let index = name.as_str() == "datetime" || name.as_str() == "symbol";
        if !index && dtype.is_numeric() {
            kept.push(col(name.clone()));
        }
    }

    if let (false, Some(dtype)) = (cut.symbols.is_empty(), schema.get("symbol")) {
        if let Some(wanted) = symbol_predicate(&cut.symbols, dtype) {
            scan = scan.filter(wanted);
        }
    }
    if let Some(wanted) = schema.get("datetime").and_then(|t| time_predicate(cut, t)) {
        scan = scan.filter(wanted);
    }
    let frame = scan
        .select(kept)
        .collect()
        .map_err(|e| named.unreadable(e))?;
    finish(named, frame, cut)
}

/// The types of a panel, and the parts of the cut the scan could not apply.
fn finish(named: &Named<'_>, mut frame: DataFrame, cut: &DatasetCut) -> VtResult<DataFrame> {
    let symbols = frame
        .column("symbol")
        .and_then(|c| c.cast(&DataType::String))
        .map_err(|e| named.unreadable(e))?;
    if cut.symbols.len() > PUSHED_SYMBOLS {
        let wanted: HashSet<&str> = cut.symbols.iter().map(String::as_str).collect();
        let mask: BooleanChunked = symbols
            .str()
            .map_err(|e| named.unreadable(e))?
            .iter()
            .map(|s| s.is_some_and(|s| wanted.contains(s)))
            .collect();
        frame = frame.filter(&mask).map_err(|e| named.unreadable(e))?;
    }
    if frame.height() == 0 {
        return Err(no_rows(named.path));
    }

    let column = frame.column("datetime").map_err(|e| named.unreadable(e))?;
    let times = utc_ns(named, column)?;
    let inside: BooleanChunked = times
        .iter()
        .map(|t| cut.start.is_none_or(|s| *t >= s) && cut.end.is_none_or(|e| *t <= e))
        .collect();

    let mut columns: Vec<Column> = Vec::with_capacity(frame.width());
    columns.push(datetime_series("datetime", times)?.into());
    for column in frame.columns() {
        let name = column.name().as_str();
        if name == "datetime" {
            continue;
        }
        let want = if name == "symbol" {
            DataType::String
        } else {
            DataType::Float64
        };
        columns.push(column.cast(&want).map_err(|e| named.unreadable(e))?);
    }
    let out = DataFrame::new(frame.height(), columns)
        .and_then(|f| f.filter(&inside))
        .map_err(|e| named.unreadable(e))?;
    if out.height() == 0 {
        return Err(no_rows(named.path));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    const HOUR: i64 = 3_600_000_000_000;
    // 2026-11-16 02:00:00 UTC in nanoseconds
    const T0: i64 = 1_794_794_400_000_000_000;

    /// `symbols` × `hours` bars, sorted by `(symbol, datetime)`, with one text column.
    fn bars(symbols: &[&str], hours: i64) -> DataFrame {
        let mut times = Vec::new();
        let mut names = Vec::new();
        let mut close = Vec::new();
        for symbol in symbols {
            for hour in 0..hours {
                times.push(T0 + hour * HOUR);
                names.push((*symbol).to_owned());
                close.push(10.0 + hour as f64);
            }
        }
        let n = times.len();
        DataFrame::new(
            n,
            vec![
                datetime_series("datetime", times).unwrap().into(),
                Column::new("symbol".into(), names),
                Column::new("open".into(), close.clone()),
                Column::new("high".into(), close.clone()),
                Column::new("low".into(), close.clone()),
                Column::new("close".into(), close),
                Column::new("volume".into(), vec![100_i64; n]),
                Column::new("note".into(), vec!["x"; n]),
            ],
        )
        .unwrap()
    }

    fn write(dir: &TempDir, mut frame: DataFrame) -> std::path::PathBuf {
        let path = dir.path().join("majors.parquet");
        let file = File::create(&path).unwrap();
        ParquetWriter::new(file)
            .with_row_group_size(Some(4))
            .finish(&mut frame)
            .unwrap();
        path
    }

    fn rows(panel: &PanelFrame) -> Vec<(String, i64)> {
        let frame = panel.polars();
        let times = frame.column("datetime").unwrap().to_physical_repr();
        frame
            .column("symbol")
            .unwrap()
            .str()
            .unwrap()
            .iter()
            .zip(times.i64().unwrap().iter())
            .map(|(s, t)| (s.unwrap().to_owned(), (t.unwrap() - T0) / HOUR))
            .collect()
    }

    fn cut(symbols: &[&str], start: Option<i64>, end: Option<i64>) -> DatasetCut {
        DatasetCut {
            symbols: symbols.iter().map(|s| (*s).to_owned()).collect(),
            start,
            end,
        }
    }

    fn error(path: &Path, cut: &DatasetCut) -> String {
        load_dataset(path, cut, None).unwrap_err().message
    }

    #[test]
    fn the_whole_file_is_a_panel_of_the_numeric_columns() {
        let dir = TempDir::new().unwrap();
        let path = write(&dir, bars(&["AAA", "BBB"], 3));
        let panel = load_dataset(&path, &DatasetCut::default(), None).unwrap();
        assert_eq!(
            panel.columns(),
            ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        );
        assert_eq!(rows(&panel).len(), 6);
    }

    #[test]
    fn symbols_and_both_ends_of_the_period_cut_the_scan() {
        let dir = TempDir::new().unwrap();
        let path = write(&dir, bars(&["AAA", "BBB", "CCC"], 10));
        // the bounds are inclusive
        let wanted = cut(&["CCC", "AAA"], Some(T0 + 2 * HOUR), Some(T0 + 3 * HOUR));
        let panel = load_dataset(&path, &wanted, None).unwrap();
        let expected = [("AAA", 2), ("AAA", 3), ("CCC", 2), ("CCC", 3)];
        let expected: Vec<(String, i64)> = expected
            .iter()
            .map(|(s, t)| ((*s).to_owned(), *t))
            .collect();
        assert_eq!(rows(&panel), expected);
        // one nanosecond inside the bounds leaves them out
        let tight = cut(&["AAA"], Some(T0 + 2 * HOUR + 1), Some(T0 + 4 * HOUR - 1));
        let panel = load_dataset(&path, &tight, None).unwrap();
        assert_eq!(rows(&panel), [("AAA".to_owned(), 3)]);
    }

    #[test]
    fn more_symbols_than_the_scan_tests_one_by_one_are_still_exact() {
        let dir = TempDir::new().unwrap();
        let path = write(&dir, bars(&["AAA", "BBB", "CCC"], 2));
        let mut many: Vec<String> = (0..200).map(|i| format!("S{i:03}")).collect();
        many.push("AAA".to_owned());
        many.push("CCC".to_owned());
        let wanted = DatasetCut {
            symbols: many,
            ..DatasetCut::default()
        };
        let panel = load_dataset(&path, &wanted, None).unwrap();
        let names: Vec<String> = rows(&panel).into_iter().map(|(s, _)| s).collect();
        assert_eq!(names, ["AAA", "AAA", "CCC", "CCC"]);
    }

    #[test]
    fn times_in_other_units_and_without_a_zone_are_utc() {
        let dir = TempDir::new().unwrap();
        for dtype in [
            DataType::Datetime(TimeUnit::Milliseconds, None),
            DataType::Datetime(TimeUnit::Microseconds, Some(TimeZone::UTC)),
            DataType::Int64,
        ] {
            let mut frame = bars(&["AAA"], 4);
            let ns = frame.column("datetime").unwrap().to_physical_repr();
            let stored = match &dtype {
                DataType::Datetime(unit, _) => (ns / unit_ns(*unit)).cast(&dtype).unwrap(),
                _ => ns,
            };
            frame.with_column(stored).unwrap();
            let path = write(&dir, frame);
            let wanted = cut(&[], Some(T0 + HOUR), Some(T0 + 2 * HOUR));
            let panel = load_dataset(&path, &wanted, None).unwrap();
            let hours: Vec<i64> = rows(&panel).into_iter().map(|(_, t)| t).collect();
            assert_eq!(hours, [1, 2], "{dtype:?}");
        }
    }

    #[test]
    fn a_csv_file_is_read_whole_with_a_bom_and_crlf() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("majors.csv");
        let text = "\u{feff}datetime,symbol,open,high,low,close,volume,note\r\n\
                    2026-11-16T02:00:00Z,AAA,1,2,1,2,10,x\r\n\
                    2026-11-16T10:00:00+07:00,AAA,2,3,2,3,10,y\r\n";
        fs::write(&path, text).unwrap();
        let panel = load_dataset(&path, &DatasetCut::default(), None).unwrap();
        assert_eq!(rows(&panel), [("AAA".to_owned(), 0), ("AAA".to_owned(), 1)]);
        assert_eq!(panel.columns().len(), 7);
    }

    #[test]
    fn a_missing_time_is_reported_even_with_a_period() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("majors.csv");
        let text = "datetime,symbol,open,high,low,close,volume\n\
                    2026-11-16T02:00:00Z,AAA,1,2,1,2,10\n\
                    ,AAA,1,2,1,2,10\n";
        fs::write(&path, text).unwrap();
        let wanted = cut(&[], Some(T0), None);
        assert!(error(&path, &wanted).contains("has missing values"));

        let mut frame = bars(&["AAA"], 2);
        let times = Column::new("datetime".into(), [Some(T0), None]);
        let times = times.cast(&panel_datetime_dtype()).unwrap();
        frame.with_column(times).unwrap();
        let path = write(&dir, frame);
        assert!(error(&path, &wanted).contains("has missing values"));
    }

    #[test]
    fn an_empty_cut_and_a_missing_column_say_what_to_do() {
        let dir = TempDir::new().unwrap();
        let path = write(&dir, bars(&["AAA"], 2));
        let none = "dataset 'majors' has no rows for the chosen symbols and period. Widen the \
                    range or pick other symbols.";
        assert_eq!(error(&path, &cut(&["ZZZ"], None, None)), none);
        assert_eq!(error(&path, &cut(&[], Some(T0 + 100 * HOUR), None)), none);
        let path = write(&dir, bars(&["AAA"], 2).drop_many(["volume", "open"]));
        assert_eq!(
            error(&path, &DatasetCut::default()),
            "missing column(s) open, volume. A panel needs datetime, symbol, open, high, low, \
             close, volume."
        );
    }

    #[test]
    fn a_type_this_build_does_not_hold_is_told_apart_from_damage() {
        use ArrowDataType as T;
        assert!(held(&T::Int64) && held(&T::Utf8View) && held(&T::UInt32));
        for dtype in [T::UInt8, T::UInt16, T::Float16, T::Decimal(10, 2)] {
            assert!(!held(&dtype), "{dtype:?}");
        }
        let item = Box::new(polars::prelude::ArrowField::new("x".into(), T::UInt8, true));
        assert!(!held(&T::LargeList(item)));
    }

    #[test]
    fn damaged_and_special_files_are_refused_by_name() {
        let dir = TempDir::new().unwrap();
        let path = write(&dir, bars(&["AAA"], 20));
        let bytes = fs::read(&path).unwrap();
        fs::write(&path, &bytes[..bytes.len() / 2]).unwrap();
        let message = error(&path, &DatasetCut::default());
        assert!(
            message.starts_with("cannot read majors.parquet:"),
            "{message}"
        );
        fs::write(&path, b"not a parquet file at all").unwrap();
        assert!(error(&path, &DatasetCut::default()).starts_with("cannot read majors.parquet:"));
        let folder = dir.path().join("folder.csv");
        fs::create_dir(&folder).unwrap();
        assert!(error(&folder, &DatasetCut::default()).contains("not a regular file"));
        let gone = dir.path().join("gone.parquet");
        assert!(error(&gone, &DatasetCut::default()).starts_with("cannot read gone.parquet:"));
    }

    fn panel_datetime_dtype() -> DataType {
        vt_core::panel::panel_datetime_dtype()
    }
}
