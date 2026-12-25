"""Tests for reasoning level queries, flag construction, and store migration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers import (
    agy,
    base,
    claude,
    codex,
    omp,
    opencode,
    qwen,
)
from vector_trading.services.chat.store import ChatStore


def test_driver_reasoning_levels_static() -> None:
    agy_drv = agy.AntigravityDriver().reasoning_levels("/bin/agy")
    assert agy_drv.source == "static"
    assert "low" in agy_drv.items
    assert "high" in agy_drv.items

    claude_drv = claude.ClaudeDriver().reasoning_levels("/bin/claude")
    assert claude_drv.source == "static"
    assert "medium" in claude_drv.items

    omp_drv = omp.OmpDriver().reasoning_levels("/bin/omp")
    assert omp_drv.source == "static"
    assert "off" in omp_drv.items
    assert "auto" in omp_drv.items

    opencode_drv = opencode.OpencodeDriver().reasoning_levels("/bin/opencode")
    assert opencode_drv.source == "static"
    assert opencode_drv.items == ["low", "medium", "high"]

    qwen_drv = qwen.QwenDriver().reasoning_levels("/bin/qwen")
    assert qwen_drv.source == "static"
    assert qwen_drv.items == []


def test_codex_reasoning_levels_per_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    driver = codex.CodexDriver()
    mock_models = [
        base.ModelInfo(
            id="gpt-5",
            name="GPT 5",
            reasoning_levels=["minimal", "max"],
        )
    ]
    monkeypatch.setattr(
        driver,
        "list_models",
        lambda *args, **kwargs: base.ListResult(items=mock_models, source="live"),
    )

    res_model = driver.reasoning_levels("/bin/codex", model="gpt-5")
    assert res_model.source == "live"
    assert res_model.items == ["minimal", "max"]

    res_unknown = driver.reasoning_levels("/bin/codex", model="other")
    assert res_unknown.source == "live"
    assert res_unknown.items == list(codex.DEFAULT_CODEX_REASONING)


def test_argv_construction_reasoning_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_argv: list[str] = []

    class DummyProc:
        def __init__(self, argv: list[str]) -> None:
            captured_argv.clear()
            captured_argv.extend(argv)
            self.stdout = iter([])
            self.stderr = iter([])
            self.poll = lambda: 0
            self.returncode = 0
            self.pid = 9999

        def wait(self, timeout: float | None = None) -> int:
            return 0

    # 1. Antigravity: --effort <level>
    monkeypatch.setattr(agy.subprocess, "Popen", lambda a, **kw: DummyProc(a))
    agy_drv = agy.AntigravityDriver()
    req_agy = base.SendRequest(prompt="hello", session_id="s1", reasoning="high")
    list(agy_drv.send("/bin/agy", req_agy))
    assert "--effort" in captured_argv
    idx_agy = captured_argv.index("--effort")
    assert captured_argv[idx_agy + 1] == "high"

    # Without reasoning -> no --effort
    list(agy_drv.send("/bin/agy", base.SendRequest(prompt="hello", session_id="s1")))
    assert "--effort" not in captured_argv

    # 2. Claude: --effort <level>
    monkeypatch.setattr(claude.subprocess, "Popen", lambda a, **kw: DummyProc(a))
    claude_drv = claude.ClaudeDriver()
    req_claude = base.SendRequest(prompt="hello", session_id="s1", reasoning="low")
    list(claude_drv.send("/bin/claude", req_claude))
    assert "--effort" in captured_argv
    idx_claude = captured_argv.index("--effort")
    assert captured_argv[idx_claude + 1] == "low"

    # 3. Codex: -c model_reasoning_effort="<level>"
    monkeypatch.setattr(codex.subprocess, "Popen", lambda a, **kw: DummyProc(a))
    codex_drv = codex.CodexDriver()
    req_codex = base.SendRequest(prompt="hello", session_id="s1", reasoning="medium")
    list(codex_drv.send("/bin/codex", req_codex))
    assert "-c" in captured_argv
    assert 'model_reasoning_effort="medium"' in captured_argv

    # 4. Omp: --thinking=<level>
    monkeypatch.setattr(omp.subprocess, "Popen", lambda a, **kw: DummyProc(a))
    omp_drv = omp.OmpDriver()
    req_omp = base.SendRequest(prompt="hello", session_id="s1", reasoning="xhigh")
    list(omp_drv.send("/bin/omp", req_omp))
    assert any(a == "--thinking=xhigh" for a in captured_argv)

    # 5. Opencode: model#<variant>
    monkeypatch.setattr(opencode.subprocess, "Popen", lambda a, **kw: DummyProc(a))
    opencode_drv = opencode.OpencodeDriver()
    req_opencode = base.SendRequest(
        prompt="hello",
        session_id="s1",
        model="anthropic/claude-3-7-sonnet",
        reasoning="high",
    )
    list(opencode_drv.send("/bin/opencode", req_opencode))
    assert "--model" in captured_argv
    idx_open = captured_argv.index("--model")
    assert captured_argv[idx_open + 1] == "anthropic/claude-3-7-sonnet#high"

    # 6. Qwen Code has no flag for it: the turn is refused before the program starts
    monkeypatch.setattr(qwen.subprocess, "Popen", lambda a, **kw: DummyProc(a))
    qwen_drv = qwen.QwenDriver()
    req_qwen = base.SendRequest(prompt="hello", session_id="s1", reasoning="high")
    captured_argv.clear()
    with pytest.raises(ConfigError, match="Qwen Code has no reasoning level"):
        list(qwen_drv.send("/bin/qwen", req_qwen))
    assert captured_argv == []
    list(qwen_drv.send("/bin/qwen", base.SendRequest(prompt="hello", session_id="s1")))
    assert "--effort" not in captured_argv


def test_sqlite_store_migration_adds_reasoning(tmp_path: Path) -> None:
    db_path = tmp_path / "chat_legacy.sqlite3"

    # 1. Create legacy schema without reasoning column
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            harness TEXT NOT NULL,
            model TEXT NOT NULL,
            conversation_id TEXT,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            usage TEXT
        );
        INSERT INTO sessions VALUES (
            's_old', 'agy', 'gemini-3.8-flash-low', NULL, 'Old Session',
            '2026-11-20T10:00:00Z', '2026-11-20T10:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    # 2. Open store with new code (triggers safe migration)
    store = ChatStore(db_path)

    # Verify column was added
    conn2 = sqlite3.connect(str(db_path))
    cursor = conn2.execute("PRAGMA table_info(sessions);")
    columns = [row[1] for row in cursor.fetchall()]
    conn2.close()
    assert "reasoning" in columns

    # 3. Read legacy session
    old_session = store.get_session("s_old")
    assert old_session is not None
    assert old_session.id == "s_old"
    assert old_session.reasoning is None

    # 4. Update legacy session with reasoning
    store.update_session(old_session.id, reasoning="high")
    updated = store.get_session("s_old")
    assert updated is not None
    assert updated.reasoning == "high"

    # 5. Create new session with reasoning
    new_sess = store.create_session(
        harness="agy",
        model="gemini-3.8-flash-high",
        title="New Session",
        reasoning="medium",
    )
    assert new_sess.reasoning == "medium"
    fetched = store.get_session(new_sess.id)
    assert fetched is not None
    assert fetched.reasoning == "medium"
