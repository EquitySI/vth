"""Tests for ``scripts/check_names.py``, the old-name check of Spec 36 section 5."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_names.py"
GIT = shutil.which("git") or "git"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _git(repo: Path, *args: str) -> None:
    subprocess.run([GIT, *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """An empty git repository with an empty allowlist."""
    _git(tmp_path, "init", "-q")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "names_allowlist.tsv").write_text("# path\tregex\treason\n")
    return tmp_path


def write(repo: Path, path: str, text: str | bytes) -> None:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        target.write_bytes(text)
    else:
        target.write_text(text)


def allow(repo: Path, *rows: str) -> None:
    (repo / "scripts" / "names_allowlist.tsv").write_text("".join(f"{r}\n" for r in rows))


def check(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("line", "pattern"),
    [
        ("run pbt backtest", r"\bpbt\b"),
        ("Welcome to VectorTrading.", r"\bVectorTrading\b"),
        ("Polars Trading docs", "Polars Trading"),
        ("com.vectortrading.desktop", r"\bvectortrading\b"),
        ("export VT_PBT=/usr/bin/x", r"\bVT_PBT\b"),
        ("https://github.com/EquitySI/vector-trading.git", r"EquitySI/vector-trading(?![\w-])"),
        ("see EquitySI/exec-contrib", r"EquitySI/exec-contrib\b"),
        ("see EquitySI/connector-contrib/issues", r"EquitySI/connector-contrib\b"),
    ],
)
def test_each_pattern_is_found(repo: Path, line: str, pattern: str) -> None:
    write(repo, "notes.txt", f"first\n{line}\n")

    result = check(repo)

    assert result.returncode == 1
    assert result.stdout == f"notes.txt:2: {pattern}: {line}\n"


@pytest.mark.parametrize(
    "line",
    [
        "raise VectorTradingError('x')",
        "invoke('pbt_run')",
        "EquitySI/vector-trading-harness",
        "the vector-trading distribution",
        "EquitySI/vth-exec-contrib and EquitySI/vth-connector-contrib",
        "PBT and Pbt differ in case",
    ],
)
def test_names_that_do_not_match(repo: Path, line: str) -> None:
    write(repo, "notes.txt", f"{line}\n")

    result = check(repo)

    assert result.returncode == 0, result.stdout
    assert result.stdout == ""


def test_findings_are_sorted_one_per_pattern(repo: Path) -> None:
    write(repo, "b.txt", "x\n" * 9 + "pbt\n" + "x\n" * 5 + "VectorTrading pbt\n")
    write(repo, "a.txt", "pbt\n")

    result = check(repo)

    assert result.stdout.splitlines() == [
        r"a.txt:1: \bpbt\b: pbt",
        r"b.txt:10: \bpbt\b: pbt",
        r"b.txt:16: \bpbt\b: VectorTrading pbt",
        r"b.txt:16: \bVectorTrading\b: VectorTrading pbt",
    ]


@pytest.mark.parametrize(
    "line",
    [
        "pbt = 'x'  # legacy name until 0.3.0",
        "id: com.vectortrading.desktop  # kept name (Spec 36)",
        "`pbt` still runs <!-- legacy name until 0.3.0 -->",
    ],
)
def test_line_markers_allow_their_line(repo: Path, line: str) -> None:
    write(repo, "notes.txt", f"{line}\npbt\n")

    result = check(repo)

    assert result.stdout == r"notes.txt:2: \bpbt\b: pbt" + "\n"


def test_markdown_marker_allows_the_next_fenced_block(repo: Path) -> None:
    text = "\n".join(
        [
            "<!-- names: legacy -->",
            "",
            "```bash",
            "pbt backtest",
            "pbt runs list",
            "```",
            "pbt after the block",
            "<!-- names: legacy -->",
            "pbt is not a fence",
            "",
        ]
    )
    write(repo, "doc.md", text)

    result = check(repo)

    assert result.stdout.splitlines() == [
        r"doc.md:7: \bpbt\b: pbt after the block",
        r"doc.md:9: \bpbt\b: pbt is not a fence",
    ]


def test_markdown_marker_counts_only_in_markdown(repo: Path) -> None:
    write(repo, "notes.txt", "<!-- names: legacy -->\n```\npbt\n```\n")

    result = check(repo)

    assert result.stdout == r"notes.txt:3: \bpbt\b: pbt" + "\n"


def test_allowlist_row_needs_path_and_line_match(repo: Path) -> None:
    allow(
        repo,
        "# a comment row",
        "",
        "scripts/names_allowlist.tsv\t.\tthe allowlist quotes what it allows",
        "docs/*\tkeep pbt\ta reason",
    )
    write(repo, "docs/sub/guide.md", "keep pbt here\nother pbt\n")
    write(repo, "guide.md", "keep pbt here\n")

    result = check(repo)

    assert result.stdout.splitlines() == [
        r"docs/sub/guide.md:2: \bpbt\b: other pbt",
        r"guide.md:1: \bpbt\b: keep pbt here",
    ]
    assert result.returncode == 1


def test_stale_rows_go_to_stderr_without_changing_the_exit(repo: Path) -> None:
    allow(repo, "# header", "used.txt\t.\tkept", "missing.txt\t.\tlater card")
    write(repo, "used.txt", "pbt\n")

    result = check(repo)

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == "stale allowlist row 3\n"


def test_paths_with_a_directory_lists_it_like_git(repo: Path) -> None:
    allow(repo, "missing.txt\t.\tlater card")
    write(repo, "docs/a.md", "pbt\n")
    write(repo, "docs/sub/b.md", "pbt\n")
    write(repo, "docs/ignored.log", "pbt\n")
    write(repo, ".gitignore", "*.log\n")
    write(repo, "other.md", "pbt\n")
    _git(repo, "add", "docs/a.md")

    result = check(repo, "--paths", "docs")

    assert result.returncode == 1
    assert result.stdout.splitlines() == [
        r"docs/a.md:1: \bpbt\b: pbt",
        r"docs/sub/b.md:1: \bpbt\b: pbt",
    ]
    assert result.stderr == ""


def test_paths_with_files(repo: Path) -> None:
    write(repo, "clean.md", "vth\n")
    write(repo, "dirty.md", "pbt\n")

    assert check(repo, "--paths", "clean.md").returncode == 0
    assert check(repo, "--paths", "clean.md", "dirty.md").stdout == (
        r"dirty.md:1: \bpbt\b: pbt" + "\n"
    )


def test_binary_and_lock_files_are_skipped(repo: Path) -> None:
    write(repo, "image.png", b"\x89PNG\x00\x00pbt\n")
    write(repo, "Cargo.lock", "name = 'pbt'\n")
    write(repo, "web/package-lock.json", '"pbt": 1\n')

    result = check(repo)

    assert result.returncode == 0, result.stdout


def test_a_nul_byte_after_8_kib_is_still_text(repo: Path) -> None:
    write(repo, "big.txt", b"x" * 9000 + b"\x00\npbt\n")

    result = check(repo)

    assert result.stdout == r"big.txt:2: \bpbt\b: pbt" + "\n"


def test_exit_0_with_no_finding(repo: Path) -> None:
    write(repo, "notes.txt", "vth backtest\n")

    result = check(repo)

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize(
    "row",
    ["only-a-path", "a\tb", "a\t(\treason", "a\tb\t", "\tb\treason", "a\tb\tc\td"],
)
def test_malformed_row_exits_2(repo: Path, row: str) -> None:
    allow(repo, "# header", row)
    write(repo, "notes.txt", "vth\n")

    result = check(repo)

    assert result.returncode == 2
    assert "names_allowlist.tsv:2" in result.stderr
    assert result.stdout == ""


@pytest.mark.parametrize("args", [["--paths"], ["--paths", "missing.md"], ["--nope"]])
def test_usage_error_exits_2(repo: Path, args: list[str]) -> None:
    result = check(repo, *args)

    assert result.returncode == 2
    assert result.stdout == ""


def test_outside_a_git_repository_exits_2(tmp_path: Path) -> None:
    result = check(tmp_path)

    assert result.returncode == 2


@pytest.mark.parametrize(
    "lines",
    [
        ["```text", "<!-- names: legacy -->", "```", "run pbt backtest", "```sh", "vth", "```"],
        ["~~~", "<!-- names: legacy -->", "", "~~~", "run pbt backtest"],
        ["```text", "    ```", "<!-- names: legacy -->", "```", "run pbt backtest"],
        ["```text", "\t```", "<!-- names: legacy -->", "```", "run pbt backtest"],
        ["```text", "\u00a0```", "<!-- names: legacy -->", "```", "run pbt backtest"],
        ["```text", "```\u00a0", "<!-- names: legacy -->", "```", "run pbt backtest"],
    ],
)
def test_markdown_marker_inside_a_code_block_allows_nothing(repo: Path, lines: list[str]) -> None:
    write(repo, "doc.md", "".join(f"{line}\n" for line in lines))

    result = check(repo)

    number = lines.index("run pbt backtest") + 1
    assert result.stdout == f"doc.md:{number}: \\bpbt\\b: run pbt backtest\n"
    assert result.returncode == 1


def test_markdown_inline_backticks_after_the_marker_open_no_block(repo: Path) -> None:
    write(repo, "doc.md", "<!-- names: legacy -->\n```pbt``` is inline\npbt\n")

    result = check(repo)

    assert result.stdout.splitlines() == [
        r"doc.md:2: \bpbt\b: ```pbt``` is inline",
        r"doc.md:3: \bpbt\b: pbt",
    ]


def test_markdown_tab_indented_backticks_open_no_block(repo: Path) -> None:
    text = "para\n\n\t```\n\n<!-- names: legacy -->\n```sh\npbt\n```\npbt after\n"
    write(repo, "doc.md", text)

    result = check(repo)

    assert result.stdout == r"doc.md:9: \bpbt\b: pbt after" + "\n"


def test_markdown_marker_works_after_an_ordinary_block(repo: Path) -> None:
    text = "```sh\nvth\n```\n<!-- names: legacy -->\n```sh\npbt\n```\n"
    write(repo, "doc.md", text)

    result = check(repo)

    assert (result.returncode, result.stdout) == (0, "")


@pytest.mark.parametrize(
    "row",
    [b"a\ta{99999999999}\treason", b"a\t.\t\xff"],
    ids=["regex-too-large", "not-utf-8"],
)
def test_row_that_cannot_be_read_or_compiled_exits_2(repo: Path, row: bytes) -> None:
    write(repo, "scripts/names_allowlist.tsv", b"# header\n" + row + b"\n")
    write(repo, "notes.txt", "vth\n")

    result = check(repo)

    assert result.returncode == 2, result.stderr
    assert "names_allowlist.tsv" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""


def test_repeated_paths_exits_2(repo: Path) -> None:
    write(repo, "clean.md", "vth\n")
    write(repo, "dirty.md", "pbt\n")

    result = check(repo, "--paths", "dirty.md", "--paths", "clean.md")

    assert result.returncode == 2
    assert result.stdout == ""


def test_paths_skips_a_symbolic_link(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    outside = tmp_path_factory.mktemp("outside") / "old.md"
    outside.write_text("pbt\n")
    write(repo, "docs/real.md", "pbt\n")
    try:
        (repo / "link.md").symlink_to("docs/real.md")
        (repo / "out.md").symlink_to(outside)
        (repo / "broken.md").symlink_to("missing.md")
        (repo / "dirlink").symlink_to("docs")
    except OSError:
        pytest.skip("symbolic links are not available")

    result = check(repo, "--paths", "link.md", "out.md", "broken.md", "dirlink")

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_line_numbers_count_newlines_only(repo: Path) -> None:
    write(repo, "notes.py", "a = 1\f\nb = '\u2028\x85'\r\npbt\r\n".encode())

    result = check(repo)

    assert result.stdout == r"notes.py:3: \bpbt\b: pbt" + "\n"


def test_stale_row_number_counts_newlines_only(repo: Path) -> None:
    write(repo, "scripts/names_allowlist.tsv", b"# header\x0c\nmissing.txt\t.\tlater card\n")

    result = check(repo)

    assert result.stderr == "stale allowlist row 2\n"


def test_a_missing_allowlist_allows_nothing(repo: Path) -> None:
    (repo / "scripts" / "names_allowlist.tsv").unlink()
    write(repo, "scripts/check_names.py", "PATTERN = 'pbt'\n")

    result = check(repo)

    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout == r"scripts/check_names.py:1: \bpbt\b: PATTERN = 'pbt'" + "\n"


def test_the_same_pattern_twice_on_a_line_is_one_stripped_finding(repo: Path) -> None:
    write(repo, "notes.txt", "  \tpbt and pbt again  \n")

    result = check(repo)

    assert result.stdout == r"notes.txt:1: \bpbt\b: pbt and pbt again" + "\n"


def test_untracked_files_are_checked_and_ignored_files_are_not(repo: Path) -> None:
    write(repo, ".gitignore", "build/\n")
    write(repo, "build/out.txt", "pbt\n")
    write(repo, "tracked.txt", "pbt\n")
    write(repo, "untracked.txt", "pbt\n")
    _git(repo, "add", "tracked.txt")

    result = check(repo)

    assert result.stdout.splitlines() == [
        r"tracked.txt:1: \bpbt\b: pbt",
        r"untracked.txt:1: \bpbt\b: pbt",
    ]


def test_a_tracked_file_that_is_gone_is_skipped(repo: Path) -> None:
    write(repo, "gone.txt", "pbt\n")
    _git(repo, "add", "gone.txt")
    (repo / "gone.txt").unlink()

    result = check(repo)

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_text_that_is_not_utf_8_is_still_checked(repo: Path) -> None:
    write(repo, "latin1.txt", b"caf\xe9\npbt \xff\n")

    result = check(repo)

    assert result.returncode == 1
    assert result.stdout.startswith(r"latin1.txt:2: \bpbt\b: pbt ")
    assert len(result.stdout.splitlines()) == 1


def test_a_path_given_twice_is_reported_once(repo: Path) -> None:
    write(repo, "docs/a.md", "pbt\n")

    result = check(repo, "--paths", "docs", "docs/a.md", "./docs/a.md")

    assert result.stdout == r"docs/a.md:1: \bpbt\b: pbt" + "\n"


def test_paths_are_relative_to_the_current_directory(repo: Path) -> None:
    write(repo, "docs/a.md", "pbt\n")
    write(repo, "a.md", "vth\n")
    write(repo, "top.txt", "pbt\n")

    in_docs = check(repo / "docs", "--paths", "a.md")
    everything = check(repo / "docs")

    assert in_docs.stdout == r"docs/a.md:1: \bpbt\b: pbt" + "\n"
    assert everything.stdout.splitlines() == [
        r"docs/a.md:1: \bpbt\b: pbt",
        r"top.txt:1: \bpbt\b: pbt",
    ]


def test_a_lock_file_named_with_paths_is_still_skipped(repo: Path) -> None:
    write(repo, "uv.lock", "pbt\n")
    write(repo, "app/package-lock.json", "pbt\n")

    result = check(repo, "--paths", "uv.lock", "app")

    assert (result.returncode, result.stdout) == (0, "")


@pytest.mark.parametrize("where", ["absolute", "parent"])
def test_a_path_outside_the_repository_exits_2(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, where: str
) -> None:
    outside = tmp_path_factory.mktemp("outside") / "old.md"
    outside.write_text("pbt\n")
    given = str(outside) if where == "absolute" else os.path.relpath(outside, repo)

    result = check(repo, "--paths", given)

    assert result.returncode == 2
    assert "outside the repository" in result.stderr
    assert result.stdout == ""


def test_without_git_exits_2(repo: Path) -> None:
    write(repo, "notes.txt", "pbt\n")

    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": str(repo / "no-such-bin")},
    )

    assert (result.returncode, result.stdout) == (2, "")
    assert "git is not installed" in result.stderr


def test_an_allowlist_glob_is_case_sensitive(repo: Path) -> None:
    allow(repo, "Docs/*\t.\twrong case", "docs/*.md\t.\tright case")
    write(repo, "docs/a.md", "pbt\n")
    write(repo, "docs/b.txt", "pbt\n")

    result = check(repo)

    assert result.stdout == r"docs/b.txt:1: \bpbt\b: pbt" + "\n"
    assert result.stderr == "stale allowlist row 1\n"


def test_every_row_that_allows_a_finding_is_used(repo: Path) -> None:
    allow(repo, "notes.txt\tp.t\tfirst", "*.txt\t.\tsecond", "notes.txt\tnever\tthird")
    write(repo, "notes.txt", "pbt\n")

    result = check(repo)

    assert (result.returncode, result.stdout) == (0, "")
    assert result.stderr == "stale allowlist row 3\n"


@pytest.mark.parametrize(
    "marker", ["  <!-- names: legacy -->", "<!-- names: legacy --> ", "<!--names: legacy-->"]
)
def test_the_block_marker_must_be_the_whole_line(repo: Path, marker: str) -> None:
    write(repo, "doc.md", f"{marker}\n```sh\npbt\n```\n")

    result = check(repo)

    assert result.stdout == r"doc.md:3: \bpbt\b: pbt" + "\n"


def test_a_block_closes_only_at_a_fence_of_its_kind_and_length(repo: Path) -> None:
    lines = ["<!-- names: legacy -->", "````md", "```", "~~~~", "pbt inside", "`````", "pbt after"]
    write(repo, "doc.md", "".join(f"{line}\n" for line in lines))

    result = check(repo)

    assert result.stdout == r"doc.md:7: \bpbt\b: pbt after" + "\n"


def test_an_unclosed_block_after_the_marker_runs_to_the_end(repo: Path) -> None:
    write(repo, "doc.md", "<!-- names: legacy -->\n~~~\npbt\n\npbt again\n")

    result = check(repo)

    assert (result.returncode, result.stdout) == (0, "")


def test_the_marker_allows_only_the_first_block_after_it(repo: Path) -> None:
    text = "<!-- names: legacy -->\n```\npbt\n```\n\n```\npbt second\n```\n"
    write(repo, "doc.md", text)

    result = check(repo)

    assert result.stdout == r"doc.md:7: \bpbt\b: pbt second" + "\n"


def test_the_new_names_pass_and_the_old_ones_are_found(monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading import product

    spec = importlib.util.spec_from_file_location("check_names", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "check_names", module)
    spec.loader.exec_module(module)

    def found(text: str) -> bool:
        return any(pattern.search(text) for pattern in module.COMPILED)

    for name in (product.PRODUCT, product.PROG, product.TUI_PROG, product.REPOSITORY):
        assert not found(name), name
    for name in (product.LEGACY_PROG, product.LEGACY_TUI_PROG, *product.LEGACY_REPOSITORIES):
        assert found(name), name


@pytest.mark.skipif(not (REPO_ROOT / ".git").exists(), reason="needs the repository checkout")
def test_the_repository_allowlist_loads_and_this_change_passes() -> None:
    owned = [
        "specs/36_PRODUCT_NAMES.md",
        "specs/00_INDEX.md",
        "specs/03_DATA_MODEL_AND_CONTRACTS.md",
        "specs/13_CLI.md",
        "specs/25_RUST_CORE_AND_PYTHON_BINDING.md",
        "vector_trading/product.py",
        "scripts/check_names.py",
        "scripts/names_allowlist.tsv",
    ]

    result = check(REPO_ROOT, "--paths", *owned)

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
