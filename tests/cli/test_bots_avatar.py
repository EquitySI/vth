"""``bots avatar``: a generated mark or a picture, its type, its size and its folder (UX11-13)."""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.conftest import Out
from tests.cli.test_head_guard import _error, _run_pbt, _setup_org
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.bots.avatar import MAX_PICTURE_BYTES, default_style
from vector_trading.services.settings import load_settings

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x40\x00\x00\x00WEBPVP8 " + b"\x00" * 64
GIF = b"GIF89a" + b"\x00" * 64


@pytest.fixture
def raw(home: Path) -> Callable[..., Out]:
    """``vth`` in process with bytes on standard input."""
    runner = CliRunner()

    def run(*args: str, data: bytes | None = None) -> Out:
        result = runner.invoke(app, [*args, "--home", str(home)], input=data)
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


def _ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope["data"]


def _err(out: Out) -> dict[str, Any]:
    assert out.code == 1, out.stderr + out.stdout
    return out.json()["error"]


def _vt(home: Path) -> Path:
    return home / "bots" / "analyst" / ".vt"


def _avatar_files(home: Path) -> list[str]:
    return sorted(p.name for p in _vt(home).glob("avatar*"))


def test_a_new_bot_has_a_mark_fixed_by_its_id(raw: Callable[..., Out]) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))

    data = _ok(raw("bots", "avatar", "analyst", "--json"))

    assert data == {
        "bot_id": "analyst",
        "style": default_style("analyst"),
        "tint": None,
        "custom": None,
        "picture": None,
    }
    text = raw("bots", "avatar", "analyst")
    assert text.code == 0 and "style" in text.stdout


def test_style_and_tint_set_the_mark_and_bad_values_are_refused(
    raw: Callable[..., Out], home: Path
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))

    data = _ok(raw("bots", "avatar", "analyst", "--style", "3", "--tint", "2", "--json"))
    assert (data["style"], data["tint"]) == (3, 2)
    kept = _ok(raw("bots", "avatar", "analyst", "--style", "5", "--json"))
    assert (kept["style"], kept["tint"]) == (5, 2)

    for argv in (("--style", "8"), ("--style", "-1"), ("--tint", "6")):
        assert _err(raw("bots", "avatar", "analyst", *argv, "--json"))["code"] == "BOT_INVALID"
    assert _avatar_files(home) == ["avatar.json"]
    audit = _ok(raw("bots", "audit", "--json"))["items"]
    assert [entry["command"] for entry in audit].count("bots avatar") == 2


def _mark(raw: Callable[..., Out], *options: str) -> tuple[int, int | None, str | None]:
    data = _ok(raw("bots", "avatar", "analyst", *options, "--json"))
    assert data["picture"] is None
    return data["style"], data["tint"], data["custom"]


def test_a_colour_of_ones_own_is_kept_until_a_tint_is_chosen(
    raw: Callable[..., Out], home: Path
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    _ok(raw("bots", "avatar", "analyst", "--style", "3", "--tint", "2", "--json"))
    _ok(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=PNG))

    assert _mark(raw, "--custom", "#2F6f9F") == (3, None, "#2f6f9f")
    assert _avatar_files(home) == ["avatar.json"]
    assert json.loads((_vt(home) / "avatar.json").read_text())["custom"] == "#2f6f9f"
    assert _mark(raw, "--style", "5") == (5, None, "#2f6f9f")
    listed = {item["id"]: item for item in _ok(raw("bots", "list", "--json"))["items"]}
    shown = _ok(raw("bots", "show", "analyst", "--json"))
    for avatar in (listed["analyst"]["avatar"], shown["avatar"]):
        assert avatar == {"style": 5, "tint": None, "custom": "#2f6f9f", "picture": None}
    assert listed["father"]["avatar"]["custom"] is None
    assert "#2f6f9f" in raw("bots", "avatar", "analyst").stdout
    # A picture is over the mark; the colour is still there when the mark comes back.
    _ok(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=PNG))
    assert _mark(raw, "--style", "6") == (6, None, "#2f6f9f")

    assert _mark(raw, "--tint", "0") == (6, 0, None)
    assert _mark(raw, "--style", "2", "--custom", "#000000") == (2, None, "#000000")


@pytest.mark.parametrize(
    "colour",
    ["", "2f6f9f", "#2f6f9", "#2f6f9f0", "#2f6f9g", "red", "url(https://x.example/a.png)",
     "#2f6f9f\n", " #2f6f9f"],
)  # fmt: skip
def test_what_is_no_colour_is_refused(raw: Callable[..., Out], home: Path, colour: str) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    error = _err(raw("bots", "avatar", "analyst", "--custom", colour, "--json"))
    assert (error["code"], error["details"]["reason"]) == ("BOT_INVALID", "custom")
    assert _avatar_files(home) == []


@pytest.mark.parametrize("other", [("--tint", "1"), ("--file", "-")])
def test_a_colour_goes_with_no_tint_and_no_picture(
    raw: Callable[..., Out], home: Path, other: tuple[str, str]
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    argv = ["bots", "avatar", "analyst", "--custom", "#2f6f9f", *other, "--json"]
    error = _err(raw(*argv, data=PNG))
    assert (error["code"], error["details"]["reason"]) == ("BOT_INVALID", "options")
    assert _avatar_files(home) == []


@pytest.mark.parametrize(
    "more", [{}, {"custom": None}, {"custom": "url(https://x.example/a.png)"}, {"custom": 7}]
)
def test_a_file_from_before_or_with_no_colour_reads_as_null(
    raw: Callable[..., Out], home: Path, more: dict[str, Any]
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    _vt(home).mkdir(exist_ok=True)
    stored = {"schema": "vt.bots.avatar.v1", "style": 4, "tint": 1, "picture": None, **more}
    (_vt(home) / "avatar.json").write_text(json.dumps(stored))
    assert _mark(raw) == (4, 1, None)


@pytest.mark.parametrize(
    ("picture", "mime", "name"),
    [(PNG, "image/png", "avatar.png"), (JPEG, "image/jpeg", "avatar.jpg"),
     (WEBP, "image/webp", "avatar.webp")],
)  # fmt: skip
def test_a_png_jpeg_or_webp_is_stored_in_the_agent_folder_and_read_back(
    raw: Callable[..., Out], home: Path, picture: bytes, mime: str, name: str
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))

    stored = _ok(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=picture))
    read = _ok(raw("bots", "avatar", "analyst", "--read", "--json"))

    assert stored["picture"]["mime"] == mime
    assert stored["picture"]["bytes"] == len(picture)
    assert stored["picture"]["path"] == f".vt/{name}"
    assert "base64" not in stored["picture"]
    assert base64.b64decode(read["picture"]["base64"]) == picture
    assert (_vt(home) / name).read_bytes() == picture
    assert _avatar_files(home) == sorted(["avatar.json", name])


def test_a_new_picture_replaces_the_old_and_a_mark_drops_it(
    raw: Callable[..., Out], home: Path
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    _ok(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=PNG))

    _ok(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=JPEG))
    assert _avatar_files(home) == ["avatar.jpg", "avatar.json"]

    mark = _ok(raw("bots", "avatar", "analyst", "--style", "1", "--json"))
    assert mark["picture"] is None
    assert _avatar_files(home) == ["avatar.json"]


def test_base64_on_standard_input_is_accepted(raw: Callable[..., Out]) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    text = base64.b64encode(PNG) + b"\n"

    data = _ok(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=text))

    assert data["picture"]["mime"] == "image/png"
    assert data["picture"]["bytes"] == len(PNG)


@pytest.mark.parametrize(
    "picture",
    [
        GIF,
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        b"",
        base64.b64encode(GIF),
        b"RIFF0000WAVE",
    ],
)
def test_a_file_that_is_not_png_jpeg_or_webp_by_its_bytes_is_refused(
    raw: Callable[..., Out], home: Path, picture: bytes
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))

    error = _err(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=picture))

    assert error["code"] == "BOT_INVALID"
    assert error["details"]["reason"] == "type"
    assert _avatar_files(home) == []


def test_a_picture_over_256_kib_is_refused_and_one_at_the_limit_is_kept(
    raw: Callable[..., Out], home: Path
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    at_limit = PNG + b"\x00" * (MAX_PICTURE_BYTES - len(PNG))
    over = at_limit + b"\x00"

    error = _err(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=over))
    assert (error["code"], error["details"]["reason"]) == ("BOT_INVALID", "size")
    assert _avatar_files(home) == []
    huge = _err(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=over * 4))
    assert huge["details"]["reason"] == "size"

    kept = _ok(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=at_limit))
    assert kept["picture"]["bytes"] == MAX_PICTURE_BYTES


def test_file_takes_only_standard_input_and_not_with_a_mark(
    raw: Callable[..., Out], home: Path, tmp_path: Path
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    outside = tmp_path / "pic.png"
    outside.write_bytes(PNG)

    by_path = _err(raw("bots", "avatar", "analyst", "--file", str(outside), "--json"))
    both = _err(raw("bots", "avatar", "analyst", "--file", "-", "--style", "1", "--json", data=PNG))

    assert (by_path["code"], by_path["details"]["reason"]) == ("BOT_INVALID", "stdin")
    assert both["details"]["reason"] == "options"
    assert _avatar_files(home) == []
    assert _err(raw("bots", "avatar", "nobody", "--json"))["code"] == "BOT_NOT_FOUND"


@pytest.mark.skipif(os.name != "posix", reason="symbolic links")
def test_no_write_reaches_a_path_outside_the_agent_folder(
    raw: Callable[..., Out], home: Path, tmp_path: Path
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    outside = tmp_path / "outside"
    outside.mkdir()
    vt = _vt(home)
    vt.mkdir(exist_ok=True)
    (vt / "keep.txt").write_text("kept\n", encoding="utf-8")
    for entry in vt.iterdir():
        entry.rename(outside / entry.name)
    vt.rmdir()
    vt.symlink_to(outside, target_is_directory=True)
    before = sorted(p.name for p in outside.iterdir())

    linked = _err(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=PNG))
    mark = _err(raw("bots", "avatar", "analyst", "--style", "1", "--json"))

    assert linked["code"] == mark["code"] == "BOT_FORBIDDEN"
    assert sorted(p.name for p in outside.iterdir()) == before

    vt.unlink()
    vt.mkdir()
    target = tmp_path / "elsewhere.png"
    (vt / "avatar.png").symlink_to(target)
    refused = _err(raw("bots", "avatar", "analyst", "--file", "-", "--json", data=PNG))
    assert refused["code"] == "BOT_FORBIDDEN"
    assert not target.exists()
    assert _ok(raw("bots", "avatar", "analyst", "--read", "--json"))["picture"] is None


def test_a_worker_cannot_change_an_avatar_and_the_chief_can(tmp_path: Path) -> None:
    home, _store, _departments = _setup_org(tmp_path)

    refused = _error(
        _run_pbt("bots", "avatar", "scout", "--style", "2", "--json", home=home, bot_id="scout")
    )
    chief = _run_pbt(
        "bots", "avatar", "scout", "--style", "2", "--json", home=home, bot_id="father"
    )

    assert refused["code"] == "BOT_FORBIDDEN"
    assert chief.returncode == 0, chief.stdout + chief.stderr


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    with TestClient(create_app(settings, web_dist=home / "none")) as c:
        yield c


def test_the_gateway_takes_a_base64_picture_and_reads_it_back(
    client: TestClient, home: Path
) -> None:
    made = client.post("/api/v1/cli", json={"argv": ["bots", "create", "analyst"]}).json()
    assert made["ok"] is True
    text = base64.b64encode(WEBP).decode("ascii")

    stored = client.post(
        "/api/v1/cli",
        json={"argv": ["bots", "avatar", "analyst", "--file", "-"], "stdin": text},
    ).json()
    read = client.post("/api/v1/cli", json={"argv": ["bots", "avatar", "analyst", "--read"]}).json()

    assert stored["ok"] is True, stored
    assert read["data"]["picture"]["base64"] == text
    assert (_vt(home) / "avatar.webp").read_bytes() == WEBP


def test_a_phone_chooses_a_mark_and_is_refused_a_picture_file(
    home: Path, raw: Callable[..., Out]
) -> None:
    _ok(raw("bots", "create", "analyst", "--json"))
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    remote_app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(remote_app) as client:
        state: RemoteState = remote_app.state.remote
        code = state.store.create_code(ttl_seconds=300)
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "Phone", "platform": "ios"},
        )
        headers = {"Authorization": f"Bearer {paired.json()['token']}"}
        argv = ["bots", "avatar", "--style", "3", "--tint", "2", "--read", "--", "analyst"]
        marked = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
        argv = ["bots", "avatar", "--custom", "#2f6f9f", "--", "analyst"]
        own = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
        argv = ["bots", "avatar", "--file", "-", "--", "analyst"]
        res = client.post("/api/v1/cli", headers=headers, json={"argv": argv})
    assert marked.json()["data"] == {
        "bot_id": "analyst", "style": 3, "tint": 2, "custom": None, "picture": None,
    }  # fmt: skip
    for refused in (own, res):
        assert refused.status_code == 403
        assert refused.json()["error"]["kind"] == "FORBIDDEN_COMMAND"
        assert refused.json()["error"]["details"]["reason"] == "option"
    assert _ok(raw("bots", "avatar", "analyst", "--json"))["custom"] is None
