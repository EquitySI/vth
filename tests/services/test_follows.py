"""The follow list and the supervisor that keeps its feeds alive (Spec 27 section 4.2). The
supervisor runs on a fake clock with fake feeds; the last test kills a real ``vth serve`` on a
temporary home. The source is the offline ``synthetic`` one: no test reaches a network."""

from __future__ import annotations

import itertools
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

from vector_trading import _core
from vector_trading.cli.main import app as cli_app
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import downloads, follows
from vector_trading.services.jobs import Job
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources.synthetic import SyntheticSource

NOW = datetime(2026, 12, 22, 8, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


def download(settings: Settings, dataset_id: str = "demo", days_ago: int = 3) -> None:
    today = datetime.now(UTC).date()
    downloads.run_download(
        settings,
        {
            "source": "synthetic", "market": "random-walk", "symbols": ["ALPHA", "BRAVO"],
            "interval": "1d", "start": (today - timedelta(days=days_ago + 20)).isoformat(),
            "end": (today - timedelta(days=days_ago)).isoformat(), "dataset_id": dataset_id,
        },
    )  # fmt: skip


def vth(settings: Settings, *args: str) -> tuple[int, dict[str, Any]]:
    result = CliRunner().invoke(cli_app, [*args, "--json", "--home", str(settings.home)])
    assert result.stdout, result.output
    return result.exit_code, json.loads(result.stdout)


# ---- the list ------------------------------------------------------------------------------


def test_nothing_is_followed_until_a_person_asks(settings: Settings) -> None:
    download(settings)
    assert follows.followed(settings) == []
    assert follows.listing(settings) == {"running": False, "items": []}


def test_the_list_survives_a_restart(settings: Settings) -> None:
    download(settings)
    assert follows.follow(settings, "demo", NOW) is True
    assert follows.follow(settings, "demo") is False  # already there: its date stays
    again = load_settings({"VT_HOME": str(settings.home)})
    assert follows.followed(again) == [follows.Follow("demo", "2026-12-22T08:00:00Z")]
    assert follows.unfollow(again, "demo") is True
    assert follows.unfollow(again, "demo") is False
    assert follows.followed(settings) == []


def test_only_a_dataset_a_feed_can_keep_current_is_followed(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ConfigError, match="invalid"):
        follows.follow(settings, "../demo")
    with pytest.raises(DataError, match="not downloaded"):
        follows.follow(settings, "demo")
    data_service.generate_sample(settings, "made")
    with pytest.raises(ConfigError):
        follows.follow(settings, "made")  # it came from no source
    download(settings)
    monkeypatch.setattr(SyntheticSource, "modes", ("offline",))
    with pytest.raises(ConfigError, match=r"only loads history.*vth data refresh demo"):
        follows.follow(settings, "demo")
    assert follows.followed(settings) == []


@pytest.mark.parametrize("text", ["{", "[]", '{"schema": "other", "items": []}'])
def test_a_list_that_cannot_be_read_is_named_and_not_overwritten(
    settings: Settings, text: str
) -> None:
    download(settings)
    path = settings.data_dir / follows.FOLDER / "list.json"
    path.parent.mkdir()
    path.write_text(text)
    with pytest.raises(ConfigError, match="follow list"):
        follows.follow(settings, "demo")
    assert path.read_text() == text


# ---- the supervisor on a fake clock ----------------------------------------------------------


@dataclass
class Desk:
    """A supervisor with a clock the test moves and feeds the test ends."""

    settings: Settings
    seconds: float = 0.0
    started: list[tuple[str, float]] = field(default_factory=list)
    jobs: list[Job] = field(default_factory=list)
    refuse: str | None = None
    #: What a new feed says of its source: it answers, unless a test says otherwise.
    trouble: str | None = None

    def __post_init__(self) -> None:
        self.supervisor = follows.FollowSupervisor(
            self.settings,
            self.start,
            clock=lambda: self.seconds,
            now=lambda: NOW + timedelta(seconds=self.seconds),
        )

    def start(self, dataset_id: str) -> Job:
        self.started.append((dataset_id, self.seconds))
        if self.refuse:
            raise DataError(self.refuse)
        job = Job("live", f"live {dataset_id}")
        job.set_state("running")
        job.trouble = self.trouble
        self.jobs.append(job)
        return job

    def dies(self, message: str = "the venue is down") -> None:
        self.jobs[-1].error = {"code": "DATA_ERROR", "message": message}
        self.jobs[-1].set_state("failed")

    def run(self, seconds: int) -> None:
        """Tick once a second for ``seconds``."""
        for _ in range(seconds):
            self.supervisor.tick()
            self.seconds += 1.0

    def item(self) -> dict[str, Any]:
        (item,) = follows.listing(self.settings)["items"]
        return item


@pytest.fixture
def desk(settings: Settings) -> Desk:
    download(settings)
    follows.follow(settings, "demo", NOW)
    return Desk(settings)


def test_a_home_where_nobody_followed_starts_no_feed(settings: Settings) -> None:
    download(settings)
    desk = Desk(settings)
    desk.run(100)
    assert desk.started == [] and follows.followed(settings) == []
    desk.supervisor.stop()


def test_the_first_follow_of_a_home_is_answered_with_the_server_that_runs(
    settings: Settings,
) -> None:
    download(settings)
    desk = Desk(settings)
    desk.run(1)  # the server was up before anybody followed anything
    code, out = vth(settings, "data", "follow", "demo")
    assert code == 0 and out["data"]["running"] is True
    assert out["data"]["items"][0]["state"] == "starting"
    desk.run(1)
    assert desk.item()["state"] == "running"
    desk.supervisor.stop()


def test_a_dead_feed_is_started_again_after_a_pause(desk: Desk) -> None:
    desk.run(3)
    assert desk.started == [("demo", 0.0)] and desk.item()["state"] == "running"
    desk.dies()
    desk.run(1)  # seen at 3 s
    waiting = desk.item()
    assert waiting["state"] == "waiting" and waiting["error"] == "the venue is down"
    assert waiting["next_try"] == "2026-12-22T08:00:18Z" and waiting["restarts"] == 1
    desk.run(30)
    assert desk.started == [("demo", 0.0), ("demo", 18.0)]
    assert desk.item() == {
        "dataset": "demo", "since": "2026-12-22T08:00:00Z", "state": "running",
        "restarts": 1, "error": None, "next_try": None,
    }  # fmt: skip


def test_a_feed_runs_only_while_its_source_answers(desk: Desk) -> None:
    """A job that runs is not enough: the words of its last failure stay until the next answer."""

    def shown() -> tuple[str, str | None, str | None]:
        item = desk.item()
        return item["state"], item["error"], item["next_try"]

    desk.trouble = ""
    desk.run(2)
    assert shown() == ("starting", None, None)  # no answer yet, and nothing went wrong
    desk.jobs[-1].trouble = "no route to the venue"
    desk.run(1)
    assert shown() == ("starting", "no route to the venue", None)
    desk.jobs[-1].trouble = None
    desk.run(1)
    assert shown() == ("running", None, None)
    desk.jobs[-1].trouble = "x" * 600
    desk.run(1)
    assert shown() == ("starting", "x" * 500, None)
    desk.dies("the fifth failure")
    desk.run(1)
    waiting, error, next_try = shown()
    assert (waiting, error) == ("waiting", "the fifth failure") and next_try is not None
    desk.run(16)
    assert len(desk.jobs) == 2 and desk.jobs[-1].state == "running"
    assert shown() == ("starting", "the fifth failure", None) and desk.item()["restarts"] == 1
    desk.jobs[-1].trouble = None
    desk.run(1)
    assert shown() == ("running", None, None)


def test_the_pause_grows_to_five_minutes_and_never_spins(desk: Desk) -> None:
    desk.refuse = "no route to the venue"
    desk.run(3600)
    times = [at for _, at in desk.started]
    gaps = [later - earlier for earlier, later in itertools.pairwise(times)]
    assert gaps[:6] == [15.0, 30.0, 60.0, 120.0, 240.0, 300.0]
    assert set(gaps[6:]) == {300.0} and len(times) < 20


def test_a_feed_that_ran_ten_minutes_waits_the_first_pause_again(desk: Desk) -> None:
    for _ in range(4):  # 15, 30, 60, then 120 s
        desk.run(1)
        while not desk.jobs or desk.jobs[-1].state != "running":
            desk.run(1)
        desk.dies()
    desk.run(1)
    while desk.jobs[-1].state != "running":
        desk.run(1)
    desk.run(int(follows.HEALTHY_AFTER))
    desk.dies()
    died = desk.seconds
    desk.run(30)
    assert desk.started[-1] == ("demo", died + follows.FIRST_PAUSE)


def test_a_dataset_taken_off_the_list_has_its_feed_cancelled(desk: Desk) -> None:
    desk.run(2)
    follows.unfollow(desk.settings, "demo")
    desk.run(1)
    assert desk.jobs[0].cancel_token.cancelled
    desk.jobs[0].set_state("cancelled")
    desk.run(100)
    assert len(desk.started) == 1


def test_a_feed_a_person_cancelled_is_not_started_again(desk: Desk) -> None:
    desk.run(2)
    desk.jobs[0].cancel_token.cancel()
    desk.jobs[0].set_state("cancelled")
    desk.run(100)
    assert len(desk.started) == 1 and follows.followed(desk.settings) == []


def test_a_followed_dataset_whose_file_is_gone_waits_for_it(desk: Desk) -> None:
    file = desk.settings.data_dir / "demo.parquet"
    kept = file.read_bytes()
    file.unlink()
    desk.run(10)
    assert desk.started == [] and desk.item()["state"] == "missing"
    file.write_bytes(kept)
    desk.run(1)
    assert desk.item()["state"] == "running"


def test_one_failing_dataset_does_not_stop_another(desk: Desk) -> None:
    download(desk.settings, "other")
    follows.follow(desk.settings, "other", NOW)
    real = desk.supervisor._start

    def start(dataset_id: str) -> Job:
        if dataset_id == "demo":
            raise DataError("this one is broken")
        return real(dataset_id)

    desk.supervisor._start = start
    desk.run(5)
    states = {i["dataset"]: i["state"] for i in follows.listing(desk.settings)["items"]}
    assert states == {"demo": "waiting", "other": "running"}


def test_one_supervisor_per_home_and_the_next_takes_over_the_list(desk: Desk) -> None:
    desk.run(1)
    second = Desk(desk.settings)
    second.run(5)
    assert second.started == []
    desk.supervisor.stop()
    assert desk.jobs[0].cancel_token.cancelled
    assert follows.listing(desk.settings)["running"] is False
    assert desk.item()["state"] == "stopped"  # stopping a server keeps the follow
    second.run(1)
    assert [name for name, _ in second.started] == ["demo"]
    second.supervisor.stop()


def test_a_list_broken_while_the_server_runs_leaves_the_feeds_alone(desk: Desk) -> None:
    desk.run(1)
    path = desk.settings.data_dir / follows.FOLDER / "list.json"
    path.write_text("{")
    desk.run(5)
    assert not desk.jobs[0].cancel_token.cancelled and len(desk.started) == 1


# ---- the commands and a real server ----------------------------------------------------------


def test_a_followed_short_dataset_never_grows_backwards(settings: Settings) -> None:
    """Each start of the feed asks for the overlap of two days; the dataset is one hour old."""
    first = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(hours=3)
    downloads.run_download(
        settings,
        {
            "source": "synthetic", "market": "random-walk", "symbols": ["ALPHA"],
            "interval": "1m", "start": first.isoformat(),
            "end": (first + timedelta(hours=1)).isoformat(), "dataset_id": "demo",
        },
    )  # fmt: skip
    file = settings.data_dir / "demo.parquet"
    old = pl.read_parquet(file)
    assert old.height == 60

    def feed(dataset_id: str) -> Job:
        job = Job("live", f"live {dataset_id}")
        downloads.run_live(
            settings, dataset_id, _core.CancelToken(), lambda kind, payload: None, max_polls=1
        )
        job.error = {"code": "DATA_ERROR", "message": "the venue is down"}
        job.set_state("failed")
        return job

    clock = itertools.count(0, 1000)
    supervisor = follows.FollowSupervisor(settings, feed, clock=lambda: float(next(clock)))
    follows.follow(settings, "demo", NOW)
    for _ in range(3):  # the feed, and two starts after it ended
        supervisor.tick()
    supervisor.stop()
    new = pl.read_parquet(file)
    assert new.height > old.height and new["datetime"].min() == first + timedelta(minutes=1)
    assert new.head(old.height).equals(old), "the stored bars changed"


def test_the_commands_follow_list_and_unfollow(settings: Settings) -> None:
    download(settings)
    code, out = vth(settings, "data", "follow", "demo")
    assert code == 0 and out["schema"] == "vt.data.follow.v1", out
    assert out["data"]["dataset"] == "demo" and out["data"]["following"] is True
    code, out = vth(settings, "data", "follow", "--list")
    assert code == 0 and out["data"]["running"] is False
    assert [(i["dataset"], i["state"]) for i in out["data"]["items"]] == [("demo", "stopped")]
    code, out = vth(settings, "data", "unfollow", "demo")
    assert code == 0 and out["data"]["items"] == [] and out["data"]["following"] is False
    for argv in ((), ("demo", "--list")):
        code, out = vth(settings, "data", "follow", *argv)
        assert code != 0 and out["error"]["code"] == "CONFIG_ERROR"


def test_deleting_a_dataset_stops_following_it(settings: Settings) -> None:
    download(settings)
    follows.follow(settings, "demo")
    assert vth(settings, "data", "delete", "demo")[0] == 0
    assert follows.followed(settings) == []


def _serve(home: Path) -> subprocess.Popen[bytes]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    return subprocess.Popen(
        [str(Path(sys.executable).parent / "vth"), "serve", "--host", "127.0.0.1",
         "--port", str(port), "--home", str(home)],
        env=env, cwd=home, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip


def _until(what: str, check: Callable[[], bool], server: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 90
    while not check():
        assert server.poll() is None, f"the server ended before {what}"
        assert time.monotonic() < deadline, f"timed out: {what}"
        time.sleep(0.2)


@pytest.mark.skipif(os.name != "posix", reason="SIGKILL")
def test_a_killed_server_comes_back_to_its_follows_and_appends_without_duplicates(
    settings: Settings,
) -> None:
    file = settings.data_dir / "demo.parquet"

    def rows() -> pl.DataFrame:
        return pl.read_parquet(file.read_bytes())

    def feeds() -> bool:
        listing = follows.listing(settings)
        return listing["running"] and listing["items"][0]["state"] == "running"

    download(settings)
    old = rows()
    saved = {path: path.read_bytes() for path in settings.data_dir.glob("demo.*")}
    assert vth(settings, "data", "follow", "demo")[0] == 0
    first = _serve(settings.home)
    try:
        _until(
            "the feed adds the bars since the download", lambda: rows().height > old.height, first
        )
        _until("the feed is reported", feeds, first)
    finally:
        first.send_signal(signal.SIGKILL)
        first.wait(30)
    full = rows()
    code, out = vth(settings, "data", "follow", "--list")
    assert code == 0 and out["data"]["running"] is False
    assert [i["dataset"] for i in out["data"]["items"]] == ["demo"]

    for path, content in saved.items():  # as it was before: the server missed these bars
        path.write_bytes(content)
    assert rows().equals(old)
    second = _serve(settings.home)
    try:
        _until("the feed adds what it missed", lambda: rows().height >= full.height, second)
        _until("the feed is reported again", feeds, second)
        code, out = vth(settings, "data", "follow", "--list")
        assert code == 0 and out["data"]["running"] is True
    finally:
        second.send_signal(signal.SIGTERM)
        second.wait(60)
    after = rows()
    assert after.select("symbol", "datetime").is_duplicated().sum() == 0
    assert full.join(after, on=["symbol", "datetime"], how="anti").is_empty()
    steps = after.sort("symbol", "datetime").select(pl.col("datetime").diff().over("symbol"))
    assert set(steps["datetime"].drop_nulls()) == {timedelta(days=1)}  # no gap, no second copy
    assert follows.followed(settings)[0].dataset == "demo"  # a stop keeps the follow
