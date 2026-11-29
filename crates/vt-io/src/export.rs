//! Writes one backtest result to a directory (Spec 10, section 6, `to_parquet`): `equity.parquet`,
//! `trades.parquet`, `positions.parquet` and `result.json`.
//!
//! Only these four names are written, directly in the given directory; it is created when
//! missing. Each file is written to a hidden temporary file in the same directory and renamed
//! over the old one, so a reader sees the old file or the new one and a failed write leaves the
//! old file as it was. The rename replaces a symlink at a target name instead of following it,
//! and the temporary file is opened with `create_new`, so nothing is written outside the
//! directory. `result.json` is written last. A result without a positions frame removes a
//! `positions.parquet` left by an earlier export; other files in the directory are not touched.

use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};

use polars::prelude::{DataFrame, ParquetCompression, ParquetWriter};
use vt_core::error::{VtError, VtResult};
use vt_core::sim::result::{BacktestResult, PARQUET_TABLES, RESULT_JSON_FILE};

fn io_err(path: &Path, what: &str, e: impl std::fmt::Display) -> VtError {
    VtError::data(format!(
        "cannot {what} {}: {e}. Check the export directory and its permissions.",
        path.display()
    ))
}

/// Removes `path` when it is a file or a symlink (never its target).
fn remove_entry(path: &Path) -> VtResult<()> {
    match fs::symlink_metadata(path) {
        Ok(_) => fs::remove_file(path).map_err(|e| io_err(path, "remove", e)),
        Err(_) => Ok(()),
    }
}

/// Writes `dir/name` through `dir/.name.tmp`; on any failure the temporary file is removed and
/// `dir/name` is left as it was.
fn write_atomic(
    dir: &Path,
    name: &str,
    fill: impl FnOnce(&mut File) -> VtResult<()>,
) -> VtResult<PathBuf> {
    let target = dir.join(name);
    let tmp = dir.join(format!(".{name}.tmp"));
    remove_entry(&tmp)?;
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&tmp)
        .map_err(|e| io_err(&tmp, "create", e))?;
    let written = fill(&mut file)
        .and_then(|()| file.sync_all().map_err(|e| io_err(&tmp, "write", e)))
        .and_then(|()| {
            drop(file);
            fs::rename(&tmp, &target).map_err(|e| io_err(&target, "replace", e))
        });
    if let Err(e) = written {
        let _ = fs::remove_file(&tmp);
        return Err(e);
    }
    Ok(target)
}

fn write_parquet(dir: &Path, name: &str, mut frame: DataFrame) -> VtResult<PathBuf> {
    write_atomic(dir, name, |file| {
        ParquetWriter::new(file)
            .with_compression(ParquetCompression::Zstd(None))
            .finish(&mut frame)
            .map(|_| ())
            .map_err(|e| io_err(&dir.join(name), "write", e))
    })
}

/// Writes `result` to `dir` and returns the paths written, `result.json` last. The tables are
/// built before anything is written, so an error there leaves the directory untouched.
pub fn write_backtest_result(dir: &Path, result: &BacktestResult) -> VtResult<Vec<PathBuf>> {
    let equity = result.equity_frame()?;
    let trades = result.trades_frame()?;
    let positions = result.positions_frame()?;
    let json = result.result_json()?;
    fs::create_dir_all(dir).map_err(|e| io_err(dir, "create", e))?;
    let [(_, equity_file), (_, trades_file), (_, positions_file)] = PARQUET_TABLES;
    let mut written = vec![
        write_parquet(dir, equity_file, equity)?,
        write_parquet(dir, trades_file, trades)?,
    ];
    match positions {
        Some(frame) => written.push(write_parquet(dir, positions_file, frame)?),
        None => remove_entry(&dir.join(positions_file))?,
    }
    written.push(write_atomic(dir, RESULT_JSON_FILE, |file| {
        file.write_all(json.as_bytes())
            .map_err(|e| io_err(&dir.join(RESULT_JSON_FILE), "write", e))
    })?);
    Ok(written)
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeMap;
    use std::os::unix::fs::symlink;

    use polars::prelude::{NamedFrom, ParquetReader, SerReader, Series};
    use vt_core::panel::datetime_series;
    use vt_core::profile::MarketProfile;
    use vt_core::risk::config::RiskConfig;
    use vt_core::rules::Instruments;
    use vt_core::sim::config::BacktestConfig;
    use vt_core::sim::ledger::{run_backtest, BacktestInput};

    use super::*;

    const HOUR: i64 = 3_600_000_000_000;

    /// A real ledger run on 30 hourly bars of one rising symbol at `weight`.
    fn run(weight: f64, record_positions: bool) -> BacktestResult {
        let n = 30;
        let times: Vec<i64> = (1..=n)
            .map(|h| 1_700_000_000_000_000_000 + h * HOUR)
            .collect();
        let close: Vec<f64> = (1..=n).map(|h| 100.0 + h as f64).collect();
        let mut columns = vec![
            datetime_series("datetime", times).unwrap().into(),
            Series::new("symbol".into(), vec!["BTC"; 30]).into(),
        ];
        for name in ["open", "high", "low", "close"] {
            columns.push(Series::new(name.into(), close.clone()).into());
        }
        columns.push(Series::new("volume".into(), vec![1_000.0; 30]).into());
        let panel = DataFrame::new(30, columns).unwrap();
        let profile = MarketProfile::from_dict(&serde_json::json!({
            "market_id": "test", "currency": "USDT", "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"], "trading_days_per_year": 365,
            "allow_short": false, "lot_size": 0.01, "taker_fee_bps": 10.0, "min_notional": 5.0
        }))
        .unwrap();
        let config = BacktestConfig::from_dict(&serde_json::json!({
            "check": false, "record_positions": record_positions
        }))
        .unwrap();
        let weights = vec![Some(weight); 30];
        let mut result = run_backtest(
            &BacktestInput {
                panel: &panel,
                weights: &weights,
                profile: &profile,
                config: &config,
                risk: &RiskConfig::default(),
                instruments: &Instruments::new(),
                sectors: &BTreeMap::new(),
            },
            None,
        )
        .unwrap();
        result.alpha_name = Some("hold".to_owned());
        result
    }

    fn read(path: &Path) -> DataFrame {
        ParquetReader::new(File::open(path).unwrap())
            .finish()
            .unwrap()
    }

    fn names(dir: &Path) -> Vec<String> {
        let mut out: Vec<String> = fs::read_dir(dir)
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        out.sort();
        out
    }

    #[test]
    fn the_files_read_back_equal_to_the_result() {
        let base = tempfile::tempdir().unwrap();
        let dir = base.path().join("out");
        let result = run(1.0, true);
        assert!(!result.trades.is_empty());
        let written = write_backtest_result(&dir, &result).unwrap();
        assert_eq!(
            written,
            [
                "equity.parquet",
                "trades.parquet",
                "positions.parquet",
                "result.json"
            ]
            .map(|n| dir.join(n))
        );
        assert_eq!(
            read(&dir.join("equity.parquet")),
            result.equity_frame().unwrap()
        );
        assert_eq!(
            read(&dir.join("trades.parquet")),
            result.trades_frame().unwrap()
        );
        assert_eq!(
            Some(read(&dir.join("positions.parquet"))),
            result.positions_frame().unwrap()
        );
        assert_eq!(
            fs::read_to_string(dir.join("result.json")).unwrap(),
            result.result_json().unwrap()
        );
        assert_eq!(names(base.path()), ["out"]);
        assert_eq!(
            names(&dir),
            [
                "equity.parquet",
                "positions.parquet",
                "result.json",
                "trades.parquet"
            ]
        );
    }

    #[test]
    fn empty_tables_read_back_with_their_schema() {
        let dir = tempfile::tempdir().unwrap();
        let result = run(0.0, true);
        assert!(result.trades.is_empty());
        write_backtest_result(dir.path(), &result).unwrap();
        let trades = read(&dir.path().join("trades.parquet"));
        assert_eq!(trades.height(), 0);
        assert_eq!(trades, result.trades_frame().unwrap());
        assert_eq!(trades.schema(), result.trades_frame().unwrap().schema());
    }

    #[test]
    fn without_positions_an_old_positions_file_is_removed_and_others_are_kept() {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("positions.parquet"), b"old").unwrap();
        fs::write(dir.path().join("notes.txt"), b"mine").unwrap();
        write_backtest_result(dir.path(), &run(1.0, false)).unwrap();
        assert!(!dir.path().join("positions.parquet").exists());
        assert_eq!(fs::read(dir.path().join("notes.txt")).unwrap(), b"mine");
    }

    #[test]
    fn a_symlink_at_a_target_name_is_replaced_not_followed() {
        let base = tempfile::tempdir().unwrap();
        let outside = base.path().join("outside.txt");
        fs::write(&outside, b"keep").unwrap();
        let dir = base.path().join("out");
        fs::create_dir(&dir).unwrap();
        symlink(&outside, dir.join("equity.parquet")).unwrap();
        symlink(&outside, dir.join(".trades.parquet.tmp")).unwrap();
        symlink(&outside, dir.join("positions.parquet")).unwrap();
        let result = run(1.0, false);
        write_backtest_result(&dir, &result).unwrap();
        assert_eq!(fs::read(&outside).unwrap(), b"keep");
        let meta = fs::symlink_metadata(dir.join("equity.parquet")).unwrap();
        assert!(meta.file_type().is_file());
        assert_eq!(
            read(&dir.join("equity.parquet")),
            result.equity_frame().unwrap()
        );
        assert!(fs::symlink_metadata(dir.join("positions.parquet")).is_err());
        assert_eq!(names(base.path()), ["out", "outside.txt"]);
        assert_eq!(
            names(&dir),
            ["equity.parquet", "result.json", "trades.parquet"]
        );
    }

    #[test]
    fn a_failed_write_leaves_the_old_file_and_no_partial_file() {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("equity.parquet"), b"old").unwrap();
        let err = write_atomic(dir.path(), "equity.parquet", |file| {
            file.write_all(b"half").unwrap();
            Err(VtError::data("disk full"))
        })
        .unwrap_err();
        assert_eq!(err.message, "disk full");
        assert_eq!(fs::read(dir.path().join("equity.parquet")).unwrap(), b"old");
        assert_eq!(names(dir.path()), ["equity.parquet"]);
    }

    #[test]
    fn a_failed_new_file_leaves_nothing() {
        let dir = tempfile::tempdir().unwrap();
        let result = write_atomic(dir.path(), "result.json", |_| Err(VtError::data("no")));
        assert!(result.is_err());
        assert!(names(dir.path()).is_empty());
    }

    #[test]
    fn a_directory_at_a_target_name_fails_and_leaves_no_temporary_file() {
        let dir = tempfile::tempdir().unwrap();
        fs::create_dir(dir.path().join("equity.parquet")).unwrap();
        let err = write_backtest_result(dir.path(), &run(1.0, true)).unwrap_err();
        assert!(err.message.contains("equity.parquet"), "{}", err.message);
        assert_eq!(names(dir.path()), ["equity.parquet"]);
    }

    #[test]
    fn a_file_given_as_the_directory_is_an_error() {
        let base = tempfile::tempdir().unwrap();
        let file = base.path().join("plain");
        fs::write(&file, b"x").unwrap();
        assert!(write_backtest_result(&file, &run(1.0, true)).is_err());
        assert_eq!(fs::read(&file).unwrap(), b"x");
    }
}
