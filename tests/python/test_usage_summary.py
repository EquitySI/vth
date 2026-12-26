"""The usage summary and ``GET /api/v1/usage/summary`` (Spec 41 section 8.6, host API 2).

The summary reads only the token and cost figures, the harness, the model and the time of the stored answers.
The tests store turns whose text, title and ids hold marker words and prove that none of them is read, and
that a figure a harness did not report stays unknown (``None``, ``cost_known`` false), never 0.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.extensions import ids
from vector_trading.server.app import create_app
from vector_trading.services import js_plugins, usage_summary
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.store import ChatStore
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
SECRETS = ("SECRET-TEXT", "SECRET-TITLE", "SECRET-PROMPT")


def stamp(day: str, time: str = "12:00:00") -> datetime:
    return datetime.fromisoformat(f"{day}T{time}+00:00")


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture
def store(home: Path) -> ChatStore:
    return ChatStore(get_db_path(home))


def turn(
    store: ChatStore,
    day: str,
    usage: dict[str, Any] | None,
    harness: str | None = "claude",
    model: str | None = "opus",
    session: str | None = None,
) -> str:
    """One stored answer on ``day`` (UTC), with the marker words in everything the summary must not read."""
    if session is None:
        session = store.create_session(
            harness or "claude", model or "none", title="SECRET-TITLE"
        ).id
    message = store.add_message(
        session, "assistant", "SECRET-TEXT", usage=usage, harness=harness, model=model
    )
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE messages SET created_at = ? WHERE id = ?;",
            (stamp(day).isoformat(), message.id),
        )
    return session


def rows(store: ChatStore, group_by: str, **kwargs: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = usage_summary.summary(store.db_path, group_by, **kwargs)["rows"]
    return out


# ---------------------------------------------------------------------- grouping and sums


def test_rows_are_grouped_by_harness_and_summed(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": 100, "output_tokens": 10, "total_cost_usd": 0.5})
    turn(store, "2026-03-02", {"input_tokens": 50, "output_tokens": 5, "total_cost_usd": 0.25})
    turn(
        store, "2026-03-02", {"input_tokens": 7, "output_tokens": 3, "cost": 1.0}, "opencode", "m1"
    )
    assert rows(store, "harness") == [
        {
            "key": "claude", "turns": 2, "input_tokens": 150, "output_tokens": 15,
            "cache_tokens": None, "cost_usd": 0.75, "cost_known": True,
        },
        {
            "key": "opencode", "turns": 1, "input_tokens": 7, "output_tokens": 3,
            "cache_tokens": None, "cost_usd": 1.0, "cost_known": True,
        },
    ]  # fmt: skip


def test_a_summary_is_what_the_schema_of_the_wire_protocol_says(store: ChatStore) -> None:
    import jsonschema

    from vector_trading.extensions import manifest as manifest_module

    schema = manifest_module.load_plugin_schema()
    validator = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/usageSummary", "$defs": schema["$defs"]}
    )
    validator.validate(usage_summary.summary(store.db_path, "day"))
    turn(
        store, "2026-03-01", {"input_tokens": 10.7, "total_cost_usd": 0.5, "cached_input_tokens": 3}
    )
    turn(store, "2026-03-01", {"output_tokens": 2}, "codex", "m" * 300)
    for group in usage_summary.GROUPS:
        validator.validate(usage_summary.summary(store.db_path, group))


def test_rows_by_model_and_by_day(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": 1}, model="opus")
    turn(store, "2026-03-01", {"input_tokens": 2}, model="sonnet")
    turn(store, "2026-03-02", {"input_tokens": 4}, model="sonnet")
    assert {r["key"]: r["input_tokens"] for r in rows(store, "model")} == {"opus": 1, "sonnet": 6}
    assert [(r["key"], r["turns"]) for r in rows(store, "day")] == [
        ("2026-03-01", 2),
        ("2026-03-02", 1),
    ]


def test_a_day_is_the_utc_day(store: ChatStore) -> None:
    late = datetime(2026, 3, 1, 23, 30, tzinfo=UTC)
    session = store.create_session("claude", "opus").id
    message = store.add_message(session, "assistant", "x", usage={"input_tokens": 1})
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE messages SET created_at = ? WHERE id = ?;",
            (late.astimezone(timezone_plus_7()).isoformat(), message.id),
        )
    assert [r["key"] for r in rows(store, "day")] == ["2026-03-01"]


def timezone_plus_7() -> Any:
    from datetime import timezone

    return timezone(timedelta(hours=7))


def test_the_names_the_harnesses_use_for_cache_and_cost_are_read(store: ChatStore) -> None:
    turn(  # claude: the CLI's own names
        store, "2026-03-01",
        {
            "input_tokens": 10, "output_tokens": 2, "cache_creation_input_tokens": 100,
            "cache_read_input_tokens": 1000, "total_cost_usd": 0.01,
        },
    )  # fmt: skip
    turn(  # opencode and pi: vth's own names
        store, "2026-03-01",
        {"input_tokens": 1, "cache_read_tokens": 5, "cache_write_tokens": 6, "cost": 0.02},
    )  # fmt: skip
    (row,) = rows(store, "day")
    assert row["turns"] == 2
    assert (row["input_tokens"], row["output_tokens"]) == (11, 2)
    assert row["cache_tokens"] == 1111
    assert row["cost_usd"] == pytest.approx(0.03)
    assert row["cost_known"] is True


# ---------------------------------------------------------------------- unknown is not 0


def test_a_harness_that_reports_no_cost_is_unknown_not_zero(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": 10, "output_tokens": 1}, "codex", "gpt")
    (row,) = rows(store, "harness")
    assert row["cost_usd"] is None
    assert row["cost_known"] is False
    assert row["cache_tokens"] is None


def test_a_group_with_one_turn_of_unknown_cost_is_not_known(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": 1, "total_cost_usd": 0.5})
    turn(store, "2026-03-01", {"input_tokens": 1})
    (row,) = rows(store, "harness")
    assert row["turns"] == 2
    assert row["cost_known"] is False


def test_a_figure_that_is_not_a_number_is_unknown(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": "many", "output_tokens": True, "cost": None})
    turn(store, "2026-03-01", {"input_tokens": -5, "output_tokens": float("nan")})
    (row,) = rows(store, "harness")
    assert (row["input_tokens"], row["output_tokens"], row["cost_usd"]) == (None, None, None)
    assert row["turns"] == 2


def test_a_turn_without_a_model_or_harness_is_grouped_as_unknown(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": 3}, harness=None, model=None)
    assert [r["key"] for r in rows(store, "model")] == ["unknown"]
    assert [r["key"] for r in rows(store, "harness")] == ["unknown"]


def test_a_stored_usage_that_is_not_json_counts_as_a_turn_with_nothing_known(
    store: ChatStore,
) -> None:
    turn(store, "2026-03-01", {"input_tokens": 3})
    with sqlite3.connect(store.db_path) as conn:
        conn.execute("UPDATE messages SET usage = 'not json';")
    (row,) = rows(store, "harness")
    assert (row["turns"], row["input_tokens"], row["cost_known"]) == (1, None, False)


def test_messages_without_a_usage_are_not_turns(store: ChatStore) -> None:
    turn(store, "2026-03-01", None)
    assert rows(store, "harness") == []


# ---------------------------------------------------------------------- the time window


def test_since_is_included_and_until_is_excluded(store: ChatStore) -> None:
    for day in ("2026-03-01", "2026-03-02", "2026-03-03"):
        turn(store, day, {"input_tokens": 1})
    since = stamp("2026-03-02", "12:00:00")
    until = stamp("2026-03-03", "12:00:00")
    assert [r["key"] for r in rows(store, "day", since=since)] == ["2026-03-02", "2026-03-03"]
    assert [r["key"] for r in rows(store, "day", until=until)] == ["2026-03-01", "2026-03-02"]
    assert [r["key"] for r in rows(store, "day", since=since, until=until)] == ["2026-03-02"]


def test_at_most_400_rows_and_a_day_list_keeps_the_latest_days(store: ChatStore) -> None:
    session = store.create_session("claude", "opus").id
    start = datetime(2025, 1, 1, tzinfo=UTC)
    with sqlite3.connect(store.db_path) as conn:
        for index in range(450):
            when = (start + timedelta(days=index)).isoformat()
            conn.execute(
                "INSERT INTO messages (id, session_id, role, content, created_at, usage) "
                "VALUES (?, ?, 'assistant', 'x', ?, ?);",
                (f"m{index}", session, when, json.dumps({"input_tokens": 1})),
            )
    found = rows(store, "day")
    assert len(found) == usage_summary.MAX_ROWS == 400
    assert found[-1]["key"] == (start + timedelta(days=449)).date().isoformat()
    assert found[0]["key"] == (start + timedelta(days=50)).date().isoformat()


def test_a_bad_group_by_or_time_is_invalid(store: ChatStore) -> None:
    with pytest.raises(usage_summary.Invalid):
        usage_summary.summary(store.db_path, "session")
    for text in ("2026-03-01", "2026-03-01T00:00:00", "2026-03-01T00:00:00+07:00", "yesterday"):
        with pytest.raises(usage_summary.Invalid):
            usage_summary.parse_time(text, "since")
    assert usage_summary.parse_time("2026-03-01T00:00:00Z", "since") == stamp(
        "2026-03-01", "00:00:00"
    )


# ---------------------------------------------------------------------- revision


def test_the_revision_changes_when_a_turn_is_stored(store: ChatStore) -> None:
    empty = usage_summary.summary(store.db_path, "day")["revision"]
    turn(store, "2026-03-01", {"input_tokens": 1})
    one = usage_summary.summary(store.db_path, "day")["revision"]
    turn(store, "2026-03-01", {"input_tokens": 1})
    two = usage_summary.summary(store.db_path, "day")["revision"]
    assert len({empty, one, two}) == 3
    # The same data is the same revision, whatever the window or the grouping.
    assert (
        usage_summary.summary(store.db_path, "model", since=stamp("2030-01-01"))["revision"] == two
    )


def test_no_database_is_an_empty_summary(tmp_path: Path) -> None:
    missing = tmp_path / "chat" / "chat.sqlite3"
    assert usage_summary.summary(missing, "day") == {"rows": [], "revision": "0"}
    assert not missing.parent.exists()


def test_a_database_that_is_not_a_chat_store_is_an_empty_summary(tmp_path: Path) -> None:
    path = tmp_path / "other.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE messages (id TEXT);")
    assert usage_summary.summary(path, "day") == {"rows": [], "revision": "0"}
    path.write_bytes(b"this is not sqlite at all, not even close" * 10)
    assert usage_summary.summary(path, "day") == {"rows": [], "revision": "0"}


# ---------------------------------------------------------------------- what is never read


def test_no_text_title_or_id_is_read_or_returned(
    store: ChatStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = turn(store, "2026-03-01", {"input_tokens": 5, "total_cost_usd": 0.1})
    turn(store, "2026-03-01", {"input_tokens": 5}, session=session)
    with sqlite3.connect(store.db_path) as conn:
        message_ids = [row[0] for row in conn.execute("SELECT id FROM messages;")]
    statements: list[str] = []
    real = sqlite3.connect

    def spying(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        conn = real(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", spying)
    result = [usage_summary.summary(store.db_path, group) for group in usage_summary.GROUPS]
    monkeypatch.undo()
    text = json.dumps(result)
    for secret in (*SECRETS, session, *message_ids):
        assert secret not in text
    assert statements
    for statement in statements:
        lowered = statement.lower()
        assert "content" not in lowered
        assert "title" not in lowered
        assert "sessions" not in lowered
        assert "select *" not in lowered
        assert "session_id" not in lowered
        assert "context_json" not in lowered
        assert " id" not in lowered.replace("pragma table_info(messages)", "")


def test_the_database_is_not_changed_by_a_read(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": 5})
    before = store.db_path.read_bytes()
    usage_summary.summary(store.db_path, "day")
    assert store.db_path.read_bytes() == before


def test_the_database_cannot_be_written_through_the_reader(store: ChatStore) -> None:
    turn(store, "2026-03-01", {"input_tokens": 5})
    source = Path(usage_summary.__file__).read_text(encoding="utf-8")
    assert "mode=ro" in source
    for word in ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE"):
        assert word not in source


# ---------------------------------------------------------------------- the route


def manifest(name: str = "cost", **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": "vth.plugin.v1",
        "name": name,
        "title": "Cost",
        "version": "1.0.0",
        "entry": "index.html",
        "host_api": 2,
        "permissions": ["usage.read"],
        "connect": [],
        "sends": "Nothing leaves the machine.",
    }
    body.update(extra)
    return body


def put(root: Path, name: str = "cost", **extra: Any) -> None:
    folder = root / name / "folder"
    folder.mkdir(parents=True)
    (folder / "vth-plugin.json").write_text(json.dumps(manifest(name, **extra)), encoding="utf-8")
    (folder / "index.html").write_text(
        "<!doctype html><html><head></head></html>", encoding="utf-8"
    )


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "plugins-js"
    folder.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(folder))
    return folder


@pytest.fixture
def client(home: Path, root: Path) -> Iterator[TestClient]:
    for name in ("data", "alphas", "profiles"):
        (home / name).mkdir(parents=True)
    settings: Settings = load_settings({"VT_HOME": str(home)}).ensure()
    with TestClient(create_app(settings, web_dist=None), headers=HEADERS) as started:
        yield started


def test_the_route_answers_the_summary_for_a_plugin_with_usage_read(
    root: Path, client: TestClient, store: ChatStore
) -> None:
    put(root)
    turn(store, "2026-03-01", {"input_tokens": 9, "output_tokens": 1, "total_cost_usd": 0.3})
    answer = client.get(
        "/api/v1/usage/summary", params={"plugin": "equitysi/cost", "group_by": "model"}
    )
    assert answer.status_code == 200
    body = answer.json()
    assert set(body) == {"rows", "revision"}
    assert body["rows"] == [
        {
            "key": "opus", "turns": 1, "input_tokens": 9, "output_tokens": 1,
            "cache_tokens": None, "cost_usd": 0.3, "cost_known": True,
        }
    ]  # fmt: skip
    for secret in SECRETS:
        assert secret not in answer.text


def test_a_turn_without_usage_changes_nothing_in_the_routes_answer(
    root: Path, client: TestClient, store: ChatStore
) -> None:
    """``unknown_turns`` is of ``vth usage summary`` alone."""
    put(root)
    turn(store, "2026-03-01", {"input_tokens": 9})
    params = {"plugin": "equitysi/cost", "group_by": "model"}
    before = client.get("/api/v1/usage/summary", params=params).json()
    turn(store, "2026-03-01", None)
    after = client.get("/api/v1/usage/summary", params=params).json()

    assert set(after) == {"rows", "revision"}
    assert after["rows"] == before["rows"]


def test_the_route_takes_the_time_window(root: Path, client: TestClient, store: ChatStore) -> None:
    put(root)
    turn(store, "2026-03-01", {"input_tokens": 1})
    turn(store, "2026-03-05", {"input_tokens": 1})
    answer = client.get(
        "/api/v1/usage/summary",
        params={
            "plugin": "equitysi/cost", "group_by": "day",
            "since": "2026-03-02T00:00:00Z", "until": "2026-03-09T00:00:00Z",
        },
    )  # fmt: skip
    assert [row["key"] for row in answer.json()["rows"]] == ["2026-03-05"]


@pytest.mark.parametrize(
    "params",
    [
        {"group_by": "session"},
        {"group_by": "day", "since": "2026-03-01"},
        {"group_by": "day", "until": "now"},
    ],
)
def test_a_bad_parameter_is_invalid(root: Path, client: TestClient, params: dict[str, str]) -> None:
    put(root)
    answer = client.get("/api/v1/usage/summary", params={"plugin": "equitysi/cost", **params})
    assert answer.status_code == 422
    assert answer.json()["error"]["kind"] == "INVALID"


@pytest.mark.parametrize(
    "extra",
    [
        {"host_api": 1, "permissions": ["market.read"], "connect": ["wss://stream.example.com"]},
        {"permissions": ["system.read"]},
        {"permissions": []},
    ],
)
def test_a_plugin_without_usage_read_is_refused(
    root: Path, client: TestClient, extra: dict[str, Any]
) -> None:
    put(root, **extra)
    answer = client.get(
        "/api/v1/usage/summary", params={"plugin": "equitysi/cost", "group_by": "day"}
    )
    assert answer.status_code == 403
    assert answer.json()["error"]["kind"] == "PERMISSION"


def test_a_plugin_that_is_not_installed_is_not_found(client: TestClient) -> None:
    answer = client.get(
        "/api/v1/usage/summary", params={"plugin": "equitysi/nobody", "group_by": "day"}
    )
    assert answer.status_code == 404
    assert answer.json()["error"]["kind"] == "NOT_FOUND"


def test_a_new_install_has_no_chat_database_and_the_route_still_answers(
    root: Path, client: TestClient, home: Path
) -> None:
    put(root)
    assert not get_db_path(home).exists()
    answer = client.get(
        "/api/v1/usage/summary", params={"plugin": "equitysi/cost", "group_by": "day"}
    )
    assert answer.json() == {"rows": [], "revision": "0"}
    assert not get_db_path(home).exists()


def test_the_route_is_read_only(root: Path, client: TestClient) -> None:
    put(root)
    for method in ("post", "put", "delete", "patch"):
        answer = getattr(client, method)(
            "/api/v1/usage/summary", params={"plugin": "equitysi/cost", "group_by": "day"}
        )
        assert answer.status_code in (404, 405)


def test_a_bare_name_is_no_plugin_id(root: Path, client: TestClient) -> None:
    put(root)
    params = {"group_by": "day"}
    bare = client.get("/api/v1/usage/summary", params={"plugin": "cost", **params})
    full = client.get("/api/v1/usage/summary", params={"plugin": "vth/cost", **params})
    assert (bare.status_code, bare.json()["error"]["kind"]) == (422, "INVALID")
    assert full.status_code == 200


def test_a_plugin_of_another_owner_is_not_found(root: Path, client: TestClient) -> None:
    put(root)
    answer = client.get(
        "/api/v1/usage/summary", params={"plugin": "someone/cost", "group_by": "day"}
    )
    assert answer.status_code == 404


@pytest.mark.parametrize("plugin", ["vth/cost/extra", "/cost", "../cost", "Vth/cost", "vth//cost"])
def test_an_id_that_is_not_owner_slash_name_is_invalid(
    root: Path, client: TestClient, plugin: str
) -> None:
    put(root)
    answer = client.get("/api/v1/usage/summary", params={"plugin": plugin, "group_by": "day"})
    assert answer.status_code == 422
    assert answer.json()["error"]["kind"] == "INVALID"


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/usage/summary/cost",
        "/api/v1/usage/summary/vth/cost",
        "/api/v1/usage/vth/cost/summary",
    ],
)
def test_the_identity_is_never_a_path_segment(root: Path, client: TestClient, path: str) -> None:
    put(root)
    answer = client.get(path, params={"group_by": "day"})
    # Not an API route: the app's page fallback answers (HTML), never a summary.
    assert answer.status_code in (404, 405) or answer.headers["content-type"].startswith(
        "text/html"
    )
    assert '"rows"' not in answer.text


# ---------------------------------------------------------------------- the official owner only


def put_owned(root: Path, owner: str, name: str = "cost", **extra: Any) -> None:
    folder = root / owner / name / "folder"
    folder.mkdir(parents=True)
    (folder / "vth-plugin.json").write_text(json.dumps(manifest(name, **extra)), encoding="utf-8")
    (folder / "index.html").write_text(
        "<!doctype html><html><head></head></html>", encoding="utf-8"
    )


@pytest.mark.parametrize("plugin", ["equitysi/cost", "vth/cost"])
def test_a_plugin_of_the_official_owner_with_usage_read_is_allowed(
    root: Path, client: TestClient, store: ChatStore, plugin: str
) -> None:
    put_owned(root, ids.MAINTAINER_OWNER)
    turn(store, "2026-03-01", {"input_tokens": 9})
    answer = client.get("/api/v1/usage/summary", params={"plugin": plugin, "group_by": "day"})
    assert answer.status_code == 200
    assert [row["key"] for row in answer.json()["rows"]] == ["2026-03-01"]


@pytest.mark.parametrize("owner", ["someone", "equitysi-labs", "vth-community"])
def test_a_plugin_of_another_owner_with_usage_read_is_refused(
    root: Path, client: TestClient, store: ChatStore, owner: str
) -> None:
    put_owned(root, owner)
    turn(store, "2026-03-01", {"input_tokens": 9})
    answer = client.get(
        "/api/v1/usage/summary", params={"plugin": f"{owner}/cost", "group_by": "day"}
    )
    assert answer.status_code == 403
    assert answer.json()["error"]["kind"] == "PERMISSION"
    assert '"rows"' not in answer.text


@pytest.mark.parametrize(
    "plugin",
    ["someone/equitysi/cost", "equitysi/../someone/cost", "someone/../cost", "./cost"],
)
def test_a_path_style_identity_is_refused(root: Path, client: TestClient, plugin: str) -> None:
    put_owned(root, ids.MAINTAINER_OWNER)
    put_owned(root, "someone")
    answer = client.get("/api/v1/usage/summary", params={"plugin": plugin, "group_by": "day"})
    assert answer.status_code == 422
    assert answer.json()["error"]["kind"] == "INVALID"
    assert '"rows"' not in answer.text
