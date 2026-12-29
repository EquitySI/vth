#!/usr/bin/env python3
"""Browser end-to-end check of the web UI against a real server (Spec 26 section 9.4).

Makes a temporary home, seeds it (the sample dataset, one backtest of ``sample_momentum`` and the
bot ``analyst-e2e``), puts a made-up source of the Binance and DNSE markets beside the server, as
their two plugins would be, and turns every chat harness off except a fake ``claude`` that answers with
the prompt word it received. It builds the UI, starts ``vth serve`` on a free loopback port and
runs the given Playwright specs with ``VT_E2E_URL``. The server and the home are removed at the
end, so no state of this computer is read or changed. The server's web requests go to a closed
loopback port, so a run sends nothing from it to the internet.

Run from the repository root with the project venv: ``make web-e2e`` runs every spec of
``web/e2e``. Pass spec files to run only those: ``make web-e2e SPECS="e2e/dock.spec.ts"``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from vector_trading.services.chat import get_config_path, update_harness_config
from vector_trading.services.chat.harnesses import KNOWN_DRIVERS
from vector_trading.services.markets import MARKETS

__all__ = ["main"]

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

#: The bot the dock specs talk to; it uses the fake ``claude`` harness.
E2E_BOT_ID = "analyst-e2e"
#: A closed loopback port, the proxy of the server under test.
NO_NETWORK = "http://127.0.0.1:9"

FAKE_HARNESS = '''#!@PYTHON@
"""Fake claude CLI for the web E2E check: stream-json that echoes the prompt word."""

import json
import sys

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (web e2e)")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    index = args.index("-p")
    if index + 1 < len(args):
        prompt = args[index + 1]

def event(payload):
    print(json.dumps(payload), flush=True)

event({"type": "system", "subtype": "init", "session_id": "sess-web-e2e"})
event({"type": "stream_event", "event": {"type": "content_block_delta",
    "delta": {"type": "text_delta", "text": "echo: "}}})
event({"type": "stream_event", "event": {"type": "content_block_delta",
    "delta": {"type": "text_delta", "text": prompt}}})
event({"type": "result", "subtype": "success", "is_error": False,
    "result": "echo: " + prompt, "session_id": "sess-web-e2e"})
'''

#: The source packages of the server: their distribution name, and the source id each serves. Only
#: the plugin of an id may serve it, so the stand-ins have the names of the two plugins.
SOURCE_PACKAGES = {
    "equitysi.binance-market-data": "binance",
    "equitysi.dnse-market-data": "dnse",
}
FAKE_SOURCES = '''"""Made-up sources for the web E2E check: the markets of two brokers, on a host that is no one's."""

from vector_trading.services.sources.base import Chunk, Market, Source

URL = "https://vendor.example"
BARS = ("1m", "1d")


def crypto(market_id, name, kind, **more):
    return Market(market_id, name, kind, "USDT", "UTC", BARS, **more)


def vietnam(market_id, kind, close="14:45", unit="VND"):
    zone = "Asia/Ho_Chi_Minh"
    return Market(market_id, market_id.upper(), kind, unit, zone, BARS, domestic=True, close=close)


class Vendor(Source):
    description = "Made-up markets for the browser tests."
    hosts = ("vendor.example",)

    def plan(self, request):
        self.check(request)
        return [Chunk(symbol, request.start, request.end) for symbol in request.symbols]

    def fetch(self, chunk, request):
        return self.http.get_json(f"{URL}/bars", {"symbol": chunk.symbol})


class Binance(Vendor):
    id = "binance"
    name = "Binance"
    markets = (
        crypto("spot-usdt", "Spot, USDT pairs", "crypto", profile="binance_spot"),
        crypto("perp-usdt", "Perpetual futures", "future", suffix=".PERP"),
    )


class Dnse(Vendor):
    id = "dnse"
    name = "DNSE"
    markets = (
        vietnam("hose", "stock"),
        vietnam("hnx", "stock"),
        vietnam("upcom", "stock", "15:00"),
        vietnam("futures", "future"),
        vietnam("index", "index", unit="points"),
    )


'''


class E2EFailure(RuntimeError):
    """A step of the scenario failed."""


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    # The run must see only its own home, never the one of the person who starts it.
    for name in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS"):
        env.pop(name, None)
    return env


def _write_sources(site: Path) -> None:
    """The stand-ins of ``SOURCE_PACKAGES`` in ``site``, as installed packages."""
    site.mkdir()
    (site / "e2e_sources.py").write_text(FAKE_SOURCES, encoding="utf-8")
    for package, source_id in SOURCE_PACKAGES.items():
        info = site / f"{package.replace('-', '_').replace('.', '_')}-0.0.0.dist-info"
        info.mkdir()
        metadata = f"Metadata-Version: 2.1\nName: {package}\nVersion: 0.0.0\n"
        (info / "METADATA").write_text(metadata, encoding="utf-8")
        entry = f"{source_id} = e2e_sources:{source_id.capitalize()}"
        (info / "entry_points.txt").write_text(
            f"[vector_trading.sources]\n{entry}\n", encoding="utf-8"
        )


def _server_env(site: Path) -> dict[str, str]:
    """``_env`` with the packages of ``site``, and with every web request that leaves this
    computer refused."""
    env = _env()
    env["PYTHONPATH"] = os.pathsep.join([str(site), env["PYTHONPATH"]])
    for name in ("http_proxy", "https_proxy", "all_proxy"):
        env[name] = env[name.upper()] = NO_NETWORK
    env["no_proxy"] = env["NO_PROXY"] = "127.0.0.1,localhost"
    return env


def _cli(home: Path, *args: str, timeout: float = 180.0) -> dict[str, Any]:
    argv = [sys.executable, "-m", "vector_trading.cli.main", *args, "--home", str(home), "--json"]
    result = subprocess.run(  # noqa: S603 - argv is built here, not user input
        argv, cwd=ROOT, capture_output=True, text=True, timeout=timeout, env=_env(), check=False
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise E2EFailure(
            f"vth {' '.join(args)} failed with code {result.returncode}: "
            f"{detail[-1] if detail else 'no output'}"
        )
    try:
        envelope = json.loads(result.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        raise E2EFailure(f"vth {' '.join(args)} did not print a JSON envelope: {exc}") from exc
    if not isinstance(envelope, dict) or envelope.get("ok") is not True:
        raise E2EFailure(f"vth {' '.join(args)} returned an error envelope")
    return dict(envelope)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _prepare_home(home: Path) -> None:
    (home / "alphas").mkdir()
    # The list file of each of the eight broker markets, before the server starts. The server's web
    # requests go to a closed port, so no market can be ranked there: a list that is made is read from
    # its file, and a `data markets set` that only keeps or removes its symbols reads no network
    # (Spec 27 sections 15.3 and 15.6). `default` holds the same symbols and `changed` is null.
    symbols_of = {
        "binance_spot": ("BTCUSDT", "ETHUSDT", "SOLUSDT"),
        "binance_perp": ("BTCUSDT", "ETHUSDT", "SOLUSDT"),
        "bybit_spot": ("BTCUSDT", "ETHUSDT", "SOLUSDT"),
        "bybit_perp": ("BTCUSDT", "ETHUSDT", "SOLUSDT"),
        "okx_spot": ("BTC-USDT", "ETH-USDT", "SOL-USDT"),
        "okx_perp": ("BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP"),
        "dnse_stock": ("ACB", "FPT", "VNM"),
        "dnse_futures": ("VN30F2512", "VN30F2603"),
    }
    lists = home / "data" / "markets"
    lists.mkdir(parents=True)
    for market in MARKETS:
        names = symbols_of[market.id]
        entries = [
            {
                "symbol": name,
                "name": name,
                "category": None,
                "rank": rank,
                "value_per_day": None if market.broker == "dnse" else 1_000_000_000.0 / rank,
                "source_market": market.source_markets[0],
            }
            for rank, name in enumerate(names, start=1)
        ]
        content = {
            "schema": "vt.data.market.v1",
            "id": market.id,
            "ranked": "2026-12-08T09:00:00Z",
            "default": list(names),
            "symbols": entries,
            "changed": None,
        }
        (lists / f"{market.id}.json").write_text(
            json.dumps(content, indent=1) + "\n", encoding="utf-8"
        )
    print(f"  symbol lists of {len(MARKETS)} broker markets")
    shutil.copyfile(ROOT / "alphas" / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    print("  data sample")
    _cli(home, "data", "sample")
    print("  backtest sample_momentum")
    _cli(home, "backtest", "--alpha", "sample_momentum", "--dataset", "sample_panel")

    fake = home / "fake_claude.py"
    fake.write_text(FAKE_HARNESS.replace("@PYTHON@", sys.executable), encoding="utf-8")
    fake.chmod(0o755)
    # Only the fake may run. A harness that is only turned off keeps its real program, which the
    # server still starts to list its models, so every other harness gets the fake and is turned off.
    # Choosing a harness program works only on a person's own terminal (Spec 29), so the script
    # writes the settings through the service, as the tests do.
    for name in sorted(KNOWN_DRIVERS):
        if name != "claude":
            update_harness_config(get_config_path(home), name, path=str(fake), enabled=False)
    info = update_harness_config(get_config_path(home), "claude", path=str(fake), enabled=True)
    if info.status != "ready":
        raise E2EFailure("the fake claude harness is not ready")
    print("  fake claude harness configured")

    bot = _cli(home, "bots", "create", E2E_BOT_ID, "--harness", "claude")["data"]
    if bot.get("id") != E2E_BOT_ID:
        raise E2EFailure(f"the bot {E2E_BOT_ID} was not created")
    print(f"  bot {E2E_BOT_ID} with the claude harness")


def _build_ui() -> None:
    if not (WEB / "node_modules").is_dir():
        print("  npm ci")
        subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=WEB, check=True)  # noqa: S607
    print("  npm run build")
    subprocess.run(["npm", "run", "build"], cwd=WEB, check=True, capture_output=True)  # noqa: S607


def _wait_health(port: int, proc: subprocess.Popen[bytes], timeout: float = 30.0) -> None:
    url = f"http://127.0.0.1:{port}/healthz"
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise E2EFailure(f"the server exited early with code {proc.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=1.0) as response:
                if json.load(response).get("status") == "ok":
                    return
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            last = str(exc)
        time.sleep(0.1)
    raise E2EFailure(f"/healthz did not answer within {timeout:.0f} s: {last}")


def _stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5.0)


def run(specs: list[str], *, keep: bool) -> int:
    home = Path(tempfile.mkdtemp(prefix="vth-web-e2e-"))
    print(f"web e2e: home {home}")
    server: subprocess.Popen[bytes] | None = None
    try:
        _prepare_home(home)
        _write_sources(home / "site")
        _build_ui()
        port = _free_port()
        log = home / "server.log"
        with log.open("wb") as out:
            server = subprocess.Popen(  # noqa: S603 - argv is built here
                [
                    sys.executable,
                    "-m",
                    "vector_trading.cli.main",
                    "serve",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--home",
                    str(home),
                ],
                cwd=ROOT,
                env=_server_env(home / "site"),
                stdout=out,
                stderr=out,
                start_new_session=True,
            )
        _wait_health(port, server)
        print(f"  server on 127.0.0.1:{port}")
        env = _env()
        env["VT_E2E_URL"] = f"http://127.0.0.1:{port}"
        env["VT_E2E_BOT"] = E2E_BOT_ID
        result = subprocess.run(  # noqa: S603
            ["npx", "playwright", "test", *specs],  # noqa: S607
            cwd=WEB,
            env=env,
            check=False,
        )
        if result.returncode != 0 and log.is_file():
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
            print("server log tail:\n" + "\n".join(tail), file=sys.stderr)
        return result.returncode
    except (E2EFailure, subprocess.CalledProcessError) as exc:
        print(f"web e2e failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if server is not None:
            _stop(server)
        if keep:
            print(f"web e2e: home kept at {home}")
        else:
            shutil.rmtree(home, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("specs", nargs="*", help="Playwright spec files (default: all of web/e2e)")
    parser.add_argument("--keep", action="store_true", help="keep the temporary home")
    args = parser.parse_args(argv)
    return run(args.specs, keep=args.keep)


if __name__ == "__main__":
    raise SystemExit(main())
