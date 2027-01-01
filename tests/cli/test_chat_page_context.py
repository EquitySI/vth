"""``vth chat send --context-url``: the page block reaches the harness prompt word and
``context_json`` only; the stored message stays as typed (Spec 29 section 6.3).

A fake ``claude`` records its argv and answers with the prompt word it received.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_chat_bots import _setup_bot_env
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.cli.main import app
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.chat.page_context import MAX_BLOCK_BYTES
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

__all__ = ["made_harnesses"]
pytestmark = pytest.mark.usefixtures("made_harnesses")

RUN = "aaaa1111bbbb2222"
ALPHA = """\
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="qa_trend", description="A trend alpha.")
def qa_trend(df: DataFrame, lookback: int = 20, trend_span: int = 50) -> Series:
{body}
    return df["close"] * 0.0
"""


@pytest.fixture
def pbt(home: Path) -> Callable[..., Out]:
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> Out:
        argv = list(args)
        idx = argv.index("--") if "--" in argv else len(argv)
        result = runner.invoke(app, [*argv[:idx], "--home", str(home), *argv[idx:]], input=input)
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


@pytest.fixture(autouse=True)
def _forget_alpha() -> Iterator[None]:
    yield
    registry.ALPHAS.pop("qa_trend", None)


def _seed(home: Path, body: str = "    pass") -> None:
    (home / "alphas" / "qa_trend.py").write_text(ALPHA.format(body=body), encoding="utf-8")
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    store = Store(settings.db_path)
    store.create_run(RUN, "backtest", {"alpha": "qa_trend"}, alpha="qa_trend", dataset="d1")
    store.finish_run(RUN, "succeeded", 5, metrics={"sharpe": -2.75})
    store.close()


def _db_rows(home: Path, query: str) -> list[tuple[Any, ...]]:
    with sqlite3.connect(home / "chat" / "chat.sqlite3") as conn:
        return conn.execute(query).fetchall()


def test_context_reaches_the_prompt_word_and_context_json_only(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    _seed(home)
    url = f"/alphas/qa_trend?run={RUN[:8]}"

    res = pbt(
        "chat",
        "send",
        "--json",
        "--new",
        "--bot",
        "analyst",
        "--context-url",
        url,
        "--",
        "new",
        "hi",
    )
    assert res.code == 0, res.stderr
    data = res.json()["data"]
    session_id = data["session"]["id"]

    rec = read_record()
    prompt = rec["prompt"]
    assert prompt.startswith("<vth-page-context>\n")
    assert f"url: {url}\n" in prompt
    assert "kind: alpha\n" in prompt
    assert f"run: {RUN} · backtest · succeeded" in prompt
    assert prompt.endswith("</vth-page-context>\n\nhi")
    assert rec["argv"][rec["argv"].index("-p") + 1] == prompt

    context = data["context"]
    assert context["url"] == url
    assert context["kind"] == "alpha"
    assert context["sent_to"] == "claude"
    assert context["redacted"] == 0
    assert context["truncated"] is False
    assert context["bytes"] == len(prompt.removesuffix("\n\nhi").encode())
    assert context["summary"][0].startswith("alpha: qa_trend")
    assert "text" not in context
    assert data["message"]["content"] == prompt  # the fake echoes what it was given

    # stored: the user message is the typed text, and the block sits beside it
    show = pbt("chat", "sessions", "show", "--json", "--", session_id).json()["data"]
    user = next(m for m in show["messages"] if m["role"] == "user")
    assert user["content"] == "hi"
    assert user["context"]["url"] == url
    assert user["context"]["ids"] == {"alpha": "qa_trend", "run": RUN}
    assert user["context"]["sent_to"] == "claude"
    assert user["context"]["text"] == prompt.removesuffix("\n\nhi")
    assistant = next(m for m in show["messages"] if m["role"] == "assistant")
    assert assistant["context"] is None

    # the block is in no stored content
    rows = _db_rows(home, "SELECT role, content, context_json FROM messages ORDER BY created_at")
    assert [r[0] for r in rows] == ["user", "assistant"]
    assert rows[0][1] == "hi"
    assert rows[0][2] is not None
    assert "<vth-page-context>" not in rows[0][1]
    assert rows[1][2] is None
    search = pbt("chat", "search", "vth-page-context", "--json")
    assert all("<vth-page-context>" not in h["content"] for h in search.json()["data"]["items"][:0])
    assert _db_rows(
        home,
        "SELECT count(*) FROM messages WHERE content LIKE '%<vth-page-context>%' AND role='user'",
    ) == [(0,)]


def test_an_existing_session_and_a_prompt_starting_with_a_dash(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    _seed(home)
    first = pbt("chat", "send", "--json", "--new", "--bot", "analyst", "--", "new", "plain")
    session_id = first.json()["data"]["session"]["id"]
    assert "context" not in first.json()["data"]
    assert not read_record()["prompt"].startswith("<vth-page-context>")

    res = pbt(
        "chat", "send", "--json", "--context-url", "/runs/" + RUN[:8], "--", session_id, "- item"
    )
    assert res.code == 0, res.stderr
    prompt = read_record()["prompt"]
    assert prompt.startswith("<vth-page-context>\n")
    assert prompt.endswith("\n\n- item")
    show = pbt("chat", "sessions", "show", "--json", "--", session_id).json()["data"]
    users = [m for m in show["messages"] if m["role"] == "user"]
    assert [m["content"] for m in users] == ["plain", "- item"]
    assert users[0]["context"] is None
    assert users[1]["context"]["kind"] == "run"


def test_without_context_url_nothing_changes(pbt: Callable[..., Out], home: Path) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    res = pbt("chat", "send", "--ndjson", "--new", "--bot", "analyst", "--", "new", "hello")
    assert res.code == 0, res.stderr
    assert read_record()["prompt"] == "hello"
    lines = res.lines()
    start = next(e for e in lines if e.get("event") == "start" and "session" in e)
    assert "context" not in start
    result = next(e for e in lines if e.get("event") == "result")
    assert "context" not in result["data"]


def test_ndjson_start_event_carries_the_context(pbt: Callable[..., Out], home: Path) -> None:
    _bot_store, _record_file, _read = _setup_bot_env(pbt, home)
    _seed(home)
    res = pbt(
        "chat", "send", "--ndjson", "--new", "--bot", "analyst",
        "--context-url", "/alphas/qa_trend", "--", "new", "why?",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    lines = res.lines()
    start = next(e for e in lines if e.get("event") == "start" and "session" in e)
    assert start["context"]["url"] == "/alphas/qa_trend"
    assert start["context"]["kind"] == "alpha"
    assert start["context"]["sent_to"] == "claude"
    result = next(e for e in lines if e.get("event") == "result")
    assert result["data"]["context"] == start["context"]


def test_a_bad_url_stores_and_sends_nothing(pbt: Callable[..., Out], home: Path) -> None:
    _bot_store, record_file, _read = _setup_bot_env(pbt, home)
    for url in ("http://x/alphas/a", "/a/../b", "/" + "a" * 8000, "/a\x00b", "alphas"):
        res = pbt(
            "chat",
            "send",
            "--json",
            "--new",
            "--bot",
            "analyst",
            "--context-url",
            url,
            "--",
            "new",
            "hi",
        )
        assert res.code == 1, url
        assert res.json()["error"]["code"] == "CONFIG_ERROR"
    assert not record_file.exists()
    assert not (home / "chat" / "chat.sqlite3").exists() or (
        _db_rows(home, "SELECT count(*) FROM sessions") == [(0,)]
        and _db_rows(home, "SELECT count(*) FROM messages") == [(0,)]
    )


def test_a_dataset_address_with_a_view_and_a_filter_reaches_the_harness(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    bars = (
        "datetime,symbol,open,high,low,close,volume\n"
        "2026-01-01T00:00:00Z,BTCUSDT,71234.5,71999.5,70001.5,71555.5,4242.5\n"
        "2026-01-02T00:00:00Z,BTCUSDT,71234.5,71999.5,70001.5,71555.5,4242.5\n"
    )
    imported = pbt(
        "data", "import", "-", "--filename", "bars.csv", "--id", "majors",
        "--source", "binance", "--market", "spot-usdt", input=bars,
    )  # fmt: skip
    assert imported.code == 0, imported.stderr
    url = "/datasets/majors?view=table&symbols=BTCUSDT&filter=close%3Agt%3A100"

    res = pbt(
        "chat", "send", "--json", "--new", "--bot", "analyst",
        "--context-url", url, "--", "new", "what is this?",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    prompt = read_record()["prompt"]
    lines = prompt.splitlines()
    assert f"url: {url}" in lines
    assert "kind: dataset" in lines
    assert "id: majors" in lines
    assert "market: spot-usdt" in lines
    assert "venues: binance spot-usdt" in lines
    assert "view: table" in lines
    assert "symbols: BTCUSDT" in lines
    assert "filter: close gt 100" in lines
    assert "71555.5" not in prompt
    assert "4242.5" not in prompt
    assert str(home) not in prompt
    assert res.json()["data"]["context"]["url"] == url


def test_the_account_of_the_account_center_never_reaches_the_harness(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    res = pbt(
        "chat", "send", "--json", "--new", "--bot", "analyst", "--context-url",
        "/connectors?account=binance%3Amain&%61ccount=okx%3Asub", "--", "new", "hi",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    rec = read_record()
    block = rec["prompt"].removesuffix("\n\nhi")
    assert block.splitlines()[2:-1] == ["url: /connectors", "kind: page"]
    sent = json.dumps(rec["argv"])
    assert "binance" not in sent
    assert "okx" not in sent
    assert "account" not in block
    assert res.json()["data"]["context"]["url"] == "/connectors"
    stored = " ".join(str(r) for r in _db_rows(home, "SELECT context_json FROM messages"))
    assert "binance" not in stored


def test_the_block_fits_the_claude_argv_for_a_huge_source(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    _seed(home, body="\n".join(f"    value_{i} = {i}  # {'x' * 60}" for i in range(2000)))
    res = pbt(
        "chat", "send", "--json", "--new", "--bot", "analyst",
        "--context-url", "/alphas/qa_trend", "--", "new", "short question",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    rec = read_record()
    word = rec["argv"][rec["argv"].index("-p") + 1]
    block = word.removesuffix("\n\nshort question")
    assert len(block.encode()) <= MAX_BLOCK_BYTES
    assert len(word.encode()) <= MAX_BLOCK_BYTES + len("\n\nshort question")
    context = res.json()["data"]["context"]
    assert context["truncated"] is True
    assert context["bytes"] == len(block.encode())
    assert sum(len(a.encode()) + 1 for a in rec["argv"]) < 32_000


def test_secret_lines_never_reach_the_harness_or_the_store(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    _seed(home, body='    api_key = "hunter2hunter2"\n    other = "sk-live-0123456789"\n    ok = 1')
    res = pbt(
        "chat", "send", "--json", "--new", "--bot", "analyst",
        "--context-url", "/alphas/qa_trend", "--", "new", "hi",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    prompt = read_record()["prompt"]
    assert "hunter2" not in prompt
    assert "sk-live" not in prompt
    assert res.json()["data"]["context"]["redacted"] == 2
    stored = " ".join(str(r[0]) for r in _db_rows(home, "SELECT context_json FROM messages"))
    assert "hunter2" not in stored
    assert "sk-live" not in stored


def test_the_gateway_gives_the_same_result_and_a_phone_may_not_send_context(
    pbt: Callable[..., Out], home: Path
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    _seed(home)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    url = f"/alphas/qa_trend?run={RUN[:8]}"

    cli = pbt(
        "chat",
        "send",
        "--json",
        "--new",
        "--bot",
        "analyst",
        "--context-url",
        url,
        "--",
        "new",
        "q",
    )
    cli_prompt = read_record()["prompt"]
    cli_context = cli.json()["data"]["context"]

    local_app = create_app(settings)
    with TestClient(local_app) as client:
        stream = client.post(
            "/api/v1/cli/stream",
            json={
                "argv": ["chat", "send", "--ndjson", "--new", "--bot", "analyst",
                         "--context-url", url, "--", "new", "-"],
                "stdin": "q",
            },
        )  # fmt: skip
        assert stream.status_code == 200
        events = [json.loads(x) for x in stream.text.splitlines() if x.strip()]
        start = next(e for e in events if e.get("event") == "start" and "session" in e)
        result = next(e for e in events if e.get("event") == "result")
        assert start["context"] == cli_context
        assert result["data"]["context"] == cli_context
        assert read_record()["prompt"] == cli_prompt

        plain = client.post(
            "/api/v1/cli",
            json={
                "argv": [
                    "chat",
                    "send",
                    "--new",
                    "--bot",
                    "analyst",
                    "--context-url",
                    url,
                    "--",
                    "new",
                    "q",
                ]
            },
        )
        assert plain.status_code == 200
        assert plain.json()["data"]["context"] == cli_context

    cfg = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    remote_app = create_app(settings, remote=cfg)
    with TestClient(remote_app) as client:
        state: RemoteState = remote_app.state.remote
        code = state.store.create_code(ttl_seconds=300)
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "Phone", "platform": "ios"},
        )
        headers = {"Authorization": f"Bearer {paired.json()['token']}"}
        before = _db_rows(home, "SELECT count(*) FROM messages")
        for path in ("/api/v1/cli", "/api/v1/cli/stream"):
            refused = client.post(
                path,
                headers=headers,
                json={"argv": ["chat", "send", "--new", "--bot", "analyst",
                               "--context-url", url, "--", "new", "q"]},
            )  # fmt: skip
            assert refused.status_code == 403, path
        assert _db_rows(home, "SELECT count(*) FROM messages") == before


@pytest.mark.parametrize(
    ("url", "kind", "line"),
    [
        (f"/research/alphas/qa_trend?run={RUN[:8]}", "alpha", f"run: {RUN} · backtest"),
        (f"/research/runs/{RUN}", "run", f"run: {RUN} · backtest"),
        ("/agents/analyst", "bot", "bot: analyst"),
        ("/schedules", "schedules", "schedules ("),
    ],
)
def test_the_new_page_tree_sends_the_lines_of_its_object(
    pbt: Callable[..., Out], home: Path, url: str, kind: str, line: str
) -> None:
    _bot_store, _record_file, read_record = _setup_bot_env(pbt, home)
    _seed(home)
    res = pbt(
        "chat", "send", "--json", "--new", "--bot", "analyst", "--context-url", url, "--", "hi",
    )  # fmt: skip
    assert res.code == 0, res.stderr
    prompt = read_record()["prompt"]
    assert f"url: {url}\n" in prompt and f"kind: {kind}\n" in prompt
    assert line in prompt
    assert res.json()["data"]["context"]["kind"] == kind
