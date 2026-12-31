"""The two machines of the workers-offline e2e spec (DIST-08): a main and a worker on one computer.

``python web/e2e/workers_offline.py worker <home> <port> <name>`` serves a worker home on
127.0.0.1 in the foreground, as ``vth serve --remote --node`` does; its jobs run a stand-in child
that only waits (``FAKE_SECONDS``, default 120 s), so no backtest runs on the worker. The spec owns
that process and kills it, and the stand-in child with it.

``python web/e2e/workers_offline.py setup <main home> <worker home> <worker url>`` gives the main
the sample alpha and dataset, makes a worker code in the worker home and pairs the main with it;
it prints the node row. ``submit <main home> <node id>`` places a backtest on that worker as
``backtest --on`` does, from a main that then went away (nothing follows the job), and prints the
job id. ``check <main home> <job id> <lost after s>`` runs the main's recovery check of that job
once, as ``vth serve`` does every 15 s, and prints its answer.

Everything stays on 127.0.0.1: the worker's URL is loopback http, which the main dials only there.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

ARGV = ["backtest", "--alpha", "sample_momentum", "--dataset", "sample_panel"]

CHILD = """#!{python}
import json, os, signal, sys, time
folder = sys.argv[-1]
stop = []
signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
print(json.dumps({{"event": "progress", "percent": 40.0}}), flush=True)
end = time.monotonic() + float(os.environ.get("FAKE_SECONDS", "120"))
while not stop and time.monotonic() < end:
    time.sleep(0.05)
envelope = {{"ok": True, "schema": "vt.backtest.v1", "data": {{"saved": False}}}}
if stop:
    envelope = {{"ok": False, "error": {{"code": "CANCELLED", "message": "cancelled"}}}}
with open(os.path.join(folder, "result.json"), "w") as out:
    json.dump({{"envelope": envelope, "bundle": None}}, out)
"""


def _answer(line: str) -> None:
    """The one line the spec reads: this script's whole output."""
    sys.stdout.write(line + "\n")


def worker(home: Path, port: int, name: str) -> None:
    import uvicorn

    from vector_trading.server.app import create_app
    from vector_trading.server.remote import RemoteConfig
    from vector_trading.services.settings import load_settings

    child = home / "fake_python"
    home.mkdir(parents=True, exist_ok=True)
    child.write_text(CHILD.format(python=sys.executable))
    child.chmod(0o755)
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name, "127.0.0.1", port), node=True)
    app.state.node_jobs.python = str(child)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def setup(main_home: Path, worker_home: Path, url: str) -> None:
    from vector_trading.services.remote import node_client, pairing, remote_dir
    from vector_trading.services.remote.store import RemoteStore

    (main_home / "alphas").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "alphas" / "sample_momentum.py", main_home / "alphas")
    subprocess.run(  # noqa: S603 - this interpreter and a fixed command
        [
            *(sys.executable, "-m", "vector_trading.cli.main", "data", "sample"),
            *("--bars", "300", "--home", str(main_home), "--json"),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    store = RemoteStore(remote_dir(worker_home) / "remote.sqlite3")
    code = store.create_code(ttl_seconds=300, label="main", scope="worker")
    node = node_client.add(main_home, url, pairing.format_code(code.code), None)
    _answer(json.dumps(node, default=str))


def submit(main_home: Path, node_id: str) -> None:
    from vector_trading.services.dispatch import client, readiness, rules
    from vector_trading.services.dispatch.facts import Facts
    from vector_trading.services.job_registry import JobRegistry
    from vector_trading.services.remote.nodes import node_store
    from vector_trading.services.settings import load_settings

    settings = load_settings({"VT_HOME": str(main_home)}).ensure()
    node = node_store(main_home).get(node_id)
    if node is None:
        raise SystemExit(f"no node {node_id}")
    gone = subprocess.Popen(["true"])  # noqa: S607 - a fixed command: the pid of a main that ended
    gone.wait()
    registry = JobRegistry(settings.data_dir, pid=gone.pid)
    spec = rules.job_spec(settings, "backtest", ARGV)
    job_id, _ = registry.open(
        command="backtest", argv=ARGV, stdin=None, kind="stream", caller="local"
    )
    facts = Facts(settings.data_dir)
    facts.follow(job_id, os.getpid())  # the main's recovery leaves the job alone while it is sent
    registry.place(job_id, node["id"], f"named by you: {node['name']}")
    facts.expect(job_id, None)
    for item in spec["datasets"]:
        readiness.send_dataset(main_home, node, settings, item)
    client.submit(main_home, node, job_id, spec)
    registry.remote_beat(job_id, True, 0.0)
    facts.unfollow(job_id)
    _answer(job_id)


def check(main_home: Path, job_id: str, lost_after: float) -> None:
    from vector_trading.services.dispatch import recovery
    from vector_trading.services.job_registry import JobRegistry
    from vector_trading.services.settings import load_settings
    from vector_trading.services.store import Store

    settings = load_settings({"VT_HOME": str(main_home)}).ensure()
    main = recovery.Main(
        main_home,
        settings,
        Store(settings.db_path),
        JobRegistry(settings.data_dir),
        lost_after=lost_after,
    )
    _answer(json.dumps(recovery.check(main, job_id).public()))


def main(argv: list[str]) -> None:
    for name in [name for name in os.environ if name.startswith("VT_")]:
        del os.environ[name]
    os.environ["VT_NODE"] = "1"
    match argv:
        case ["worker", home, port, name]:
            worker(Path(home), int(port), name)
        case ["setup", main_home, worker_home, url]:
            setup(Path(main_home), Path(worker_home), url)
        case ["submit", main_home, node_id]:
            submit(Path(main_home), node_id)
        case ["check", main_home, job_id, lost_after]:
            check(Path(main_home), job_id, float(lost_after))
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
