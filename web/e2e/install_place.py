"""The server of the install-in-place spec: the catalog of ``plugin_catalog.py`` (a git repository
on disk, no network), on a server that can pair the page, with two holds a spec controls by files.

``python web/e2e/install_place.py <work> serve <port>`` runs ``vth serve`` on 127.0.0.1 as
``plugin_catalog.py serve-paired`` does (its terminal is ``<work>/terminal.txt``, its Python
environment ``<work>/venv``), with these changes:

- the TWAP package is also listed for the kind ``connector``, so the venues' install section
  offers it;
- the dataset's download job fetches no bar: it writes a line, reports 10 %, then waits while
  ``<work>/hold-download`` exists, reports again (where a cancel asked before stops the job), and
  ends;
- a change job that reaches the stage ``<stage>`` waits there while ``<work>/hold-<kind>-<stage>``
  exists, ``<kind>`` the kind of its plan (``hold-execution-install``: the TWAP package is
  installing, so a cancel is answered ``too_late``).

A hold lasts at most two minutes. Nothing here reaches the network.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import plugin_catalog as base

HOLD_SECONDS = 120.0


def _wait(hold: Path) -> None:
    deadline = time.monotonic() + HOLD_SECONDS
    while hold.exists() and time.monotonic() < deadline:
        time.sleep(0.05)


def _as_connector() -> None:
    """List the TWAP package with the connectors: no connector package of the fixture catalog
    installs through pip, and only such an install is committed at stage install (too late)."""
    from vector_trading.services.plugin_sources import views

    wanted = views._wanted

    def connector_too(entry_kind: str, kind: str) -> bool:
        return wanted(entry_kind, kind) or (kind == "connector" and entry_kind == "execution")

    views._wanted = connector_too


def _holds(work: Path) -> None:
    from vector_trading.errors import CancelledError
    from vector_trading.services import plugin_datasets
    from vector_trading.services.plugin_change_rules import Job

    step = Job.step

    def held(
        self: Job, stage: str, percent: float | None = None, label: str = "", **info: Any
    ) -> None:
        step(self, stage, percent, label, **info)
        _wait(work / f"hold-{self.plan.kind}-{stage}")

    Job.step = held  # type: ignore[method-assign]

    class Held:
        """The download job of a dataset, which would reach the vendor: it fetches no bar."""

        @staticmethod
        def run_download(_settings: Any, _body: Any, **kw: Any) -> dict[str, Any]:
            progress, log, cancel = kw["progress"], kw["log"], kw.get("cancel")
            log("download: VN30 1D, 1 of 1 requests")
            progress(10.0, "VN30", {})
            _wait(work / "hold-download")
            if cancel is not None and cancel.cancelled:
                raise CancelledError("the change was cancelled; nothing was installed")
            progress(100.0, "VN30", {})
            return {"rows": 0}

    setattr(plugin_datasets, "downloads", Held)  # noqa: B010


def main() -> None:
    work = Path(sys.argv[1]).resolve()
    mode, rest = sys.argv[2], sys.argv[3:]
    work.mkdir(parents=True, exist_ok=True)
    if mode == "serve":
        python = base._venv(work)
        os.execv(python, [str(python), __file__, str(work), "paired", *rest])  # noqa: S606
    if mode != "paired":
        raise SystemExit(f"unknown mode {mode!r}: serve")
    base._home(work)
    repo = base.build(work)
    _as_connector()
    base._use(work, repo)
    base._pairable(work)
    _holds(work)
    from vector_trading.cli import main as cli

    home = ["--home", str(work / "home")]
    sys.argv = ["vth", "serve", "--host", "127.0.0.1", "--port", rest[0], *home, *rest[1:]]
    cli.main()


if __name__ == "__main__":
    main()
