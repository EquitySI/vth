//! A write lock that holds across processes (Spec 27, section 11.5).
//!
//! The lock is the operating system's advisory lock on a small file, so it is freed when its holder
//! closes the file or dies, and a leftover lock file never blocks anyone. Lock files are never
//! deleted: removing one while a process waits on it would let two writers in.
//!
//! Readers take no lock: every file a writer replaces is replaced by a rename.

use std::fs::{self, File, OpenOptions, TryLockError};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::thread;
use std::time::{Duration, Instant};

use vt_core::error::{VtError, VtResult};

/// How long a writer waits for another process before it gives up.
pub const LOCK_WAIT: Duration = Duration::from_secs(30);

/// The longest pause between two tries.
const POLL: Duration = Duration::from_millis(20);

/// An exclusive lock on one file, held until the value is dropped.
#[derive(Debug)]
pub struct FileLock {
    file: File,
    path: PathBuf,
}

impl Drop for FileLock {
    // Unlocked rather than only closed: a forked child shares the open file and would keep it.
    #[allow(clippy::incompatible_msrv)]
    fn drop(&mut self) {
        // the close that follows frees the lock too, so there is nothing to do on an error
        let _ = self.file.unlock();
    }
}

fn lock_err(path: &Path, what: &str, error: impl std::fmt::Display) -> VtError {
    VtError::data(format!(
        "cannot {what} the lock file {}: {error}. Check the data directory and its permissions.",
        path.display()
    ))
}

/// The error of a wait that ran out. The lock file is named after what it guards.
fn busy(path: &Path) -> VtError {
    let name = path
        .file_stem()
        .map_or_else(String::new, |stem| stem.to_string_lossy().into_owned());
    VtError::data(format!(
        "{name} is being written by another vth process. Try again when it ends."
    ))
}

/// Opens the lock file, creating it and its folder when missing.
fn open(path: &Path) -> VtResult<File> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| lock_err(path, "create the folder of", e))?;
    }
    // A folder, a pipe or a device in the lock's place could block the open or never lock.
    if fs::metadata(path).is_ok_and(|meta| !meta.is_file()) {
        return Err(lock_err(path, "open", "it is not a regular file"));
    }
    OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(path)
        .map_err(|e| lock_err(path, "open", e))
}

impl FileLock {
    /// Takes the lock of `path`, waiting up to `wait` for the process that holds it.
    pub fn acquire(path: impl Into<PathBuf>, wait: Duration) -> VtResult<FileLock> {
        Self::acquire_while(path, wait, || Ok(()))
    }

    /// [`FileLock::acquire`] that calls `pause_check` between tries, so a caller can stop the wait.
    // `File::try_lock` is stable since Rust 1.89; the pinned toolchain is newer than that.
    #[allow(clippy::incompatible_msrv)]
    pub fn acquire_while(
        path: impl Into<PathBuf>,
        wait: Duration,
        mut pause_check: impl FnMut() -> VtResult<()>,
    ) -> VtResult<FileLock> {
        let path = path.into();
        let file = open(&path)?;
        let started = Instant::now();
        let mut pause = Duration::from_millis(1);
        loop {
            match file.try_lock() {
                Ok(()) => return Ok(FileLock { file, path }),
                Err(TryLockError::WouldBlock) => {}
                Err(TryLockError::Error(e)) => return Err(lock_err(&path, "lock", e)),
            }
            let left = wait.saturating_sub(started.elapsed());
            if left.is_zero() {
                return Err(busy(&path));
            }
            pause_check()?;
            thread::sleep(pause.min(left));
            pause = (pause * 2).min(POLL);
        }
    }

    /// The number of writes made under this lock, as [`FileLock::count_write`] recorded them.
    /// A missing or unreadable count is 0.
    pub(crate) fn writes(&mut self) -> VtResult<u64> {
        let mut text = String::new();
        self.file
            .seek(SeekFrom::Start(0))
            .map_err(|e| lock_err(&self.path, "read", e))?;
        // Anything that is not text is not a count either.
        if self.file.read_to_string(&mut text).is_err() {
            return Ok(0);
        }
        Ok(text.trim().parse().unwrap_or(0))
    }

    /// Records one more write under this lock and returns the new count.
    pub(crate) fn count_write(&mut self) -> VtResult<u64> {
        let next = self.writes()?.wrapping_add(1);
        let text = next.to_string();
        self.file
            .seek(SeekFrom::Start(0))
            .and_then(|_| self.file.write_all(text.as_bytes()))
            .and_then(|()| self.file.set_len(text.len() as u64))
            .map_err(|e| lock_err(&self.path, "write", e))?;
        Ok(next)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    const SHORT: Duration = Duration::from_millis(60);

    #[test]
    fn a_second_holder_waits_the_whole_wait_then_fails_with_the_name() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join(".lock").join("majors_60m.lock");
        let _held = FileLock::acquire(&path, SHORT).unwrap();

        let started = Instant::now();
        let err = FileLock::acquire(&path, SHORT).unwrap_err();
        assert!(started.elapsed() >= SHORT, "{:?}", started.elapsed());
        assert_eq!(
            err.message,
            "majors_60m is being written by another vth process. Try again when it ends."
        );
        assert_eq!(err.kind, vt_core::error::ErrorKind::Data);
    }

    #[test]
    fn a_waiter_gets_the_lock_when_the_holder_lets_go() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("a.lock");
        let held = FileLock::acquire(&path, SHORT).unwrap();
        let waiter = {
            let path = path.clone();
            thread::spawn(move || FileLock::acquire(path, Duration::from_secs(20)).map(drop))
        };
        thread::sleep(SHORT);
        assert!(!waiter.is_finished());
        drop(held);
        waiter.join().unwrap().unwrap();
        // the file stays and does not block the next writer
        assert!(path.is_file());
        FileLock::acquire(&path, Duration::ZERO).unwrap();
    }

    #[test]
    fn two_locks_do_not_block_each_other() {
        let dir = TempDir::new().unwrap();
        let _a = FileLock::acquire(dir.path().join("a.lock"), Duration::ZERO).unwrap();
        let _b = FileLock::acquire(dir.path().join("b.lock"), Duration::ZERO).unwrap();
    }

    #[test]
    fn the_caller_can_stop_a_wait() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("a.lock");
        let _held = FileLock::acquire(&path, SHORT).unwrap();
        let err = FileLock::acquire_while(&path, Duration::from_secs(20), || {
            Err(VtError::config("stopped"))
        })
        .unwrap_err();
        assert_eq!(err.message, "stopped");
    }

    #[test]
    fn a_folder_in_the_place_of_the_lock_file_is_refused() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("a.lock");
        fs::create_dir(&path).unwrap();
        let err = FileLock::acquire(&path, SHORT).unwrap_err();
        assert!(err.to_string().contains("not a regular file"), "{err}");
    }

    #[test]
    fn writes_are_counted_in_the_lock_file() {
        let dir = TempDir::new().unwrap();
        let path = dir.path().join("a.lock");
        {
            let mut lock = FileLock::acquire(&path, SHORT).unwrap();
            assert_eq!(lock.writes().unwrap(), 0);
            assert_eq!(lock.count_write().unwrap(), 1);
            assert_eq!(lock.count_write().unwrap(), 2);
        }
        let mut lock = FileLock::acquire(&path, SHORT).unwrap();
        assert_eq!(lock.writes().unwrap(), 2);
        fs::write(&path, [0xff, 0xfe]).unwrap();
        assert_eq!(lock.writes().unwrap(), 0);
    }
}
