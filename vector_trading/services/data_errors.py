"""The text of the data service's errors as a page shows it.

A message never holds a folder of the server's home: the dataset is "not found", a file that
cannot be read is named by its file name, and the whole path goes to the log.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from vector_trading.errors import DataError, unknown_id
from vector_trading.lazy import polars as pl

__all__ = ["collected", "not_found", "plain", "reading", "unreadable"]

log = logging.getLogger(__name__)

# A path starts at a word boundary and is read in one pass (no backtracking), so a long run of
# slashes in an error text cannot make the scrub slow.
_PATH_RE = re.compile(r"(?<![^\s'\"(:=\[])(?:\.\.\.|/)(?:[^\s'\"/]*+/)++(?P<name>[^\s/'\")]+)")


def plain(reason: object) -> str:
    """The text of an error as a page may show it: a path of this machine shrinks to the file
    name, so no folder of the server's home leaves in a message (the log has the whole error)."""
    text = str(reason).replace(" (set POLARS_VERBOSE=1 to see full path)", "")
    return _PATH_RE.sub(lambda found: found["name"], text)


def not_found(dataset_id: str, data_dir: Path) -> DataError:
    """``dataset_id`` is not in ``data_dir``; the folder is in the log, not in the message."""
    log.info("dataset %r was not found in %s", dataset_id, data_dir)
    return unknown_id(DataError(f"dataset '{dataset_id}' was not found."))


def unreadable(shown: Path, path: Path, exc: BaseException, advice: str) -> DataError:
    """``path`` (shown as the file ``shown``) could not be read because of ``exc``."""
    log.info("cannot read %s: %s", path, exc)
    return DataError(f"cannot read {shown.name}: {plain(exc)}. {advice}")


@contextmanager
def reading(path: Path) -> Iterator[None]:
    """A read of the dataset file ``path`` that the operating system refuses (no permission, a
    file that is gone, a failing disk) ends as the same ``DataError`` as an invalid file."""
    try:
        yield
    except OSError as exc:
        raise unreadable(path, path, exc, "Check that it is a valid file.") from exc


def collected(lazy: pl.LazyFrame, path: Path) -> pl.DataFrame:
    """``lazy.collect()``, where ``path`` is the file the query reads."""
    with reading(path):
        return lazy.collect()
