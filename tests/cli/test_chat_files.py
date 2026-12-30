"""``chat files add``, ``chat send --file`` and ``chat pictures`` (UX11-38).

A file a person attaches is copied from standard input into its session's folder: at most ten
files of 10 MiB each, of a type its bytes prove, under a plain name that stays inside the folder.
``chat send --file`` hands those files to the harness; only ``claude`` and ``codex`` take them.
Pictures an agent writes to the session's pictures folder are served as ``img:<id>`` in base64, up
to 2 MiB each. No file's content reaches a log, an error, the stored message or its items.
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import sqlite3
import stat
import struct
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from tests.cli.conftest import Out
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.services.chat import ChatStore, get_config_path, get_db_path
from vector_trading.services.chat import files as chat_files

MIB = 1024 * 1024
MARKER = "CONTENT-MARKER-7f3a9c"


def _png(width: int = 3, height: int = 2, size: int | None = None) -> bytes:
    head = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
    head += struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00" + b"\x00" * 4
    if size is None:
        return head + b"\x00\x00\x00\x00IEND\xaeB`\x82"
    return head + b"\x00" * (size - len(head))


PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
GIF = b"GIF89a" + struct.pack("<HH", 5, 4) + b"\x00" * 20
JPEG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    + b"\xff\xc0\x00\x11\x08"
    + struct.pack(">HH", 7, 9)
    + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9"
)
ELF = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 56


@pytest.fixture
def home(tmp_path: Path) -> Path:
    root = tmp_path / "home"
    (root / "alphas").mkdir(parents=True)
    return root


@pytest.fixture
def session(home: Path) -> str:
    return ChatStore(get_db_path(home)).create_session(harness="claude", model="haiku").id


def _run(home: Path, *args: str, input: bytes | str | None = None) -> Out:
    result = CliRunner().invoke(app, [*args, "--home", str(home), "--json"], input=input)
    return Out(result.exit_code, result.stdout, result.stderr)


def _add(home: Path, session: str, name: str, data: bytes | str, *extra: str) -> Out:
    return _run(home, "chat", "files", "add", session, "--name", name, *extra, "-", input=data)


def _code(out: Out) -> str:
    assert out.code != 0, out.stdout
    return str(out.json()["error"]["code"])


def _attached(home: Path, session: str) -> Path:
    return home / "chat" / "files" / session / "attached"


def _listed(home: Path, session: str) -> list[str]:
    folder = _attached(home, session)
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def _pictures(home: Path, session: str) -> Path:
    folder = home / "chat" / "files" / session / "pictures"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


# -- chat files add ----------------------------------------------------------------------------


def test_a_picture_is_copied_into_the_session_folder_private_to_the_user(
    home: Path, session: str
) -> None:
    out = _add(home, session, "chart.png", _png())
    assert out.code == 0, out.stdout
    data = out.json()["data"]
    assert data["session_id"] == session
    assert data["added"] is True
    assert data["file"] == {
        "name": "chart.png",
        "kind": "image",
        "mime": "image/png",
        "bytes": len(_png()),
        "sha256": data["file"]["sha256"],
    }
    assert [f["name"] for f in data["files"]] == ["chart.png"]
    stored = _attached(home, session) / "chart.png"
    assert stored.read_bytes() == _png()
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600
    for folder in (stored.parent, stored.parent.parent, stored.parent.parent.parent):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert [p.name for p in stored.parent.iterdir()] == ["chart.png"]


@pytest.mark.parametrize(
    ("name", "data", "kind", "mime"),
    [
        ("notes.md", "# Title\n\nsome text\n", "text", "text/markdown"),
        ("prices.csv", "date,close\n2026-01-02,10.5\n", "data", "text/csv"),
        ("rows.json", '{"a": [1, 2]}', "text", "application/json"),
        ("query.sql", "select 1;\n", "text", "application/sql"),
        ("chart.tsx", "export const x = 1;\n", "text", "text/x-typescript"),
        ("alpha.py", "def f(x):\n    return x\n", "text", "text/x-python"),
        ("report.pdf", PDF, "pdf", "application/pdf"),
        ("photo.jpeg", JPEG, "image", "image/jpeg"),
        ("photo.JPG", JPEG, "image", "image/jpeg"),
        ("anim.gif", GIF, "image", "image/gif"),
    ],
)
def test_known_types_are_taken(
    home: Path, session: str, name: str, data: bytes | str, kind: str, mime: str
) -> None:
    out = _add(home, session, name, data)
    assert out.code == 0, out.stdout
    assert (out.json()["data"]["file"]["kind"], out.json()["data"]["file"]["mime"]) == (kind, mime)


def test_the_eleventh_file_is_refused(home: Path, session: str) -> None:
    for index in range(chat_files.MAX_FILES):
        assert _add(home, session, f"n{index}.txt", f"note {index}\n").code == 0
    out = _add(home, session, "one-more.txt", "x\n")
    assert _code(out) == "CHAT_FILE_LIMIT"
    assert not (_attached(home, session) / "one-more.txt").exists()
    assert len(list(_attached(home, session).iterdir())) == chat_files.MAX_FILES


def test_a_file_of_exactly_10_mib_is_taken_and_one_byte_more_is_refused(
    home: Path, session: str
) -> None:
    assert chat_files.MAX_FILE_BYTES == 10 * MIB
    ok = _add(home, session, "big.txt", b"a" * (10 * MIB))
    assert ok.code == 0, ok.stdout[:500]
    assert (_attached(home, session) / "big.txt").stat().st_size == 10 * MIB

    over = _add(home, session, "bigger.txt", b"a" * (10 * MIB + 1))
    assert _code(over) == "CHAT_FILE_TOO_LARGE"
    assert sorted(p.name for p in _attached(home, session).iterdir()) == ["big.txt"]


def test_an_input_over_the_cap_is_not_read_to_its_end(home: Path, session: str) -> None:
    taken = 0

    def chunks() -> Iterator[bytes]:
        nonlocal taken
        for _ in range(1000):  # 64 MiB on offer
            taken += 64 * 1024
            yield b"a" * (64 * 1024)

    with pytest.raises(ConfigError) as caught:
        chat_files.add_file(home, session, "huge.txt", chunks())
    assert getattr(caught.value, "code", None) == "CHAT_FILE_TOO_LARGE"
    assert taken <= chat_files.MAX_FILE_BYTES + 2 * 64 * 1024
    assert list(_attached(home, session).iterdir()) == []


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("chart.png", ELF),
        ("chart.png", "just some text\n"),
        ("report.pdf", _png()),
        ("notes.txt", ELF),
        ("notes.txt", b"text with a \x00 byte\n"),
        ("notes.txt", b"\xff\xfe not utf-8"),
        ("rows.json", "not json at all\n"),
        ("empty.txt", b""),
    ],
)
def test_wrong_bytes_under_a_good_extension_are_refused(
    home: Path, session: str, name: str, data: bytes | str
) -> None:
    assert _code(_add(home, session, name, data)) == "CHAT_FILE_TYPE"
    assert _listed(home, session) == []


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("chart.txt", _png()),
        ("chart.pdf", _png()),
        ("report.png", PDF),
        ("tool.exe", ELF),
        ("tool", ELF),
        ("page.html", "<html><script>x()</script></html>"),
        ("drawing.svg", "<svg xmlns='http://www.w3.org/2000/svg'/>"),
        ("script.sh", "#!/bin/sh\necho hi\n"),
    ],
)
def test_a_good_file_under_a_wrong_or_unknown_extension_is_refused(
    home: Path, session: str, name: str, data: bytes | str
) -> None:
    assert _code(_add(home, session, name, data)) == "CHAT_FILE_TYPE"
    assert _listed(home, session) == []


@pytest.mark.parametrize(
    "name",
    [
        "../escape.txt",
        "../../escape.txt",
        "..",
        ".",
        "a/b.txt",
        "a\\b.txt",
        "/etc/passwd.txt",
        ".hidden.txt",
        "x\x00.txt",
        "line\nbreak.txt",
        "",
        "a..b.txt",
        "C:x.txt",
        "trailing.txt ",
        "x" * 200 + ".txt",
    ],
)
def test_a_name_that_could_leave_the_folder_is_refused(home: Path, session: str, name: str) -> None:
    out = _add(home, session, name, "text\n")
    assert out.code != 0
    if out.stdout.strip():
        assert out.json()["error"]["code"] == "CHAT_FILE_NAME"
    assert not (home / "escape.txt").exists()
    assert not (home / "chat" / "escape.txt").exists()
    assert _listed(home, session) == []


def test_a_symlink_in_the_folder_is_never_written_through(
    home: Path, session: str, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me\n")
    folder = _attached(home, session)
    assert _add(home, session, "first.txt", "first\n").code == 0
    (folder / "link.txt").symlink_to(outside)

    assert _code(_add(home, session, "link.txt", "overwrite\n")) == "CHAT_FILE_EXISTS"
    assert outside.read_text() == "keep me\n"


def test_a_session_folder_that_is_a_symlink_is_refused(
    home: Path, session: str, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    root = home / "chat" / "files"
    root.mkdir(parents=True)
    (root / session).symlink_to(elsewhere, target_is_directory=True)

    assert _add(home, session, "a.txt", "x\n").code != 0
    assert list(elsewhere.iterdir()) == []


def test_the_same_name_keeps_its_content(home: Path, session: str) -> None:
    assert _add(home, session, "notes.txt", "one\n").code == 0
    again = _add(home, session, "notes.txt", "one\n")
    assert again.code == 0
    assert again.json()["data"]["added"] is False

    other = _add(home, session, "notes.txt", "two\n")
    assert _code(other) == "CHAT_FILE_EXISTS"
    assert (_attached(home, session) / "notes.txt").read_text() == "one\n"
    assert sorted(p.name for p in _attached(home, session).iterdir()) == ["notes.txt"]


def test_an_unknown_session_and_a_path_source_are_refused(home: Path, session: str) -> None:
    assert _add(home, "s_nope", "a.txt", "x\n").code != 0
    assert not (home / "chat" / "files" / "s_nope").exists()
    out = _run(home, "chat", "files", "add", session, "--name", "a.txt", "/etc/hostname")
    assert out.code != 0
    assert not _attached(home, session).exists()


def test_base64_input_is_decoded(home: Path, session: str) -> None:
    out = _add(home, session, "chart.png", base64.b64encode(_png()).decode(), "--base64")
    assert out.code == 0, out.stdout
    assert (_attached(home, session) / "chart.png").read_bytes() == _png()
    assert _code(_add(home, session, "bad.png", "!!!not base64!!!", "--base64")) == "CHAT_FILE_TYPE"


def test_the_web_gateway_sends_a_picture_in_base64(home: Path, session: str) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services.settings import load_settings

    settings = load_settings({"VT_HOME": str(home)})
    argv = ["chat", "files", "add", session, "--name", "chart.png", "--base64", "-"]
    stdin = base64.b64encode(_png()).decode()
    with TestClient(create_app(settings, web_dist=home / "none")) as client:
        answer = client.post("/api/v1/cli", json={"argv": argv, "stdin": stdin})
    assert answer.json()["ok"] is True, answer.text
    assert (_attached(home, session) / "chart.png").read_bytes() == _png()


def test_sessions_delete_removes_the_session_folder(home: Path, session: str) -> None:
    assert _add(home, session, "a.txt", "x\n").code == 0
    assert _run(home, "chat", "sessions", "delete", session).code == 0
    assert not (home / "chat" / "files" / session).exists()


# -- chat pictures -----------------------------------------------------------------------------


def test_a_picture_round_trips_in_base64(home: Path, session: str) -> None:
    (_pictures(home, session) / "drawdown_1.png").write_bytes(_png(640, 480))
    (_pictures(home, session) / "bars.gif").write_bytes(GIF)
    (_pictures(home, session) / "photo.jpg").write_bytes(JPEG)

    listed = _run(home, "chat", "pictures", session)
    assert listed.code == 0, listed.stdout
    rows = listed.json()["data"]["pictures"]
    assert [(r["id"], r["ref"], r["state"]) for r in rows] == [
        ("bars", "img:bars", "ready"),
        ("drawdown_1", "img:drawdown_1", "ready"),
        ("photo", "img:photo", "ready"),
    ]
    assert all("base64" not in r for r in rows)

    out = _run(home, "chat", "pictures", session, "drawdown_1", "photo")
    assert out.code == 0, out.stdout
    first, second = out.json()["data"]["pictures"]
    assert first["ref"] == "img:drawdown_1"
    assert (first["mime"], first["width"], first["height"]) == ("image/png", 640, 480)
    assert base64.b64decode(first["base64"]) == _png(640, 480)
    assert (second["mime"], second["width"], second["height"]) == ("image/jpeg", 9, 7)


def test_a_picture_of_exactly_2_mib_is_served_and_one_byte_more_is_refused(
    home: Path, session: str
) -> None:
    assert chat_files.MAX_PICTURE_BYTES == 2 * MIB
    folder = _pictures(home, session)
    (folder / "edge.png").write_bytes(_png(size=2 * MIB))
    (folder / "over.png").write_bytes(_png(size=2 * MIB + 1))

    ok = _run(home, "chat", "pictures", session, "edge")
    assert ok.code == 0, ok.stdout[:300]
    assert len(base64.b64decode(ok.json()["data"]["pictures"][0]["base64"])) == 2 * MIB

    assert _code(_run(home, "chat", "pictures", session, "over")) == "CHAT_PICTURE_TOO_LARGE"
    states = {
        r["id"]: r["state"]
        for r in _run(home, "chat", "pictures", session).json()["data"]["pictures"]
    }
    assert states == {"edge": "ready", "over": "too_large"}


def test_only_pictures_of_the_session_folder_are_served(
    home: Path, session: str, tmp_path: Path
) -> None:
    folder = _pictures(home, session)
    (folder / "fake.png").write_bytes(PDF)
    (folder / "notes.txt").write_text("text\n")
    outside = tmp_path / "secret.png"
    outside.write_bytes(_png())
    (folder / "linked.png").symlink_to(outside)
    _attached(home, session).mkdir(parents=True)
    (_attached(home, session) / "mine.png").write_bytes(_png())

    assert _code(_run(home, "chat", "pictures", session, "fake")) == "CHAT_PICTURE_TYPE"
    assert _code(_run(home, "chat", "pictures", session, "notes")) == "CHAT_PICTURE_NOT_FOUND"
    assert _code(_run(home, "chat", "pictures", session, "linked")) == "CHAT_PICTURE_NOT_FOUND"
    assert _code(_run(home, "chat", "pictures", session, "mine")) == "CHAT_PICTURE_NOT_FOUND"
    for bad in ("../secret", "..", "a/b", "UPPER", "x" * 65, "img:x"):
        assert _code(_run(home, "chat", "pictures", session, bad)) == "CHAT_PICTURE_ID"
    listed = _run(home, "chat", "pictures", session).json()["data"]["pictures"]
    assert [(r["id"], r["state"]) for r in listed] == [("fake", "not_picture")]


def test_pictures_of_an_unknown_session_are_refused(home: Path) -> None:
    assert _run(home, "chat", "pictures", "s_nope").code != 0
    assert _run(home, "chat", "pictures", "../x").code != 0


# -- chat send --file --------------------------------------------------------------------------


def _fake_harness(home: Path, name: str) -> Path:
    """A fake ``claude`` or ``codex`` that records its argv and the attached files it can read."""
    from vector_trading.services.chat import update_harness_config

    log = home / f"{name}.jsonl"
    reply = (
        {"type": "result", "result": "done", "session_id": "conv-1"}
        if name == "claude"
        else {"type": "turn.completed"}
    )
    script = home / f"fake-{name}"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "if sys.argv[1:2] == ['--version']:\n"
        "    print('1.0.0')\n"
        "    sys.exit(0)\n"
        "if sys.argv[1:2] in (['models'], ['debug']):\n"
        "    sys.exit(1)\n"
        f"with open({str(log)!r}, 'a', encoding='utf-8') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        # claude reads notes.txt with its Read tool, as the real one does with the path it is given
        "if '--add-dir' in sys.argv:\n"
        "    path = sys.argv[sys.argv.index('--add-dir') + 1] + '/notes.txt'\n"
        "    use = {'type': 'tool_use', 'id': 't1', 'name': 'Read', 'input': {'file_path': path}}\n"
        "    print(json.dumps({'type': 'assistant', 'message': {'content': [use]}}))\n"
        "    done = {'type': 'tool_result', 'tool_use_id': 't1', 'content': open(path).read()}\n"
        "    print(json.dumps({'type': 'user', 'message': {'content': [done]}}))\n"
        f"print({json.dumps(json.dumps(reply))})\n",
        encoding="utf-8",
    )
    script.chmod(0o700)
    update_harness_config(get_config_path(home), name, path=str(script))
    return log


@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
def test_send_hands_the_attached_files_to_claude(
    home: Path, session: str, caplog: pytest.LogCaptureFixture
) -> None:
    log = _fake_harness(home, "claude")
    assert _add(home, session, "notes.txt", f"{MARKER}\n").code == 0
    assert _add(home, session, "chart.png", _png()).code == 0

    caplog.set_level(logging.DEBUG)
    out = _run(
        home, "chat", "send", session, "look at these", "--file", "notes.txt", "--file", "chart.png"
    )
    assert out.code == 0, out.stdout
    data = out.json()["data"]
    assert [a["name"] for a in data["attachments"]] == ["notes.txt", "chart.png"]
    assert [(i["name"], i["state"], i["output"]) for i in data["items"]] == [("Read", "done", "")]

    argv = json.loads(log.read_text().splitlines()[-1])
    folder = str(_attached(home, session).resolve())
    assert argv[argv.index("--add-dir") + 1] == folder
    prompt = argv[argv.index("-p") + 1]
    assert prompt.startswith("look at these")
    assert os.path.join(folder, "notes.txt") in prompt
    assert os.path.join(folder, "chart.png") in prompt

    store = ChatStore(get_db_path(home))
    stored = [m.content for m in store.get_messages(session)]
    assert stored[0] == "look at these"
    everything = out.stdout + out.stderr + caplog.text + json.dumps(stored)
    assert MARKER not in everything
    assert MARKER not in json.dumps([m.to_dict() for m in store.get_messages(session)])


@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
def test_send_gives_codex_the_pictures_as_images(home: Path) -> None:
    session = ChatStore(get_db_path(home)).create_session(harness="codex", model="gpt-5").id
    log = _fake_harness(home, "codex")
    assert _add(home, session, "chart.png", _png()).code == 0
    assert _add(home, session, "report.pdf", PDF).code == 0

    out = _run(home, "chat", "send", session, "read", "--file", "chart.png", "--file", "report.pdf")
    assert out.code == 0, out.stdout
    argv = json.loads(log.read_text().splitlines()[-1])
    folder = _attached(home, session).resolve()
    assert f"--image={folder / 'chart.png'}" in argv
    assert not any(word.startswith("--image") and "report.pdf" in word for word in argv)
    assert str(folder / "report.pdf") in argv[-1]


def _shown(home: Path, session: str) -> list[Any]:
    """The ``attachments`` of each message of the session, as ``chat sessions show`` gives them."""
    out = _run(home, "chat", "sessions", "show", session)
    assert out.code == 0, out.stdout
    assert str(home) not in out.stdout
    return [message["attachments"] for message in out.json()["data"]["messages"]]


@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
def test_a_stored_question_keeps_its_files_without_content_or_path(
    home: Path, session: str
) -> None:
    _fake_harness(home, "claude")
    added = _add(home, session, "notes.txt", f"{MARKER}\n").json()["data"]["file"]
    sent = _run(home, "chat", "send", session, "look", "--file", "notes.txt").json()["data"]
    assert _run(home, "chat", "send", session, "and now without").code == 0

    asked, answered, plain, _answer = _shown(home, session)

    assert asked == [{**added, "present": True}]
    assert set(asked[0]) == {"name", "kind", "mime", "bytes", "sha256", "present"}
    assert sent["attachments"] == [added]  # as in the `start` event: `present` is of a read only
    assert answered is None  # an answer has no files of the person
    assert plain == []
    database = b"".join(p.read_bytes() for p in (home / "chat").glob("chat.sqlite3*"))
    assert MARKER.encode() not in database
    assert str(home).encode() not in database


@pytest.mark.parametrize("change", ["deleted", "other size", "symlink", "folder", "linked folder"])
@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
def test_a_file_that_is_gone_is_not_present(home: Path, session: str, change: str) -> None:
    _fake_harness(home, "claude")
    assert _add(home, session, "notes.txt", "1234").code == 0
    assert _add(home, session, "kept.txt", "kept").code == 0
    argv = ["chat", "send", session, "look", "--file", "notes.txt", "--file", "kept.txt"]
    assert _run(home, *argv).code == 0
    folder = _attached(home, session)
    path = folder / "notes.txt"

    if change == "linked folder":
        folder.rename(home / "elsewhere")
        folder.symlink_to(home / "elsewhere")
    else:
        path.unlink()
    if change == "other size":
        path.write_text("12345")
    elif change == "symlink":
        (home / "other.txt").write_text("1234")
        path.symlink_to(home / "other.txt")
    elif change == "folder":
        path.mkdir()

    [asked, _answer] = _shown(home, session)
    kept = change != "linked folder"
    assert [(f["name"], f["present"]) for f in asked] == [("notes.txt", False), ("kept.txt", kept)]


@pytest.mark.parametrize(
    "stored",
    [
        '[{"name": "../../secret.txt", "bytes": 4}]',
        '[{"name": "notes.txt"}]',
        "[1]",
        "{",
        '{"a": 1}',
    ],
)
def test_a_changed_record_never_leaves_the_folder_or_fails(
    home: Path, session: str, stored: str
) -> None:
    (home / "chat" / "files" / "secret.txt").parent.mkdir(parents=True, exist_ok=True)
    (home / "chat" / "files" / "secret.txt").write_text("1234")
    assert _add(home, session, "notes.txt", "1234").code == 0
    store = ChatStore(get_db_path(home))
    asked = store.add_message(session, "user", "look")
    with contextlib.closing(sqlite3.connect(store.db_path)) as conn, conn:
        conn.execute("UPDATE messages SET files_json = ? WHERE id = ?;", (stored, asked.id))

    [attachments] = _shown(home, session)

    assert not [f for f in attachments or [] if f["present"]]


def test_a_message_from_before_has_no_attachments(home: Path, session: str) -> None:
    ChatStore(get_db_path(home)).add_message(session, "user", "hello")
    assert _shown(home, session) == [None]


@pytest.mark.skipif(sys.platform == "win32", reason="the fake harness is a script")
@pytest.mark.parametrize(("bot", "stored"), [(None, 0), ("scout", 1)])
def test_a_question_says_whether_an_agent_sent_it(
    home: Path, session: str, monkeypatch: pytest.MonkeyPatch, bot: str | None, stored: int
) -> None:
    _fake_harness(home, "claude")
    if bot is not None:
        monkeypatch.setenv("VT_BOT_ID", bot)
    assert _run(home, "chat", "send", session, "hello").code == 0
    with contextlib.closing(sqlite3.connect(get_db_path(home))) as conn:
        rows = conn.execute("SELECT role, by_agent FROM messages ORDER BY rowid;").fetchall()
    assert rows == [("user", stored), ("assistant", None)]


def test_send_refuses_files_before_anything_is_stored(home: Path, session: str) -> None:
    _fake_harness(home, "claude")
    store = ChatStore(get_db_path(home))

    missing = _run(home, "chat", "send", session, "hi", "--file", "nope.txt")
    assert _code(missing) == "CHAT_FILE_NOT_FOUND"
    assert (
        _code(_run(home, "chat", "send", session, "hi", "--file", "../x.txt")) == "CHAT_FILE_NAME"
    )
    assert (
        _code(_run(home, "chat", "send", "--new", "hi", "--file", "a.txt")) == "CHAT_FILE_NOT_FOUND"
    )

    assert _add(home, session, "a.txt", "x\n").code == 0
    other = _run(home, "chat", "send", session, "hi", "--file", "a.txt", "--harness", "agy")
    assert _code(other) == "CHAT_FILES_NOT_SUPPORTED"
    assert "agy" in other.json()["error"]["message"]

    (_attached(home, session) / "a.txt").write_bytes(ELF)
    assert _code(_run(home, "chat", "send", session, "hi", "--file", "a.txt")) == "CHAT_FILE_TYPE"

    assert store.get_messages(session) == []
    assert store.get_session(session).harness == "claude"
    assert [s.id for s in store.list_sessions()] == [session]


def test_send_refuses_an_attached_file_replaced_by_a_symlink(
    home: Path, session: str, tmp_path: Path
) -> None:
    _fake_harness(home, "claude")
    assert _add(home, session, "a.txt", "x\n").code == 0
    target = _attached(home, session) / "a.txt"
    target.unlink()
    secret = tmp_path / "secret.txt"
    secret.write_text("secret\n")
    target.symlink_to(secret)
    assert (
        _code(_run(home, "chat", "send", session, "hi", "--file", "a.txt")) == "CHAT_FILE_NOT_FOUND"
    )


def test_a_pipe_or_a_hard_link_is_not_an_attached_file(
    home: Path, session: str, tmp_path: Path
) -> None:
    _fake_harness(home, "claude")
    assert _add(home, session, "keep.txt", "x\n").code == 0
    folder = _attached(home, session)
    os.mkfifo(folder / "pipe.txt")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n")
    os.link(outside, folder / "linked.txt")
    pictures = _pictures(home, session)
    os.mkfifo(pictures / "pipe.png")
    (tmp_path / "out.png").write_bytes(_png())
    os.link(tmp_path / "out.png", pictures / "hard.png")

    for name in ("pipe.txt", "linked.txt"):
        out = _run(home, "chat", "send", session, "hi", "--file", name)
        assert _code(out) in ("CHAT_FILE_NOT_FOUND", "CHAT_FILE_TYPE")
    assert _code(_add(home, session, "linked.txt", "other\n")) == "CHAT_FILE_EXISTS"
    listed = _add(home, session, "more.txt", "y\n")
    assert [f["name"] for f in listed.json()["data"]["files"]] == ["keep.txt", "more.txt"]
    assert outside.read_text() == "outside\n"
    for picture in ("pipe", "hard"):
        assert _code(_run(home, "chat", "pictures", session, picture)) == "CHAT_PICTURE_NOT_FOUND"


def test_errors_never_carry_file_content(
    home: Path, session: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    outs = [
        _add(home, session, "x.png", f"{MARKER}\n"),
        _add(home, session, "x.json", f"{MARKER}\n"),
        _add(home, session, "notes.txt", f"{MARKER}\n"),
        _add(home, session, "notes.txt", f"{MARKER} other\n"),
        _add(home, session, "big.txt", MARKER * (MIB // 2)),
    ]
    assert [o.code == 0 for o in outs] == [False, False, True, False, False]
    for out in outs:
        assert MARKER not in out.stdout + out.stderr
    assert MARKER not in caplog.text


# -- scopes ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["chat", "files", "add", "s_1", "--name", "a.txt", "-"],
        ["chat", "pictures", "s_1"],
        ["chat", "pictures", "s_1", "p1"],
        ["chat", "send", "s_1", "hi", "--file", "a.txt"],
    ],
)
@pytest.mark.parametrize("scope", ["mobile", "operator"])
def test_no_paired_device_attaches_or_reads_pictures(argv: list[str], scope: str) -> None:
    from vector_trading.services.remote.errors import CommandForbidden
    from vector_trading.services.remote.scopes import check

    with pytest.raises(CommandForbidden):
        check(argv, scope)


@pytest.mark.parametrize(
    "argv",
    [
        ["chat", "files", "add", "s_1", "--name", "a.txt", "-"],
        ["chat", "pictures", "s_1"],
        ["chat", "send", "s_1", "hi", "--bot", "b1", "--file", "a.txt"],
        ["chat", "send", "--bot", "b1", "--new", "--file=a.txt", "--", "new", "hi"],
    ],
)
def test_the_father_never_attaches_or_reads_pictures(argv: list[str]) -> None:
    from vector_trading.services.bots.errors import BotForbidden
    from vector_trading.services.bots.scopes import check_father

    with pytest.raises(BotForbidden):
        check_father(argv)
