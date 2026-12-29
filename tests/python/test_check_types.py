"""The community checker per entry type and through its command (``python -m
vector_trading.extensions.check``), the data-frame rules (``testing.check_frame``,
``testing.to_frame``) and the scans' redaction and allow-list (Spec 41 sections 2, 6 and 17)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
from fake_vendor import serve

from vector_trading.errors import ConfigError
from vector_trading.extensions import (
    check,
    check_release,
    check_repo,
    check_worker,
    release,
    rules,
    scan,
    testing,
)
from vector_trading.extensions.contracts import DATASET_SCHEMA, Bar, StreamBar

REPO = Path(__file__).resolve().parents[2]
FIXTURES = check.FIXTURES
MODULE = "src/vth/community_kimnt93/demo/__init__.py"


@pytest.fixture(autouse=True)
def _vendor(monkeypatch: pytest.MonkeyPatch) -> None:
    """The source plugin of the recipes in ``check_fixtures`` is installed."""
    serve(monkeypatch)


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "vector_trading.extensions.check", *args],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=300,
        check=False,
    )


#: The line about an entry that sits in no git clone.
NO_CLONE = "not compared with a release: the entry is in no git clone.\n"


def _base(type_: str, tmp_path: Path) -> Path:
    folder = tmp_path / check_repo.FIXTURE_ENTRY[type_]
    shutil.copytree(FIXTURES / "_base" / type_, folder)
    return folder


# ------------------------------------------------------------------------------ the command


def test_the_command_passes_a_good_data_fixture_statically() -> None:
    done = _cli("--type", "data", "--entry", str(FIXTURES / "SEC-PATTERN" / "good"), "--static")
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("0 failed, 0 warnings.")


def test_the_command_fails_a_secret_and_prints_only_its_redacted_prefix() -> None:
    fixture = json.loads((FIXTURES / "SEC-PATTERN" / "bad" / "fixture.json").read_text())
    secret = "".join(fixture["files"][MODULE][2:4])
    assert len(secret) == 20
    done = _cli("--type", "data", "--entry", str(FIXTURES / "SEC-PATTERN" / "bad"), "--static")
    assert done.returncode == 1, done.stdout + done.stderr
    (line,) = [row for row in done.stdout.splitlines() if row.startswith("SEC-")]
    assert line.startswith(f"SEC-PATTERN {MODULE}:")
    assert f"{secret[:4]}... (20 characters)" in line
    assert secret[4:] not in done.stdout + done.stderr
    assert "rotate" in line


def test_the_command_runs_one_entry_folder_and_reports_usage_errors(tmp_path: Path) -> None:
    folder = _base("profile", tmp_path)
    done = _cli("--type", "profile", "--entry", str(folder))
    assert (done.returncode, done.stdout) == (0, f"{NO_CLONE}0 failed, 0 warnings.\n")
    assert _cli("--type", "nope", "--entry", str(folder)).returncode == 2
    missing = _cli("--type", "profile", "--entry", str(tmp_path / "none"))
    assert missing.returncode == 2 and "is not a folder" in missing.stderr
    frame = _cli("--type", "profile", "--entry", str(folder), "--only", "frame")
    assert frame.returncode == 2 and "data source" in frame.stderr


def test_only_frame_runs_the_data_contract_alone(tmp_path: Path) -> None:
    _type, folder, _base_ref = check.materialize(FIXTURES / "CON-FRAME" / "bad", tmp_path)
    (folder / "DESCRIPTION.txt").unlink()
    report = check.run("data", folder, only="frame")
    assert report.rules() == {"CON-FRAME"}
    assert "a NaN or an infinity in volume" in report.text()
    with pytest.raises(ConfigError, match="no author code"):
        check.run("data", folder, only="frame", static=True)


# --------------------------------------------------------------------- static runs no author code


@pytest.mark.parametrize("type_", ["data", "execution", "broker"])
def test_static_mode_never_imports_the_package(type_: str, tmp_path: Path) -> None:
    folder = _base(type_, tmp_path)
    flag = tmp_path / "imported"
    module = folder / MODULE
    module.write_text(
        f"from pathlib import Path\nPath({str(flag)!r}).write_text('x')\n" + module.read_text()
    )
    static = check.run(type_, folder, static=True)
    assert not flag.exists()
    assert {f.rule for f in static.findings} <= {"HC-PATH", "SYN-LINT"}
    check.run(type_, folder)
    assert flag.exists()


def test_the_contract_step_forgets_the_package_after_it_ran(tmp_path: Path) -> None:
    folder = _base("data", tmp_path)
    before = list(sys.path)
    check.run("data", folder)
    assert sys.path == before
    assert not [name for name in sys.modules if name == "vth" or name.startswith("vth.")]


def test_a_manifest_problem_skips_the_contract_step(tmp_path: Path) -> None:
    folder = _base("data", tmp_path)
    (folder / MODULE).write_text("raise RuntimeError('ran')\n")
    pyproject = folder / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace("adjusted = false\n", ""))
    assert check.run("data", folder).rules() == {"MAN-ADJUSTED"}


# --------------------------------------------------------------------------- types and layout


def test_a_legacy_package_folder_is_official_and_needs_no_community_tag(tmp_path: Path) -> None:
    folder = tmp_path / "data" / "okx"
    shutil.copytree(FIXTURES / "_base" / "data", folder)
    text = json.loads((folder / "entry.json").read_text())
    text["tags"] = ["okx"]
    (folder / "entry.json").write_text(json.dumps(text))
    pyproject = folder / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace("kimnt93.demo", "vth-data-okx"))
    report = check.run("data", folder, static=True)
    assert "ENT-OWNER" not in report.rules() and "ENT-TAG" not in report.rules()
    assert "MAN-NAME" not in report.rules(), report.text()


@pytest.mark.parametrize("name", ["demo", "Kim.demo", "vth.demo", "kimnt93.1x"])
def test_a_package_folder_must_be_owner_dot_slug(name: str, tmp_path: Path) -> None:
    folder = tmp_path / "data" / name
    shutil.copytree(FIXTURES / "_base" / "data", folder)
    assert "ENT-OWNER" in check.run("data", folder, static=True).rules()


@pytest.mark.parametrize(
    ("folder", "found"),
    [
        ("dataset/kimnt93/demo", False),
        ("dataset/kimnt93.demo", False),
        ("dataset/vth/demo", True),
        ("dataset/kimnt93/1x", True),
        ("dataset/Kim/demo", True),
    ],
)
def test_a_package_sits_in_owner_and_name(folder: str, found: bool, tmp_path: Path) -> None:
    entry = tmp_path / folder
    shutil.copytree(FIXTURES / "_base" / "data", entry)
    report = check.run("dataset", entry, static=True)
    assert ("ENT-OWNER" in report.rules()) == found, report.text()
    assert found or report.findings == ()


def test_a_legacy_package_in_its_new_folder_keeps_its_name(tmp_path: Path) -> None:
    entry = tmp_path / "dataset" / "equitysi" / "okx"
    shutil.copytree(FIXTURES / "_base" / "data", entry)
    pyproject = entry / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace("kimnt93.demo", "vth-data-okx"))
    report = check.run("dataset", entry, static=True)
    assert not {"ENT-OWNER", "ENT-TAG", "MAN-NAME"} & report.rules(), report.text()


def test_the_manifest_of_a_page_must_name_its_folder(tmp_path: Path) -> None:
    folder = _base("plugin", tmp_path)
    path = folder / "src" / "vth-plugin.json"
    path.write_text(path.read_text().replace('"name": "demo"', '"name": "other"'))
    report = check.run("plugin", folder)
    assert report.rules() == {"MAN-PARSE"}
    assert "MAN-PARSE src/vth-plugin.json names other; the folder is demo." in report.text()


@pytest.mark.parametrize(
    ("form", "old", "new", "message"),
    [
        ("data", 'version = "1.0.0"\n', "", "[project] states no version"),
        ("data", 'version = "1.0.0"\n', 'dynamic = ["version"]\n', "[project] states no version"),
        ("plugin", '"version": "1.0.0"', '"version": "1.0"', "version must look like"),
        ("profile", "version: 1.0.0\n", "", "is missing version"),
        ("profile", "version: 1.0.0\n", "version: 1.0\n", "must look like 1.0.0"),
        ("profile", "vth.profile.v2", "vth.profile.v1", "use schema vth.profile.v2"),
        ("dataset", '"version": "1.0.0",', "", "must have exactly"),
        ("dataset", "vth.dataset.v2", "vth.dataset.v1", "use schema vth.dataset.v2"),
    ],
)
def test_a_manifest_states_the_version_of_the_entry(
    form: str, old: str, new: str, message: str, tmp_path: Path
) -> None:
    folder = _base(form, tmp_path)
    path = folder / release.MANIFEST_OF[check_release.shape_of_form(form)]  # type: ignore[arg-type]
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    report = check.run(form, folder, static=True)
    assert "MAN-PARSE" in report.rules() and message in report.text(), report.text()
    assert report.exit_code == 1


@pytest.mark.parametrize("form", ["plugin", "data", "profile", "dataset"])
def test_the_change_log_needs_a_note_for_the_stated_version(form: str, tmp_path: Path) -> None:
    folder = _base(form, tmp_path)
    changelog = folder / "CHANGELOG.md"
    changelog.write_text(changelog.read_text().replace("## 1.0.0", "## 0.9.0"))
    report = check.run(form, folder, static=True)
    assert report.rules() == {"ENT-FILE"}
    assert "CHANGELOG.md has no section '## 1.0.0'" in report.text()


@pytest.mark.parametrize("form", ["profile", "dataset"])
def test_src_of_a_profile_and_a_recipe_holds_its_one_file(form: str, tmp_path: Path) -> None:
    folder = _base(form, tmp_path)
    (folder / "src" / "notes.md").write_text("Notes.\n")
    report = check.run(form, folder, static=True)
    assert report.rules() == {"ENT-FILE"}, report.text()
    assert f"src/notes.md: src/ of a {form} holds one file only" in report.text()


@pytest.mark.parametrize("form", ["plugin", "profile", "dataset"])
def test_an_entry_with_its_code_in_a_version_folder_is_refused(form: str, tmp_path: Path) -> None:
    folder = _base(form, tmp_path)
    (folder / "src").rename(folder / "1.0.0")
    report = check.run(form, folder, static=True)
    assert {"MAN-PARSE", "ENT-VERSION-FOLDER"} == report.rules(), report.text()


@pytest.mark.parametrize(
    ("name", "text", "rules"),
    [
        ("src/profile.yaml", "a: " + "[" * 20000, {"MAN-PARSE", "SYN-YAML"}),
        ("src/profile.yaml", "a: 2026-02-31\n", {"MAN-PARSE", "SYN-YAML"}),
        ("notes.json", "[" * 200000, {"SYN-JSON"}),
    ],
)
def test_a_hostile_file_is_a_finding_and_no_crash(
    name: str, text: str, rules: set[str], tmp_path: Path
) -> None:
    folder = _base("profile", tmp_path)
    (folder / name).write_text(text)
    assert check.run("profile", folder, static=True).rules() == rules


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("vth.ui.setStatus('ok');", "src/main.js:9 calls vth.ui.setStatus with a string"),
        ('vth.ui.setStatus({ state: "ok" });', "src/main.js:9 calls vth.ui.setStatus with state"),
        ("vth.ui.setStatus({detail: 'x', state: `ready`});", "with state 'ready'"),
        ("render();", "src/index.html never calls vth.ui.setStatus"),
    ],
)
def test_a_plugin_must_report_a_valid_status(call: str, message: str, tmp_path: Path) -> None:
    folder = _base("plugin", tmp_path)
    main = folder / "src" / "main.js"
    main.write_text(main.read_text().replace('vth.ui.setStatus({ state: "running" });', call))
    report = check.run("plugin", folder)
    assert report.rules() == {"CON-PLUGIN"}, report.text()
    assert message in report.text()
    assert check.run("plugin", folder, static=True).findings == ()


def test_a_plugin_status_from_a_variable_or_in_its_tests_is_not_judged(tmp_path: Path) -> None:
    folder = _base("plugin", tmp_path)
    main = folder / "src" / "main.js"
    text = main.read_text().replace('{ state: "running" }', "{ state: kind, detail: text }")
    main.write_text('var kind = "running";\nvar text = "";\n' + text)
    tests = folder / "tests"
    tests.mkdir()
    (tests / "status.test.js").write_text('vth.ui.setStatus({ state: "ok" });\n')
    assert check.run("plugin", folder).findings == ()


def test_a_symbolic_link_in_an_entry_is_refused_and_not_followed(tmp_path: Path) -> None:
    folder = _base("profile", tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("token = 'abcdefgh12345'\n")
    (folder / "notes.txt").symlink_to(outside)
    report = check.run("profile", folder)
    assert report.rules() == {"ENT-FILE"}
    assert "notes.txt is a symbolic link" in report.text()


def test_the_history_scan_reads_only_the_commits_after_the_base(tmp_path: Path) -> None:
    type_, folder, base = check.materialize(FIXTURES / "SEC-HISTORY" / "bad", tmp_path)
    assert base is not None
    assert check.run(type_, folder).findings == ()
    report = check.run(type_, folder, base=base)
    (finding,) = report.findings
    assert finding.rule == "SEC-HISTORY" and finding.path == "NOTES.md" and finding.line == 1
    assert "ghp_..." in finding.message and "(40 characters)" in finding.message
    with pytest.raises(ConfigError, match="not a git ref"):
        check.run(type_, folder, base="--output=x")
    with pytest.raises(ConfigError, match="git log"):
        check.run(type_, folder, base="no-such-ref")


# -------------------------------------------------------------------------------- the data frame


def _frame(rows: int = 3, symbol: str = "AAA") -> pl.DataFrame:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    return pl.DataFrame(
        {
            "datetime": [start + timedelta(days=n) for n in range(rows)],
            "symbol": [symbol] * rows,
            "open": [10.0] * rows,
            "high": [11.0] * rows,
            "low": [9.0] * rows,
            "close": [10.5] * rows,
            "volume": [5.0] * rows,
        },
        schema=DATASET_SCHEMA,
    )


def test_a_good_frame_passes() -> None:
    assert testing.check_frame(_frame()) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda f: f.with_columns(close=pl.Series([10.5, None, 10.5])), "a null in close"),
        (
            lambda f: f.with_columns(volume=pl.Series([5.0, float("nan"), 5.0])),
            "NaN or an infinity",
        ),
        (
            lambda f: f.with_columns(high=pl.Series([11.0, float("inf"), 11.0])),
            "NaN or an infinity",
        ),
        (lambda f: f.with_columns(symbol=pl.lit(" AAA")), "untrimmed or holds a space"),
        (lambda f: f.with_columns(symbol=pl.lit("A A")), "untrimmed or holds a space"),
        (lambda f: f.with_columns(symbol=pl.lit("")), "empty"),
        (lambda f: f.reverse(), "does not increase within its symbol"),
        (lambda f: pl.concat([f, f.head(1)]), "repeated (symbol, datetime)"),
        (lambda f: f.with_columns(volume=pl.lit(-1.0)), "negative volume"),
        (lambda f: f.clear(), "no rows"),
        (lambda f: f.with_columns(pl.col("datetime").dt.replace_time_zone(None)), "the columns"),
        (lambda f: f.to_dict(), "not a polars DataFrame"),
    ],
)
def test_the_frame_rules(change: object, message: str) -> None:
    problems = testing.check_frame(change(_frame()))  # type: ignore[operator]
    assert any(message in p for p in problems), problems


def test_a_frame_over_the_row_limit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(testing, "FRAME_MAX_ROWS", 2)
    assert testing.check_frame(_frame(3)) == ["load returned 3 rows, over the limit of 2."]


def test_to_frame_gives_the_load_schema_with_the_newest_update_winning() -> None:
    end = datetime(2025, 1, 2, tzinfo=UTC)
    growing = [StreamBar("BBB", "1d", Bar(end, 10.0, 10.0 + n, 9.0, 10.0 + n, n)) for n in range(4)]
    later = StreamBar("BBB", "1d", Bar(end + timedelta(days=1), 12.0, 13.0, 11.0, 12.5, 1.0))
    broken = StreamBar("AAA", "1d", Bar(end, float("nan"), 1.0, 1.0, 1.0, 1.0))
    frame = testing.to_frame([*growing, later, broken])
    assert frame.schema == pl.Schema(DATASET_SCHEMA)
    assert frame["symbol"].to_list() == ["BBB", "BBB"]
    assert frame["close"].to_list() == [13.0, 12.5]
    assert frame["volume"].to_list() == [3.0, 1.0]
    assert testing.check_frame(frame) == []


# ------------------------------------------------------------------------------------ the scans


def test_redaction_keeps_four_characters_and_the_length() -> None:
    assert scan.redact("abcdefghij") == "abcd... (10 characters)"


def test_a_fake_secret_passes_only_in_a_test_fixture_with_the_mark() -> None:
    key = "AK" + "IAZQ4X7VB2MK9PL3TR"
    line = f"KEY = '{key}'"
    assert [s.rule for s in scan.secrets_in("src/a.py", [(1, line)])] == ["SEC-PATTERN"]
    assert scan.secrets_in("tests/fixtures/a.py", [(1, f"{line}  # {scan.FIXTURE_MARK}")]) == []
    assert scan.secrets_in("tests/fixtures/a.py", [(1, line)]) != []
    assert scan.secrets_in("src/a.py", [(1, f"{line}  # {scan.FIXTURE_MARK}")]) != []
    known = sorted(scan.KNOWN_FAKES)[0]
    assert scan.secrets_in("tests/data/k.txt", [(1, known)]) == []


@pytest.mark.parametrize(
    "line",
    [
        "Authorization: Bearer " + "abcdefghijklmnopqrstuvwxyz012345",
        "-----BEGIN RSA " + "PRIVATE KEY-----",
        "url = 'https://api.example.com/x?api_key=" + "abcd1234efgh'",
        "password: '" + "correct-horse-battery'",
        "eyJ" + "hbGciOiJIUzI1NiJ9.eyJ" + "zdWIiOiIxIn0.c2lnbmF0dXJlX3Rlc3Q",
    ],
)
def test_the_secret_rules_catch_the_common_shapes(line: str) -> None:
    assert scan.secrets_in("src/a.py", [(1, line)]), line


def test_secret_files_are_known_by_name_and_an_npmrc_by_its_token() -> None:
    for name in (".env", ".env.local", "id_rsa", "x.pem", ".netrc", "credentials-prod.json"):
        assert scan.secret_file(name, b""), name
    assert scan.secret_file(".npmrc", b"//registry/:_authToken=x")
    assert not scan.secret_file(".npmrc", b"registry=https://registry.npmjs.org/")
    assert not scan.secret_file("settings.json", b"{}")


def test_the_hardcode_rules_leave_example_hosts_in_tests_alone() -> None:
    ctx = scan.Context(type="data", hosts=frozenset({"api.demo-feed.com"}))
    text = "URL = 'http://localhost:8080/x'\nB = 'https://feed.example/y'\n"
    assert scan.hardcode_findings("tests/test_a.py", text, ctx) == []
    found = {f.rule for f in scan.hardcode_findings("src/a.py", text, ctx)}
    assert found == {"HC-HOST", "HC-URL"}


def test_the_entry_template_constants_are_the_ones_the_rules_name() -> None:
    assert rules.COMMUNITY_TAG == "vth-community"
    assert rules.PLACEHOLDER_MARK == "vth-template-placeholder"


# ------------------------------------------------------------------------------ worker plugins

_STATUS = 'vth.ui.setStatus({ state: "running" });\n'
_VIEW = 'vth.view.render({ t: "Text", props: { text: "Ready" } });\n'


def _worker(tmp_path: Path, main: str, **manifest_over: object) -> Path:
    """The passing worker fixture (``HC-VIEW/good``) with ``main.js`` replaced."""
    _type, folder, _base_ref = check.materialize(FIXTURES / "HC-VIEW" / "good", tmp_path)
    (folder / "src" / "main.js").write_text(main)
    if manifest_over:
        path = folder / "src" / "vth-plugin.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), **manifest_over}))
    return folder


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@needs_node
def test_a_worker_plugin_runs_in_the_mock_host_and_static_mode_skips_it(tmp_path: Path) -> None:
    folder = _worker(
        tmp_path, _STATUS + 'vth.view.render({ t: "Text", props: { text: "x", color: "red" } });\n'
    )
    report = check.run("plugin", folder)
    assert report.rules() == {"HC-VIEW"}, report.text()
    expected = "HC-VIEW src/main.js vth.view.render: prop at /props/color: `color` is not a field"
    assert expected in report.text()
    assert check.run("plugin", folder, static=True).findings == ()


@needs_node
@pytest.mark.parametrize(
    ("main", "message"),
    [
        (_STATUS, "draws no view within 2 s of starting"),
        (_STATUS + _VIEW + "setTimeout(function () { null.x; }, 20);\n", "uncaught error"),
        (
            _STATUS
            + _VIEW
            + 'vth["us" + "age"].summary({ group_by: "day" }).catch(function () {});\n',
            "calls usage.summary without the permission usage.read.",
        ),
        (
            _STATUS + 'vth.view.render({ t: "Button", key: "go", props: { label: "Go" } });\n',
            'did not answer the view.event {key: "go", value: true}',
        ),
        (
            _STATUS
            + _VIEW
            + 'var s = "o" + "k";\nvth.ui.setStatus({ state: s }).catch(function () {});\n',
            'calls vth.ui.setStatus with state "ok"',
        ),
        (
            _STATUS + "for (var i = 0; i < 12; i++) {\n  " + _VIEW.strip() + "\n}\n",
            "more than 10 times a second",
        ),
        (_STATUS + _VIEW + "while (true) {}\n", "does not answer the host's ping"),
        (
            _STATUS + _VIEW + 'self["fe" + "tch"]("rows.json").catch(function () {});\n',
            "calls fetch, which a worker plugin may not use here.",
        ),
    ],
    ids=["no-view", "crash", "permission", "event", "status", "rate", "blocked", "network"],
)
def test_the_worker_mock_host_reports_its_run(main: str, message: str, tmp_path: Path) -> None:
    report = check.run("plugin", _worker(tmp_path, main))
    assert report.rules() == {"CON-PLUGIN"}, report.text()
    assert message in report.text()


@needs_node
def test_a_worker_answers_a_select_and_reads_only_fixtures(tmp_path: Path) -> None:
    main = _STATUS + (
        "var group = 'day';\n"
        "function draw(rows) {\n"
        "  vth.view.render({ t: 'Stack', children: [\n"
        "    { t: 'Select', key: 'group', props: { label: 'By', value: group, options: [\n"
        "      { value: 'day', label: 'Day' }, { value: 'model', label: 'Model' }] } },\n"
        "    { t: 'Text', props: { text: rows + ' rows by ' + group } }] });\n"
        "}\n"
        "vth.view.onEvent(function (e) { group = e.value; load(); });\n"
        "function load() {\n"
        "  return vth.system.sample().then(function (s) { draw(s.disk.length); });\n"
        "}\n"
        "load();\n"
    )
    assert check.run("plugin", _worker(tmp_path, main)).findings == ()


def test_a_static_worker_finding_skips_the_mock_host(tmp_path: Path) -> None:
    folder = _worker(tmp_path, _STATUS + _VIEW + 'document.title = "x";\n')
    report = check.run("plugin", folder)
    assert report.rules() == {"HC-WORKER-DOM"}, report.text()
    assert "src/main.js:3 names document, which a worker does not have" in report.text()


@pytest.mark.parametrize(
    ("owner", "found"), [("kimnt93", {"HC-WORKER-BROKER"}), ("equitysi", set())]
)
def test_broker_read_in_a_worker_is_official_only_in_static_mode(
    owner: str, found: set[str], tmp_path: Path
) -> None:
    fixture = FIXTURES / "HC-WORKER-BROKER" / "good"
    folder = tmp_path / "page" / owner / "demo"
    shutil.copytree(check.materialize(fixture, tmp_path / "made")[1], folder)
    report = check.run("plugin", folder, static=True)
    assert report.rules() == found, report.text()
    assert ("broker.read is for official plugins only" in report.text()) == bool(found)


def test_a_worker_network_call_is_hc_net_and_never_js_net(tmp_path: Path) -> None:
    folder = _worker(tmp_path, _STATUS + _VIEW + 'fetch("rows.json");\n')
    report = check.run("plugin", folder, static=True)
    assert report.rules() == {"HC-NET"}, report.text()
    assert "uses fetch with an empty connect" in report.text()


def test_without_node_the_mock_host_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = _worker(tmp_path, _STATUS + _VIEW)
    monkeypatch.setattr(check_worker.shutil, "which", lambda _name: None)
    findings = check_worker.worker_contract(_subject(folder))
    assert [f.rule for f in findings] == ["CON-PLUGIN"]
    assert "node is not installed" in findings[0].message


def _subject(folder: Path) -> check.Subject:
    subject = check.Subject("plugin", folder, check._read(folder), owner="kimnt93", slug="demo")
    subject.versions = ("1.0.0",)
    subject.manifest_ok = True
    return subject


@pytest.mark.parametrize(
    ("code", "connect", "found"),
    [
        ("// document, window and fetch(x) in a comment\n", False, set()),
        ('var a = "document.title, import(x), importScripts(y)";\n', False, set()),
        ("var t = `window ${1}`; /* new Worker(x) */\n", False, set()),
        ("self.fetch(url);\n", False, {"HC-NET"}),
        ("fetch(url); new XMLHttpRequest(); new WebSocket(u); new EventSource(u);\n", True, set()),
        ("importScripts('a.js');\n", True, {"HC-NET"}),
        ("import('./a.js');\n", True, {"HC-NET"}),
        ("var w = new Worker(u);\n", True, {"HC-NET"}),
        ("var w = new SharedWorker(u);\n", True, {"HC-NET"}),
        ("navigator.sendBeacon(u, d);\n", True, {"HC-NET"}),
        ("var q = self.location.search;\n", True, {"HC-WORKER-DOM"}),
        ("node.innerHTML = x;\n", True, {"HC-WORKER-DOM"}),
        ("localStorage.setItem(k, v);\n", True, {"HC-WORKER-DOM"}),
        ("row.location.city;\nvar documents = 1;\n", True, set()),
        ("export const a = 1;\n", True, {"HC-WORKER-BUNDLE"}),
        ("import { a } from './a.js';\n", True, {"HC-WORKER-BUNDLE"}),
        ("var u = import.meta.url;\n", True, {"HC-WORKER-BUNDLE"}),
        ("var important = 1; exported(1);\n", True, set()),
    ],
)
def test_the_worker_text_rules(code: str, connect: bool, found: set[str]) -> None:
    findings = check_worker.worker_findings("src/main.js", code, connect=connect)
    assert {f.rule for f in findings} == found, findings


# ----------------------------------------------------------------------- the shipped JSON Schema


def _listing(base: str) -> dict[str, object]:
    image = {"sha256": "a" * 64, "bytes": 1000}
    return {
        "summary": "A short summary.",
        "tags": ["vth-community", "demo"],
        "license": "MIT",
        "support_url": "https://github.com/kimnt93/demo/issues",
        "cover": {"path": f"{base}/assets/cover.webp", **image},
        "screenshots": [
            {"path": f"{base}/assets/shot-{n}.webp", "alt": "A screen of the demo entry", **image}
            for n in (1, 2)
        ],
        "hosts": ["https://api.demo-feed.com"],
    }


def _catalog() -> dict[str, object]:
    commit = "b" * 40
    return {
        "schema": "vth.plugin.catalog.v1",
        "revision": 7,
        "generated_at": "2026-12-14T09:30:00Z",
        "plugins": [
            {
                "id": "kimnt93/demo", "owner": "kimnt93", "tier": "community", "name": "demo",
                "title": "Demo", "kind": "js", "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "folder": "plugins/kimnt93/demo/1.0.0"}],
                **_listing("plugins/kimnt93/demo"),
            },
            {
                "owner": "equitysi", "name": "binance-spot", "title": "Binance spot",
                "kind": "profile", "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "built_in": "binance_spot"}],
            },
            {
                "owner": "kimnt93", "name": "vn30", "title": "VN30 daily", "kind": "dataset",
                "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "folder": "datasets/kimnt93/vn30/1.0.0"}],
            },
            {
                "id": "kimnt93.ppo", "owner": "kimnt93", "slug": "ppo", "tier": "community",
                "name": "kimnt93.ppo", "title": "PPO", "kind": "execution",
                "folder": "execution/kimnt93.ppo", "latest": "1.0.0",
                "versions": [{"version": "1.0.0", "commit": commit}],
                "wheels": [
                    {
                        "file": "wheels/kimnt93.ppo/1.0.0/kimnt93_ppo-1.0.0-py3-none-any.whl",
                        "platform": "any", "sha256": "c" * 64, "bytes": 2048,
                    }
                ],
                **_listing("execution/kimnt93.ppo"),
            },
        ],
    }  # fmt: skip


def test_the_schema_and_the_parser_accept_a_catalog_of_every_kind_and_field() -> None:
    import jsonschema

    from vector_trading.extensions import catalog, manifest

    schema = manifest.load_plugin_schema()
    validator = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/catalog", "$defs": schema["$defs"]}
    )
    document = _catalog()
    plugin = json.dumps(
        {
            "schema": "vth.plugin.v1", "name": "demo", "title": "Demo", "version": "1.0.0",
            "entry": "index.html", "host_api": 1, "sends": "Nothing.",
        }
    )  # fmt: skip
    parsed = catalog.parse_catalog(
        json.dumps(document), source_id="community", revision="r1", manifest_of=lambda _f: plugin
    )
    assert [entry.id for entry in parsed.plugins] == [
        "kimnt93/demo", "equitysi/binance-spot", "kimnt93/vn30", "kimnt93.ppo",
    ]  # fmt: skip
    assert validator.is_valid(document), list(validator.iter_errors(document))[:1]
    for path, value in (
        (("plugins", 0, "tier"), "gold"),
        (("plugins", 0, "owner"), "Kim_nt"),
        (("plugins", 0, "cover", "path"), "https://img.example/x.webp"),
        (("plugins", 1, "versions", 0, "folder"), "profiles/equitysi/binance-spot/1.0.0"),
        (("plugins", 3, "wheels", 0, "bytes"), 16_000_000),
        (("plugins", 3, "extra"), 1),
        (("plugins", 0, "hosts"), ["api.demo-feed.com"]),
        (("revision",), 0),
    ):
        broken = json.loads(json.dumps(document))
        target = broken
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        assert not validator.is_valid(broken), path
