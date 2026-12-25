"""Which settings folder codex's default model and models come from (Spec 29 sections 3 and 6.2)."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from vector_trading.services.chat.drivers.base import ModelInfo, SendRequest
from vector_trading.services.chat.drivers.codex import CodexDriver
from vector_trading.services.chat.harness_meta import row_meta
from vector_trading.services.chat.harnesses import (
    ChatConfig,
    HarnessConfig,
    driver_at_home,
    get_driver,
    list_harnesses,
    load_config,
    update_harness_config,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake CLI is a script")

#: Lists the models of its own ``CODEX_HOME``, or fails while ``offline`` exists beside it.
_CODEX = f"""#!{sys.executable} -IS
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
if "--version" in sys.argv:
    print("codex-cli 0.177.3")
elif sys.argv[1:] == ["debug", "models"]:
    if os.path.exists(os.path.join(here, "offline")):
        sys.exit(1)
    home = os.environ.get("CODEX_HOME") or os.path.join(os.environ["HOME"], ".codex")
    print(json.dumps({{"models": [{{"slug": "live-" + os.path.basename(home)}}]}}))
else:
    open(os.path.join(here, "argv.json"), "w").write(json.dumps(sys.argv[1:]))
    print(json.dumps({{"type": "turn.completed"}}))
"""


@pytest.fixture(autouse=True)
def person(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in ("CODEX_HOME", "VT_CODEX_HOME", "VT_CANCEL_FILE"):
        monkeypatch.delenv(name, raising=False)
    return home


@pytest.fixture
def codex(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "codex"
    path.parent.mkdir()
    path.write_text(_CODEX, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def settings(folder: Path, model: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.toml").write_text(f'model = "{model}"\n', encoding="utf-8")
    catalog = {"models": [{"slug": model, "display_name": model.upper()}]}
    (folder / "models_cache.json").write_text(json.dumps(catalog), encoding="utf-8")
    return folder


def _offline_ids(driver: CodexDriver, codex: Path, cache: Path) -> list[str]:
    (codex.parent / "offline").touch()
    listed = driver.list_models(str(codex), cache_dir=cache)
    assert "offline fallback" in str(listed.note)
    assert str(codex.parent) not in str(listed.note)
    return [m.id for m in listed.items]


def test_the_folder_of_codex_home_wins(
    person: Path, codex: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings(person / ".codex", "from-home")
    other = settings(tmp_path / "other", "from-variable")
    driver = CodexDriver()
    assert driver.default_model == "from-home"
    assert _offline_ids(driver, codex, tmp_path / "c1") == ["from-home"]
    monkeypatch.setenv("CODEX_HOME", str(other))
    assert driver.default_model == "from-variable"
    assert _offline_ids(driver, codex, tmp_path / "c2") == ["from-variable"]
    monkeypatch.setenv("CODEX_HOME", " ")
    assert driver.default_model == "from-home"


def test_the_harness_home_of_the_configuration_wins_over_the_variable(
    codex: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(settings(tmp_path / "variable", "from-variable")))
    own = settings(tmp_path / "own", "from-own")
    config = HarnessConfig(home=str(own))
    driver = driver_at_home(get_driver("codex"), config)
    assert driver.default_model == "from-own"
    assert get_driver("codex").default_model == "from-variable"
    assert isinstance(driver, CodexDriver)
    assert _offline_ids(driver, codex, tmp_path / "cache") == ["from-own"]
    monkeypatch.setenv("VT_CODEX_HOME", str(settings(tmp_path / "vt", "from-vt")))
    assert driver_at_home(get_driver("codex"), config).default_model == "from-vt"


def test_the_live_list_is_asked_with_that_folder_and_cached_for_it(
    codex: Path, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    plain = CodexDriver()
    bound = plain.at_home(tmp_path / "own")

    def ids(driver: object) -> set[str]:
        assert isinstance(driver, CodexDriver)
        listed = driver.list_models(str(codex), cache_dir=cache).items
        return {m.id for m in listed if isinstance(m, ModelInfo)}

    assert "live-own" in ids(bound)
    assert "live-.codex" in ids(plain)  # not the list cached for the other folder
    (codex.parent / "offline").touch()
    assert "live-own" in ids(bound)


def test_a_turn_without_a_model_takes_the_one_of_its_folder(codex: Path, tmp_path: Path) -> None:
    own = settings(tmp_path / "own", "from-own")
    request = SendRequest(prompt="hi", session_id="s", env={"CODEX_HOME": str(own)})
    list(CodexDriver().send(str(codex), request))
    argv = json.loads((codex.parent / "argv.json").read_text())
    assert argv[argv.index("-m") + 1] == "from-own"


def test_the_harness_list_shows_the_model_of_the_folder(
    person: Path, codex: Path, tmp_path: Path
) -> None:
    settings(person / ".codex", "from-home")
    own = settings(tmp_path / "own", "from-own")
    config = HarnessConfig(path=str(codex), home=str(own))
    row = next(
        r for r in list_harnesses(ChatConfig(harnesses={"codex": config})) if r.name == "codex"
    )
    assert row.default_model == "from-own"

    vt_home = tmp_path / "vt"
    driver = driver_at_home(get_driver("codex"), config)
    driver.list_models(str(codex), cache_dir=vt_home / "chat")
    version = driver.detect(str(codex))[1]
    meta = row_meta(driver, "ready", str(codex), version, None, config, vt_home)
    assert "live-own" in [m["id"] for m in meta["models"]]

    path = vt_home / "chat" / "harnesses.json"
    info = update_harness_config(path, "codex", path=str(codex), home=str(own))
    assert info.default_model == "from-own"
    assert load_config(path).harnesses["codex"].home == str(own)


@pytest.mark.parametrize(
    "content",
    [
        b'\xef\xbb\xbfmodel = "m-1"\r\n',
        b'# a comment\r\nmodel = "m-1"\r\n[model_providers.x]\r\nname = "x"\r\n',
        b'model = " m-1 "',
    ],
    ids=["bom", "crlf", "spaces"],
)
def test_settings_written_by_another_editor_are_read(content: bytes, person: Path) -> None:
    (person / ".codex").mkdir()
    (person / ".codex" / "config.toml").write_bytes(content)
    assert CodexDriver().default_model == "m-1"


@pytest.mark.parametrize("content", [b"model = ", b"\xff\xfe", b"model = 3", b'model = ""', b""])
def test_settings_nobody_can_read_give_the_built_in_default(content: bytes, person: Path) -> None:
    (person / ".codex").mkdir()
    (person / ".codex" / "config.toml").write_bytes(content)
    assert CodexDriver().default_model == "gpt-6.1-sol"


@pytest.mark.parametrize("content", [b"[" * 100_000, b"\xff", b"[]", b'{"models": 3}', b"{}"])
def test_a_broken_catalog_gives_the_built_in_list(
    content: bytes, person: Path, codex: Path, tmp_path: Path
) -> None:
    (person / ".codex").mkdir()
    (person / ".codex" / "models_cache.json").write_bytes(content)
    (codex.parent / "offline").touch()
    listed = CodexDriver().list_models(str(codex), cache_dir=tmp_path / "cache")
    assert listed.source == "static"


def test_a_catalog_with_a_byte_order_mark_is_read(
    person: Path, codex: Path, tmp_path: Path
) -> None:
    (person / ".codex").mkdir()
    raw = json.dumps({"models": [{"slug": "m-1"}]}).encode()
    (person / ".codex" / "models_cache.json").write_bytes(b"\xef\xbb\xbf" + raw)
    assert "m-1" in _offline_ids(CodexDriver(), codex, tmp_path / "cache")


def test_the_person_environment_is_not_changed(codex: Path, tmp_path: Path) -> None:
    driver = CodexDriver(home=tmp_path / "own")
    driver.list_models(str(codex), cache_dir=tmp_path / "cache")
    assert "CODEX_HOME" not in os.environ
