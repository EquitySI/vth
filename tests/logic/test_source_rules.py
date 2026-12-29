"""The rules of the data sources and profiles that official plugins take over (Spec 27 sections 3.1
and 3.2, Spec 07 section 6): ``SRC-R1`` who serves a source id, ``SRC-R2`` where a source's socket
may go, ``SRC-R3`` which source counts as one without a login, ``PRF-R1`` who may write a built-in
profile's id. A failure starts with the rule.

What a rule expects is worked out here from the drawn case, never with the code under test. No test
opens a socket: what would be dialled is counted.
"""

from __future__ import annotations

import base64
import hashlib
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from unittest import mock

from logic.every import Drawn, drawn, every
from vector_trading.connectors import install_proof
from vector_trading.errors import ConfigError
from vector_trading.extensions import testing
from vector_trading.services import plugin_profiles, sources
from vector_trading.services.settings import load_settings
from vector_trading.services.sources import ws
from vector_trading.services.sources.base import Source, StreamError

# ------------------------------------------------------------------- SRC-R1: who serves an id

#: The rule's own copy of the table: id -> (the package of its row, whether core has a class).
TABLE: dict[str, tuple[str | None, bool]] = {
    "binance": ("equitysi.binance-market-data", True),
    "dnse": ("equitysi.dnse-market-data", True),
    "yahoo": ("equitysi.yahoo-market-data", True),
    "tradingview": ("equitysi.tradingview-market-data", True),
    "synthetic": (None, True),
    "okx": ("vth-data-okx", False),  # the packages of these two keep their former names
    "vietnam": ("vth-data-vietnam-ssi", False),
    "acme": (None, False),
}
OWNERS = ("equitysi", "kimnt93")
SLUGS = (
    "binance-market-data",
    "dnse-market-data",
    "yahoo-market-data",
    "tradingview-market-data",
    "synthetic",
    "okx",
    "vietnam-ssi",
    "acme",
)


class Offer(NamedTuple):
    """One installed package that has a class for ``source_id``."""

    package: str
    source_id: str
    proved: bool


def _offers(draw: Drawn) -> tuple[Offer, ...]:
    found: dict[str, Offer] = {}
    for _ in range(draw.randint(1, 4)):
        source_id = draw.choice(tuple(TABLE))
        row = TABLE[source_id][0]
        package = f"{draw.choice(OWNERS)}.{draw.choice(SLUGS)}"
        if row is not None and draw.randint(0, 1):
            package = row
        found[package] = Offer(package, source_id, draw.randint(0, 1) == 1)
    return tuple(found.values())


def _expected(offers: tuple[Offer, ...]) -> dict[str, str]:
    """source id -> the package that serves it; an id the core answers is not in it."""
    serves: dict[str, str] = {}
    for offer in sorted(offers):
        row, core = TABLE[offer.source_id]
        allowed = not core if row is None else offer.package == row and (offer.proved or not core)
        if allowed and offer.source_id not in serves:
            serves[offer.source_id] = offer.package
    return serves


@every(
    drawn(_offers),
    (Offer("equitysi.yahoo-market-data", "yahoo", True),),
    (Offer("equitysi.yahoo-market-data", "yahoo", False),),
    (Offer("kimnt93.yahoo-market-data", "yahoo", True),),
    (Offer("equitysi.synthetic", "synthetic", True),),
    (Offer("vth-data-okx", "okx", False), Offer("equitysi.acme", "okx", True)),
)
def test_src_r1_only_the_proved_plugin_of_its_row_takes_a_source_over(
    offers: tuple[Offer, ...],
) -> None:
    classes = {o.package: type("Offered", (Source,), {"id": o.source_id}) for o in offers}
    proved = {classes[o.package] for o in offers if o.proved}
    entries = [
        SimpleNamespace(
            name=o.source_id,
            dist=SimpleNamespace(name=o.package),
            load=lambda cls=classes[o.package]: cls,
        )
        for o in offers
    ]
    own = {id_: type("Own", (Source,), {"id": id_}) for id_, (_, core) in TABLE.items() if core}
    with (
        # the rule is of a core that has a class for an id with a row, so made-up ones are put in
        mock.patch.dict(sources._CORE, own),
        mock.patch.object(sources.metadata, "entry_points", return_value=entries),
        mock.patch.object(testing, "check_source", return_value=None),
        mock.patch.object(install_proof, "record_origin", return_value=None),
        mock.patch.object(
            install_proof, "problem", lambda cls, _: None if cls in proved else "no proof"
        ),
        mock.patch.object(sources.log, "warning"),
    ):
        found = sources._read_group()
        with mock.patch.object(sources, "_discovery", found):
            listed = sources._Sources(sources.CORE_SOURCES)
            served = {source_id: listed.get(source_id) for source_id in TABLE}
    expected = _expected(offers)
    for source_id in TABLE:
        want = classes[expected[source_id]] if source_id in expected else own.get(source_id)
        assert served[source_id] is want, f"SRC-R1: {source_id} of {offers}"
    refused = {o.package for o in offers} - set(expected.values())
    assert {p.package for p in found.problems} == refused, f"SRC-R1: refused by name, {offers}"


# ------------------------------------------------------------------- SRC-R2: where a socket goes

HOSTS = ("feed.example.test", "api.example.test", "example.test", "feed.example.test.other.test")
SCHEMES = ("wss", "ws", "https", "http", "WSS", "")


class Dial(NamedTuple):
    scheme: str
    user: str
    host: str
    port: str
    named: tuple[str, ...]


def _dial(draw: Drawn) -> Dial:
    return Dial(
        draw.choice(SCHEMES),
        draw.choice(("", "", "name@", "name:word@")),
        draw.choice((*HOSTS, "FEED.example.test", "")),
        draw.choice(("", ":443", ":8443", ":x")),
        tuple(host for host in HOSTS if draw.randint(0, 1)),
    )


@every(
    drawn(_dial),
    Dial("wss", "", "feed.example.test", "", ("feed.example.test",)),
    Dial("ws", "", "feed.example.test", "", ("feed.example.test",)),
    Dial("wss", "", "feed.example.test.other.test", "", ("feed.example.test",)),
)
def test_src_r2_a_source_opens_a_socket_only_over_wss_to_a_host_it_names(case: Dial) -> None:
    class Feed(Source):
        id = "feed"
        hosts = case.named

    dialled: list[str] = []
    url = f"{case.scheme}://{case.user}{case.host}{case.port}/v1"
    allowed = (
        case.scheme.lower() == "wss"
        and case.user == ""
        and case.port != ":x"
        and case.host.lower() in case.named
    )
    with mock.patch.object(ws, "_connect", lambda to, options: dialled.append(to)):
        try:
            ws.open_socket(_built(Feed), url)
        except StreamError:
            assert not allowed, f"SRC-R2: refused {url} of {case.named}"
    assert dialled == ([url] if allowed else []), f"SRC-R2: {url} of {case.named}"


def _built(cls: type[Source]) -> Source:
    """A source without its HTTP client, which no rule here uses."""
    return cls.__new__(cls)


# ------------------------------------------------------------------- SRC-R3: a source without a login


class Shipped(NamedTuple):
    installed: bool
    manifest: str | None  # the [tool.vth] lines, or None when the package ships none
    changed: bool  # the file is not the one RECORD states


FREE = 'kind = "dataset"\ncontract_revision = 1\nhosts = ["feed.example"]\nsends = "Symbols."\n'
MANIFESTS = {
    None: False,
    f"{FREE}credentials = []\n": True,
    f'{FREE}credentials = ["API_KEY"]\n': False,
    f"{FREE}credentials = [\n": False,
    f"{FREE}credentials = []\nother = 1\n": False,
    'kind = "execution"\ncontract_revision = 1\ncredentials = []\n': False,
}


def _shipped(draw: Drawn) -> Shipped:
    return Shipped(draw.randint(0, 3) > 0, draw.choice(tuple(MANIFESTS)), draw.randint(0, 3) == 0)


@every(drawn(_shipped), Shipped(True, f"{FREE}credentials = []\n", False))
def test_src_r3_only_a_manifest_that_says_so_makes_a_source_free_of_a_login(case: Shipped) -> None:
    class Feed(Source):
        id = "feed"

    text = f"[tool.vth]\n{case.manifest}".encode()
    stated = hashlib.sha256(text + (b"#" if case.changed else b"")).digest()
    digest = base64.urlsafe_b64encode(stated).rstrip(b"=").decode()
    file = SimpleNamespace(
        name="pyproject.toml",
        parts=("feed-1.dist-info", "licenses", "pyproject.toml"),
        hash=SimpleNamespace(mode="sha256", value=digest),
    )
    dist = SimpleNamespace(
        files=[] if case.manifest is None else [file], locate_file=lambda _: "/manifest"
    )
    origin = SimpleNamespace(package="equitysi.feed")
    with (
        mock.patch.object(sources, "SOURCES", {"feed": Feed} if case.installed else {}),
        mock.patch.object(install_proof, "origin_of", return_value=origin),
        mock.patch.object(sources.metadata, "distribution", return_value=dist),
        mock.patch.object(Path, "read_bytes", return_value=text),
        mock.patch.object(sources.log, "warning"),
    ):
        needs = sources.needs_login("feed")
    free = case.installed and MANIFESTS[case.manifest] and not case.changed
    assert needs is not free, f"SRC-R3: {case}"


# ------------------------------------------------------------------- PRF-R1: the id of a built-in

SETUP = (
    "currency: USDT\ntimezone: UTC\ntrading_sessions: ['00:00-24:00']\n"
    "trading_days_per_year: 365\nallow_short: false\nlot_size: 0.00001\ntaker_fee_bps: 5.0\n"
)
CATALOG = {"id": "vth-community", "url": "https://github.com/EquitySI/vth-community"}
FOLDER = {"kind": "folder", "path": "/srv/profile"}


class Placed(NamedTuple):
    owner: str
    name: str
    market_id: str
    from_catalog: bool
    persons_file: bool


def _placed(draw: Drawn) -> Placed:
    name = draw.choice(("vn-stock-hose", "binance-spot", "my-spot"))
    market_id = name.replace("-", "_")
    if draw.randint(0, 2) == 0:
        market_id = draw.choice(("vn_stock_hose", "binance_spot", "my_spot"))
    return Placed(
        draw.choice(OWNERS), name, market_id, draw.randint(0, 3) > 0, draw.randint(0, 2) == 0
    )


@every(
    drawn(_placed),
    Placed("equitysi", "vn-stock-hose", "vn_stock_hose", True, False),
    Placed("equitysi", "vn-stock-hose", "vn_stock_hose", True, True),
    Placed("kimnt93", "vn-stock-hose", "vn_stock_hose", True, False),
    Placed("equitysi", "my-spot", "vn_stock_hose", True, False),
)
def test_prf_r1_only_the_official_profile_of_its_name_takes_a_built_in_id(case: Placed) -> None:
    home = Path(tempfile.mkdtemp(prefix="vth-prf-"))
    folder = home / "profiles"
    target = folder / f"{case.market_id}.yaml"
    written = b"# written by a person\n"
    try:
        folder.mkdir()
        if case.persons_file:
            target.write_bytes(written)
        text = f"market_id: {case.market_id}\nkind: spot\n{SETUP}"
        # The loader is no part of the rule, and the two ids it is asked for are the core's own.
        with (
            mock.patch.object(Path, "home", return_value=home),
            mock.patch.object(
                plugin_profiles.profiles,
                "validate_yaml",
                return_value={"valid": True, "kind": "spot", "problems": []},
            ),
            mock.patch.object(
                plugin_profiles, "_builtin_ids", return_value={"vn_stock_hose", "binance_spot"}
            ),
            mock.patch.object(plugin_profiles.profiles, "profile_files", return_value={}),
        ):
            try:
                plugin_profiles.place_profile(
                    f"{case.owner}/{case.name}",
                    "1.0.0",
                    "0" * 40 if case.from_catalog else None,
                    text,
                    src=False,
                    source=CATALOG if case.from_catalog else FOLDER,
                    settings=load_settings({"VT_HOME": str(home), "VT_PROFILES_DIR": str(folder)}),
                    dry_run=False,
                    notice=lambda _: None,
                )
                placed = True
            except ConfigError:
                placed = False
        own_name = case.name.replace("-", "_") == case.market_id
        official = case.owner == "equitysi" and case.from_catalog
        allowed = case.market_id == "my_spot" or (own_name and official)
        assert placed is (allowed and not case.persons_file), f"PRF-R1: {case}"
        if case.persons_file:
            assert target.read_bytes() == written, f"PRF-R1: a person's file was changed, {case}"
        else:
            assert target.exists() is placed, f"PRF-R1: {case}"
    finally:
        shutil.rmtree(home, ignore_errors=True)
