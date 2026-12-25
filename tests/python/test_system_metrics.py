"""The system sampler and ``GET /api/v1/system/sample`` (Spec 41 section 8.6, host API 2).

``psutil`` is replaced by a fake for every figure that has a rule (the disks that are real, the rate of the
network, the one process), and the machine is really sampled once. The route is refused for a plugin that
lacks ``system.read``; a manifest that holds ``system.read`` and a ``connect`` is refused at install.
"""

from __future__ import annotations

import json
import os
import re
from collections import namedtuple
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.manifest import parse_js_manifest
from vector_trading.server.app import create_app
from vector_trading.server.routes import system_metrics as gate
from vector_trading.services import js_plugins, plugin_js, system_metrics
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
Memory = namedtuple("Memory", "total used percent")
Swap = namedtuple("Swap", "total used")
Partition = namedtuple("Partition", "device mountpoint fstype")
Usage = namedtuple("Usage", "total used")
Net = namedtuple("Net", "bytes_sent bytes_recv")
MemInfo = namedtuple("MemInfo", "rss")


class FakeProcess:
    def __init__(self, pid: int) -> None:
        self.pid = pid

    def oneshot(self) -> Any:
        from contextlib import nullcontext

        return nullcontext()

    def cpu_percent(self, interval: float | None = None) -> float:
        assert interval is None
        return 12.34

    def memory_info(self) -> MemInfo:
        return MemInfo(rss=50_000_000)

    def num_threads(self) -> int:
        return 7

    def create_time(self) -> float:
        return 0.0

    def cmdline(self) -> list[str]:
        raise AssertionError("the command line of the process must never be read")

    def environ(self) -> dict[str, str]:
        raise AssertionError("the environment of the process must never be read")


class FakePsutil:
    """Just what the sampler may call: anything else raises."""

    def __init__(self) -> None:
        self.net = Net(bytes_sent=1000, bytes_recv=4000)
        self.partitions = [
            Partition("/dev/nvme0n1p2", "/", "ext4"),
            Partition(
                "/dev/nvme0n1p2", "/var/lib/docker/btrfs", "ext4"
            ),  # a second mount, same device
            Partition("/dev/nvme0n1p1", "/boot/efi", "vfat"),
            Partition("tmpfs", "/tmp", "tmpfs"),  # noqa: S108
            Partition("proc", "/proc", "proc"),
            Partition("sysfs", "/sys", "sysfs"),
            Partition("/dev/loop3", "/snap/core/1", "squashfs"),
            Partition("/dev/sdb1", "/run/media/usb", "ext4"),
            Partition("/dev/sdc1", "/mnt/gone", "ext4"),
            Partition("/dev/sdd1", "/mnt/empty", "ext4"),
        ]
        self.pids: list[int] = []
        self.net_calls: list[dict[str, Any]] = []

    def Process(self, pid: int) -> FakeProcess:
        self.pids.append(pid)
        return FakeProcess(pid)

    def cpu_percent(self, interval: float | None = None, percpu: bool = False) -> list[float]:
        assert interval is None and percpu
        return [10.0, 20.0, 30.04, 40.0]

    def virtual_memory(self) -> Memory:
        return Memory(total=16_000, used=4_000, percent=25.04)

    def swap_memory(self) -> Swap:
        return Swap(total=2_000, used=500)

    def disk_partitions(self, all: bool = False) -> list[Partition]:
        assert all is False
        return self.partitions

    def disk_usage(self, mount: str) -> Usage:
        if mount == "/mnt/gone":
            raise PermissionError(mount)
        if mount == "/mnt/empty":
            return Usage(total=0, used=0)
        return Usage(total=1000, used=250)

    def net_io_counters(self, pernic: bool = False) -> Net:
        assert pernic is False, "the network is the totals of all interfaces only"
        self.net_calls.append({"pernic": pernic})
        return self.net

    def net_connections(self, *args: Any, **kwargs: Any) -> list[Any]:
        raise AssertionError("no connection is ever listed")

    def net_if_addrs(self) -> dict[str, Any]:
        raise AssertionError("no address is ever read")

    def process_iter(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no other process is ever listed")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def fake() -> FakePsutil:
    return FakePsutil()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def sampler(fake: FakePsutil, clock: Clock) -> system_metrics.Sampler:
    return system_metrics.Sampler(load=lambda: fake, clock=clock, sleep=clock.sleep, pid=4242)


# ---------------------------------------------------------------------- the figures


def test_a_sample_has_the_five_metrics_of_the_spec(sampler: system_metrics.Sampler) -> None:
    body = sampler.sample()
    assert list(body) == ["at", "cpu", "memory", "disk", "network", "process"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z", body["at"])
    assert body["cpu"] == {"percent": 25.0, "cores": [10.0, 20.0, 30.0, 40.0]}
    assert body["memory"] == {
        "used": 4000, "total": 16000, "percent": 25.0, "swap_used": 500, "swap_total": 2000,
    }  # fmt: skip
    assert body["process"] == {
        "pid": 4242, "cpu_percent": 12.3, "rss": 50_000_000, "threads": 7,
        "uptime_s": body["process"]["uptime_s"],
    }  # fmt: skip
    assert body["process"]["uptime_s"] > 0
    json.dumps(body)


def test_a_key_is_present_only_when_its_metric_was_asked_for(
    sampler: system_metrics.Sampler,
) -> None:
    assert list(sampler.sample(["memory", "cpu"])) == ["at", "cpu", "memory"]
    assert list(sampler.sample(("process",))) == ["at", "process"]


@pytest.mark.parametrize("metrics", [[], ["cpu", "gpu"], ["processes"], [""]])
def test_a_metric_that_does_not_exist_is_invalid(
    sampler: system_metrics.Sampler, metrics: list[str]
) -> None:
    with pytest.raises(system_metrics.Invalid):
        sampler.sample(metrics)


def test_the_disks_are_real_filesystems_only(sampler: system_metrics.Sampler) -> None:
    disks = sampler.sample(["disk"])["disk"]
    assert disks == [
        {"mount": "/", "fs": "ext4", "used": 250, "total": 1000},
        {"mount": "/boot/efi", "fs": "vfat", "used": 250, "total": 1000},
    ]


def test_the_network_is_totals_only_and_a_rate_over_time(
    sampler: system_metrics.Sampler, fake: FakePsutil, clock: Clock
) -> None:
    first = sampler.sample(["network"])["network"]
    # The first call waits for a baseline: no counter moved, so the rate is 0, not a guess.
    assert clock.slept and first == {"rx_bytes_per_s": 0.0, "tx_bytes_per_s": 0.0}
    clock.now += 2.0
    fake.net = Net(bytes_sent=1000 + 600, bytes_recv=4000 + 2000)
    assert sampler.sample(["network"])["network"] == {
        "rx_bytes_per_s": 1000.0, "tx_bytes_per_s": 300.0,
    }  # fmt: skip
    # A call at once again is the same rate, not a rate over nothing.
    assert sampler.sample(["network"])["network"] == {
        "rx_bytes_per_s": 1000.0, "tx_bytes_per_s": 300.0,
    }  # fmt: skip


def test_a_counter_that_went_back_is_a_rate_of_zero(
    sampler: system_metrics.Sampler, fake: FakePsutil, clock: Clock
) -> None:
    sampler.sample(["network"])
    clock.now += 2.0
    fake.net = Net(bytes_sent=1, bytes_recv=1)
    assert sampler.sample(["network"])["network"] == {"rx_bytes_per_s": 0.0, "tx_bytes_per_s": 0.0}


def test_the_rate_after_a_long_pause_is_measured_again(
    sampler: system_metrics.Sampler, fake: FakePsutil, clock: Clock
) -> None:
    sampler.sample(["network", "cpu"])
    slept = len(clock.slept)
    clock.now += 3600.0  # an hour with no call: a mean over it would say nothing
    fake.net = Net(bytes_sent=1000 + 10**9, bytes_recv=4000 + 10**9)
    body = sampler.sample(["network", "cpu"])
    assert len(clock.slept) > slept
    assert body["network"]["rx_bytes_per_s"] < 10**9 / 3600 * 10  # not a mean over the hour


def test_process_is_the_vth_process_only(sampler: system_metrics.Sampler, fake: FakePsutil) -> None:
    body = sampler.sample()["process"]
    assert fake.pids == [4242]
    assert set(body) == {"pid", "cpu_percent", "rss", "threads", "uptime_s"}


def test_the_default_sampler_asks_for_its_own_process(fake: FakePsutil, clock: Clock) -> None:
    system_metrics.Sampler(load=lambda: fake, clock=clock, sleep=clock.sleep).sample(["process"])
    assert fake.pids == [os.getpid()]


# ---------------------------------------------------------------------- no psutil


def _cannot_import() -> Any:
    raise system_metrics.Unavailable("no psutil")


def test_a_build_without_psutil_is_unavailable(clock: Clock) -> None:
    sampler = system_metrics.Sampler(load=_cannot_import, clock=clock, sleep=clock.sleep)
    with pytest.raises(system_metrics.Unavailable):
        sampler.sample()


def test_the_loader_turns_a_failed_import_into_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert system_metrics.available() is True
    monkeypatch.setattr(system_metrics, "_psutil_module", None)
    assert system_metrics.available() is False
    with pytest.raises(system_metrics.Unavailable):
        system_metrics.Sampler().sample()


def test_psutil_is_a_plain_import_so_the_desktop_bundle_carries_it() -> None:
    """PyInstaller finds modules by reading the imports: a load by name at run time would be left out."""
    source = Path(system_metrics.__file__).read_text(encoding="utf-8")
    assert re.search(r"^\s+import psutil as _psutil_module", source, re.MULTILINE)
    assert "import_module" not in source


def sample_validator() -> Any:
    import jsonschema

    from vector_trading.extensions import manifest as manifest_module

    schema = manifest_module.load_plugin_schema()
    return jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/systemSample", "$defs": schema["$defs"]}
    )


def test_a_sample_is_what_the_schema_of_the_wire_protocol_says(
    sampler: system_metrics.Sampler,
) -> None:
    validator = sample_validator()
    validator.validate(sampler.sample())
    for metrics in (["cpu"], ["disk", "network"], ["process", "memory"]):
        validator.validate(sampler.sample(metrics))


def test_the_real_machine_gives_a_sample() -> None:
    body = system_metrics.Sampler().sample()
    assert 0.0 <= body["cpu"]["percent"] <= 100.0
    assert len(body["cpu"]["cores"]) >= 1
    memory = body["memory"]
    assert 0 < memory["used"] <= memory["total"]
    assert 0.0 <= memory["percent"] <= 100.0
    assert all(set(disk) == {"mount", "fs", "used", "total"} for disk in body["disk"])
    assert all(disk["fs"] not in ("proc", "sysfs", "tmpfs") for disk in body["disk"])
    assert all(not disk["mount"].startswith(("/proc", "/sys", "/dev")) for disk in body["disk"])
    assert body["network"]["rx_bytes_per_s"] >= 0.0
    assert body["process"]["pid"] == os.getpid()
    assert body["process"]["rss"] > 0
    assert body["process"]["threads"] >= 1
    sample_validator().validate(body)


# ---------------------------------------------------------------------- the route


def manifest(name: str = "monitor", **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": "vth.plugin.v1",
        "name": name,
        "title": "Monitor",
        "version": "1.0.0",
        "entry": "index.html",
        "host_api": 2,
        "permissions": ["system.read"],
        "connect": [],
        "sends": "Nothing leaves the machine.",
    }
    body.update(extra)
    return body


def put(root: Path, name: str = "monitor", **extra: Any) -> Path:
    folder = root / name / "folder"
    folder.mkdir(parents=True)
    (folder / "vth-plugin.json").write_text(json.dumps(manifest(name, **extra)), encoding="utf-8")
    (folder / "index.html").write_text(
        "<!doctype html><html><head></head></html>", encoding="utf-8"
    )
    return folder


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "plugins-js"
    folder.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(folder))
    return folder


@pytest.fixture
def client(
    tmp_path: Path, root: Path, fake: FakePsutil, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    home = tmp_path / "home"
    for name in ("data", "alphas", "profiles"):
        (home / name).mkdir(parents=True)
    settings: Settings = load_settings({"VT_HOME": str(home)}).ensure()
    monkeypatch.setattr(
        system_metrics,
        "_shared",
        system_metrics.Sampler(load=lambda: fake, clock=clock, sleep=clock.sleep, pid=4242),
    )
    with TestClient(create_app(settings, web_dist=None), headers=HEADERS) as started:
        yield started


def test_the_route_answers_a_sample_for_a_plugin_with_system_read(
    root: Path, client: TestClient
) -> None:
    put(root)
    answer = client.get("/api/v1/system/sample", params={"plugin": "equitysi/monitor"})
    assert answer.status_code == 200
    assert list(answer.json()) == ["at", "cpu", "memory", "disk", "network", "process"]
    assert answer.json()["process"]["pid"] == 4242


def test_the_route_limits_the_metrics(root: Path, client: TestClient) -> None:
    put(root)
    answer = client.get(
        "/api/v1/system/sample", params={"plugin": "equitysi/monitor", "metrics": "cpu,memory"}
    )
    assert list(answer.json()) == ["at", "cpu", "memory"]


def test_an_unknown_metric_is_invalid(root: Path, client: TestClient) -> None:
    put(root)
    answer = client.get(
        "/api/v1/system/sample", params={"plugin": "equitysi/monitor", "metrics": "cpu,gpu"}
    )
    assert answer.status_code == 422
    assert answer.json()["error"]["kind"] == "INVALID"


@pytest.mark.parametrize(
    "extra",
    [
        {"host_api": 1, "permissions": ["market.read"], "connect": ["wss://stream.example.com"]},
        {"permissions": ["usage.read"]},
        {"permissions": []},
    ],
)
def test_a_plugin_without_system_read_is_refused(
    root: Path, client: TestClient, extra: dict[str, Any]
) -> None:
    put(root, **extra)
    answer = client.get("/api/v1/system/sample", params={"plugin": "equitysi/monitor"})
    assert answer.status_code == 403
    assert answer.json()["error"]["kind"] == "PERMISSION"


def test_a_plugin_that_is_not_installed_is_not_found(client: TestClient) -> None:
    answer = client.get("/api/v1/system/sample", params={"plugin": "equitysi/nobody"})
    assert answer.status_code == 404
    assert answer.json()["error"]["kind"] == "NOT_FOUND"


def test_a_call_without_a_plugin_is_refused(root: Path, client: TestClient) -> None:
    put(root)
    assert client.get("/api/v1/system/sample").status_code == 422


def test_a_build_without_psutil_answers_unavailable(
    root: Path, client: TestClient, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(root)
    monkeypatch.setattr(
        system_metrics,
        "_shared",
        system_metrics.Sampler(load=_cannot_import, clock=clock, sleep=clock.sleep),
    )
    answer = client.get("/api/v1/system/sample", params={"plugin": "equitysi/monitor"})
    assert answer.status_code == 503
    assert answer.json()["error"]["kind"] == "UNAVAILABLE"


def test_the_route_is_read_only(root: Path, client: TestClient) -> None:
    put(root)
    for method in ("post", "put", "delete", "patch"):
        answer = getattr(client, method)(
            "/api/v1/system/sample", params={"plugin": "equitysi/monitor"}
        )
        assert answer.status_code in (404, 405)


# ---------------------------------------------------------------------- the install rule


def test_a_manifest_with_system_read_and_a_connect_is_refused(tmp_path: Path) -> None:
    for permission in ("system.read", "usage.read"):
        with pytest.raises(ConfigError, match="connect must be empty"):
            parse_js_manifest(
                json.dumps(manifest(permissions=[permission], connect=["wss://stream.example.com"]))
            )


def test_a_manifest_with_system_read_and_no_connect_is_accepted() -> None:
    found = parse_js_manifest(json.dumps(manifest()))
    assert (found.host_api, found.permissions, found.connect) == (2, ("system.read",), ())


def test_the_install_refuses_system_read_with_a_connect_and_copies_nothing(
    tmp_path: Path, root: Path
) -> None:
    source = tmp_path / "bad"
    source.mkdir()
    (source / "vth-plugin.json").write_text(
        json.dumps(manifest("bad", connect=["https://example.org"])), encoding="utf-8"
    )
    (source / "index.html").write_text("<!doctype html>", encoding="utf-8")
    with pytest.raises(ConfigError, match="connect must be empty"):
        plugin_js.js_install(
            "bad", url=None, commit=None, path=str(source), folder=None, dry_run=True,
            notice=lambda _line: None, progress=lambda *_a, **_k: None,
        )  # fmt: skip
    assert list(root.iterdir()) == []


# ---------------------------------------------------------------------- the shim of the plugin


def test_the_shim_has_vth_system_and_vth_usage_only_for_host_api_2(
    root: Path, client: TestClient
) -> None:
    put(root, "newer")
    put(
        root, "older", host_api=1, permissions=["market.read"], connect=["wss://stream.example.com"]
    )
    newer = client.get("/plugins-static/newer/folder/__vth__/shim.js")
    older = client.get("/plugins-static/older/folder/__vth__/shim.js")
    assert newer.status_code == older.status_code == 200
    for name in ("system.sample", "system.subscribe", "usage.summary", "usage.subscribe"):
        assert f'"{name}"' in newer.text
        assert f'"{name}"' not in older.text
    assert "window.vth.system" in newer.text
    assert "vth.system" not in older.text
    assert "vth.usage" not in older.text
    # The part both share is the same: only the two namespaces are added.
    assert older.text.count("market.datasets") == newer.text.count("market.datasets") == 1


# ---------------------------------------------------------------------- the plugin id


def test_a_bare_name_is_the_official_owners_plugin(root: Path, client: TestClient) -> None:
    put(root)
    bare = client.get(
        "/api/v1/system/sample", params={"plugin": "equitysi/monitor", "metrics": "cpu"}
    )
    full = client.get("/api/v1/system/sample", params={"plugin": "vth/monitor", "metrics": "cpu"})
    assert bare.status_code == full.status_code == 200
    assert list(bare.json()) == list(full.json()) == ["at", "cpu"]


def test_a_plugin_of_another_owner_is_not_found(root: Path, client: TestClient) -> None:
    put(root)
    answer = client.get("/api/v1/system/sample", params={"plugin": "someone/monitor"})
    assert answer.status_code == 404
    assert answer.json()["error"]["kind"] == "NOT_FOUND"


@pytest.mark.parametrize(
    "plugin",
    [
        "vth/monitor/extra",
        "/monitor",
        "monitor/",
        "../monitor",
        "vth/../monitor",
        "Vth/monitor",
        "a b",
        "vth//monitor",
    ],
)
def test_an_id_that_is_not_owner_slash_name_is_invalid(
    root: Path, client: TestClient, plugin: str
) -> None:
    put(root)
    answer = client.get("/api/v1/system/sample", params={"plugin": plugin})
    assert answer.status_code == 422
    assert answer.json()["error"]["kind"] == "INVALID"


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/system/sample/monitor",
        "/api/v1/system/sample/vth/monitor",
        "/api/v1/system/vth/monitor/sample",
        "/api/v1/system/monitor/sample",
    ],
)
def test_the_identity_is_never_a_path_segment(root: Path, client: TestClient, path: str) -> None:
    put(root)
    answer = client.get(path)
    # Not an API route: the app's page fallback answers (HTML), never a sample.
    assert answer.status_code in (404, 405) or answer.headers["content-type"].startswith(
        "text/html"
    )
    assert '"cpu"' not in answer.text


# ---------------------------------------------------------------------- the official owner only


def put_owned(root: Path, owner: str, name: str = "monitor", **extra: Any) -> None:
    folder = root / owner / name / "folder"
    folder.mkdir(parents=True)
    (folder / "vth-plugin.json").write_text(json.dumps(manifest(name, **extra)), encoding="utf-8")
    (folder / "index.html").write_text(
        "<!doctype html><html><head></head></html>", encoding="utf-8"
    )


@pytest.mark.parametrize("plugin", ["equitysi/monitor", "vth/monitor"])
def test_a_plugin_of_the_official_owner_with_system_read_is_allowed(
    root: Path, client: TestClient, plugin: str
) -> None:
    put_owned(root, ids.MAINTAINER_OWNER)
    answer = client.get("/api/v1/system/sample", params={"plugin": plugin, "metrics": "cpu"})
    assert answer.status_code == 200
    assert list(answer.json()) == ["at", "cpu"]


@pytest.mark.parametrize("owner", ["someone", "equitysi-labs", "vth-community"])
def test_a_plugin_of_another_owner_with_system_read_is_refused(
    root: Path, client: TestClient, owner: str
) -> None:
    put_owned(root, owner)
    answer = client.get("/api/v1/system/sample", params={"plugin": f"{owner}/monitor"})
    assert answer.status_code == 403
    assert answer.json()["error"]["kind"] == "PERMISSION"
    assert '"cpu"' not in answer.text


@pytest.mark.parametrize(
    "plugin",
    ["someone/equitysi/monitor", "equitysi/../someone/monitor", "someone/../monitor", "./monitor"],
)
def test_a_path_style_identity_is_refused(root: Path, client: TestClient, plugin: str) -> None:
    put_owned(root, ids.MAINTAINER_OWNER)
    put_owned(root, "someone")
    answer = client.get("/api/v1/system/sample", params={"plugin": plugin})
    assert answer.status_code == 422
    assert answer.json()["error"]["kind"] == "INVALID"
    assert '"cpu"' not in answer.text


# -------------------------------------------------------- an official id from another address

READS = {
    "system.read": "/api/v1/system/sample?metrics=cpu",
    "usage.read": "/api/v1/usage/summary?group_by=day",
    "broker.read": "/api/v1/broker-read/accounts?at=now",
}
STRANGER = {"kind": "git", "url": "https://github.com/equitysi-x/monitor", "folder": "monitor"}


def put_from(root: Path, source: dict[str, Any] | None, runtime: str | None = None) -> None:
    """``equitysi/monitor`` 1.0.0 with every permission, whose install record says ``source``."""
    folder = root / ids.MAINTAINER_OWNER / "monitor" / "1.0.0"
    folder.mkdir(parents=True)
    worker = {"runtime": runtime, "host_api": 4, "entry": "main.js"} if runtime else {"host_api": 3}
    body = manifest("monitor", version="1.0.0", permissions=list(READS), **worker)
    (folder / "vth-plugin.json").write_text(json.dumps(body), encoding="utf-8")
    (folder / body["entry"]).write_text("x", encoding="utf-8")
    record = {"owner": "equitysi", "commit": "a" * 40, "source": source}
    if source is not None:
        (folder / "install.json").write_text(json.dumps(record), encoding="utf-8")
    current = {"version": "1.0.0", "pinned": False, "installed_at": "2026-12-24T00:00:00Z"}
    (folder.parent / "current.json").write_text(json.dumps(current), encoding="utf-8")


@pytest.mark.parametrize("permission", list(READS))
def test_an_official_id_from_a_strangers_address_reads_nothing(
    root: Path, client: TestClient, permission: str
) -> None:
    put_from(root, STRANGER)
    for plugin in ("equitysi/monitor", "vth/monitor"):
        answer = client.get(f"{READS[permission]}&plugin={plugin}")
        assert (answer.status_code, answer.json()["error"]["kind"]) == (403, "PERMISSION")
        assert "install the page from the catalog" in answer.json()["error"]["message"]


@pytest.mark.parametrize("permission", list(READS))
@pytest.mark.parametrize(
    "source",
    [
        {"kind": "catalog", "id": "github", "url": "https://x.example.test/c", "index_commit": "a"},
        {"kind": "git", "url": "https://github.com/equitysi/monitor", "folder": "monitor"},
        {"kind": "folder", "path": "/x/monitor"},
        None,
    ],
    ids=["catalog", "address", "folder", "no record"],
)
def test_an_official_page_and_a_local_folder_keep_their_access(
    root: Path, source: dict[str, Any] | None, permission: str
) -> None:
    put_from(root, source)
    assert gate.require_runtime("equitysi/monitor", permission) is None


def test_a_worker_from_a_strangers_address_reads_what_any_worker_may(root: Path) -> None:
    put_from(root, STRANGER, runtime="worker")
    assert gate.require_runtime("equitysi/monitor", "system.read") is None
    assert gate.require_runtime("equitysi/monitor", "usage.read") is None
    refused = gate.require_runtime("equitysi/monitor", "broker.read")
    assert refused is not None and refused.status_code == 403
