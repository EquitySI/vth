"""Snapshots of the alphas folder and the records of a change (Spec 29 section 9.2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from vector_trading.services.alpha_eval import snapshot as snap

ALPHA = """from vector_trading import register_alpha

@register_alpha({name})
def {fn}(df, n=3):
    return df["close"]
"""


def _alpha(fn: str, name: str | None = None) -> str:
    return ALPHA.format(fn=fn, name=f'name="{name}"' if name else "")


def test_underscore_files_and_other_files_are_skipped(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text(_alpha("a"))
    (tmp_path / "_helper.py").write_text("x = 1\n")
    (tmp_path / "notes.txt").write_text("hi\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.py").write_text(_alpha("b"))
    found = snap.snapshot(tmp_path)
    assert found is not None
    assert list(found.files) == ["a.py"]


def test_a_missing_folder_is_an_empty_snapshot(tmp_path: Path) -> None:
    found = snap.snapshot(tmp_path / "none")
    assert found is not None and found.files == {}


def test_the_bounds_give_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for i in range(3):
        (tmp_path / f"a{i}.py").write_text("x = 1\n")
    monkeypatch.setattr(snap, "MAX_FILES", 2)
    assert snap.snapshot(tmp_path) is None
    monkeypatch.setattr(snap, "MAX_FILES", 500)
    monkeypatch.setattr(snap, "MAX_BYTES", 10)
    assert snap.snapshot(tmp_path) is None
    monkeypatch.setattr(snap, "MAX_BYTES", 4 * 1024 * 1024)
    assert snap.snapshot(tmp_path) is not None


def test_added_changed_and_deleted_are_found(tmp_path: Path) -> None:
    (tmp_path / "keep.py").write_text(_alpha("keep"))
    (tmp_path / "edit.py").write_text(_alpha("edit"))
    (tmp_path / "gone.py").write_text(_alpha("gone"))
    before = snap.snapshot(tmp_path)
    (tmp_path / "edit.py").write_text(_alpha("edit").replace("n=3", "n=4"))
    (tmp_path / "gone.py").unlink()
    (tmp_path / "new.py").write_text(_alpha("new"))
    after = snap.snapshot(tmp_path)
    assert before is not None and after is not None
    found = snap.changes(before, after)
    assert [(c.file, c.change) for c in found] == [
        ("edit.py", "changed"),
        ("gone.py", "deleted"),
        ("new.py", "added"),
    ]
    edit = found[0]
    assert edit.before_hash != edit.after_hash
    assert edit.before_text is not None and "n=3" in edit.before_text


def test_names_with_and_without_the_name_keyword() -> None:
    text = _alpha("first") + "\n" + _alpha("second", "named_one")
    text += '\n@vector_trading.register_alpha("positional")\ndef third(df):\n    return df\n'
    assert snap.alpha_names(text) == ["first", "named_one", "positional"]


def test_a_syntax_error_gives_none() -> None:
    assert snap.alpha_names("def broken(:\n") is None


def test_a_file_that_raises_at_its_top_level_is_only_parsed(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    text = (
        f"open({str(marker)!r}, 'w').write('x')\nraise SystemExit(3)\n\n" + _alpha("quiet")
    )
    assert snap.alpha_names(text) == ["quiet"]
    assert not marker.exists()


def _change(file: str, before: str | None, after: str | None) -> snap.Change:
    kind = "added" if before is None else "deleted" if after is None else "changed"
    return snap.Change(file, kind, "b" if before else None, "a" if after else None, before, after)


def test_records_of_a_change() -> None:
    plans = snap.plan_records(
        [
            _change("a.py", _alpha("old") + _alpha("both"), _alpha("both") + _alpha("fresh")),
            _change("b.py", None, "def broken(:\n"),
            _change("c.py", _alpha("dropped"), None),
        ]
    )
    rows = [(p.file, p.alpha, p.state, p.reason, p.has_before) for p in plans]
    assert rows == [
        ("a.py", "both", "queued", None, True),
        ("a.py", "fresh", "queued", None, False),
        ("a.py", "old", "skipped", "removed", True),
        ("b.py", "*", "failed", "the file does not parse", False),
        ("c.py", "dropped", "skipped", "removed", True),
    ]


def test_the_fourth_alpha_of_a_turn_is_skipped() -> None:
    text = "".join(_alpha(f"a{i}") for i in range(4))
    plans = snap.plan_records([_change("many.py", None, text)])
    assert [(p.alpha, p.state, p.reason) for p in plans] == [
        ("a0", "queued", None),
        ("a1", "queued", None),
        ("a2", "queued", None),
        ("a3", "skipped", "more than 3 alphas in one turn"),
    ]
