"""An unknown id is a 404 with the JSON error body, whatever it names; a bad value for a known id
stays a 422 (Spec 26 section 7). No request here reaches a vendor or a venue."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.cli import runner
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.service import ConnectorService
from vector_trading.errors import ConfigError, DataError
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import downloads, profiles
from vector_trading.services.settings import Settings, load_settings

API = "/api/v1"
ACCOUNT = f"{API}/connectors/accounts/fake"
NONE = f"{API}/datasets/zzz_none"
#: The ids that exist: the connector ``fake`` with the account ``a``, the dataset ``syn`` (from a
#: source), the dataset ``plain`` (a sample, from no source).
KNOWN = f"{API}/datasets/syn"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    downloads.run_download(
        settings,
        {
            "source": "synthetic", "market": "random-walk", "symbols": ["ALPHA", "BRAVO"],
            "interval": "1d", "start": "2024-01-01", "end": "2024-02-01", "dataset_id": "syn",
        },
    )  # fmt: skip
    data_service.generate_sample(settings, "plain")
    return settings


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings, web_dist=settings.home / "no_ui")
    app.state.connectors = ConnectorService(settings.home, connectors={"fake": FakeConnector})
    with TestClient(app) as c:
        fields = {"api_key": "KEY-public-1", "api_secret": "not-a-secret"}
        added = c.post(
            f"{API}/connectors/accounts",
            json={"connector": "fake", "account": "a", "fields": fields},
        )
        assert added.status_code == 200, added.text
        yield c


def error(answer: Any, status: int) -> dict[str, Any]:
    """The ``error`` object of a refusal with this status."""
    assert answer.status_code == status, answer.text
    found: dict[str, Any] = answer.json()["error"]
    assert found["kind"] and found["message"] and found["request_id"]
    return found


UNKNOWN = [
    ("GET", f"{API}/connectors/zzz", "CONNECTOR_NOT_FOUND"),
    *(
        ("GET", f"{ACCOUNT}/zzz/{read}", "CONNECTOR_CONFIG")
        for read in ("account", "doctor", "fills", "instruments", "orders", "positions")
    ),
    ("GET", f"{API}/connectors/accounts/zzz/a/account", "CONNECTOR_NOT_FOUND"),
    ("POST", f"{ACCOUNT}/zzz/auth", "CONNECTOR_CONFIG"),
    ("DELETE", f"{ACCOUNT}/zzz", "CONNECTOR_CONFIG"),
    ("GET", NONE, "DataError"),
    ("GET", f"{NONE}/anomalies?a=ALPHA&b=BRAVO", "DataError"),
    ("GET", f"{NONE}/bars?symbol=ALPHA", "DataError"),
    ("GET", f"{NONE}/preview", "DataError"),
    ("GET", f"{NONE}/quotes", "DataError"),
    ("GET", f"{NONE}/stats", "DataError"),
    ("GET", f"{NONE}/values?column=symbol", "DataError"),
    ("GET", f"{NONE}/live", "DataError"),
    ("POST", f"{NONE}/live", "DataError"),
    ("DELETE", f"{NONE}/live", "DataError"),
    ("POST", f"{NONE}/refresh", "DataError"),
    ("POST", f"{NONE}/query", "DataError"),
    ("DELETE", NONE, "DataError"),
    ("GET", f"{API}/profiles/zzz_none", "ConfigError"),
    ("GET", f"{API}/sources/zzz/groups?market=factor-sim", "ConfigError"),
    ("GET", f"{API}/sources/zzz/symbols?market=factor-sim", "ConfigError"),
]


@pytest.mark.parametrize(
    ("method", "path", "kind"), UNKNOWN, ids=[f"{m} {p}" for m, p, _ in UNKNOWN]
)
def test_an_unknown_id_is_a_404(client: TestClient, method: str, path: str, kind: str) -> None:
    body = {} if method == "POST" else None
    found = error(client.request(method, path, json=body), 404)
    assert found["kind"] == kind and "zzz" in found["message"]


BAD_VALUES = [
    f"{API}/connectors/accounts/fake/-bad-/account",  # not an account name at all
    f"{KNOWN}/anomalies?a=ALPHA&b=ALPHA",
    f"{KNOWN}/anomalies?a=ALPHA&b=NOPE",
    f"{KNOWN}/bars?symbol=ALPHA&max_points=many",
    f"{KNOWN}/bars?symbol=ALPHA&from_=never",
    f"{KNOWN}/bars?symbol=ALPHA&to=2024-13-40",
    f"{KNOWN}/preview?limit=many",
    f"{KNOWN}/stats?from=never",
    f"{KNOWN}/values?column=nope",
    f"{API}/datasets/plain/quotes",  # it came from no source
    f"{API}/datasets/bad%20id",
    f"{API}/sources/synthetic/groups?market=nope",
    f"{API}/sources/synthetic/symbols?market=nope",
    f"{API}/sources/synthetic/symbols?market=factor-sim&limit=0",
]


@pytest.mark.parametrize("path", BAD_VALUES)
def test_a_bad_value_for_a_known_id_is_a_422(client: TestClient, path: str) -> None:
    error(client.get(path), 422)


def test_the_bars_name_the_date_they_cannot_read(client: TestClient) -> None:
    found = error(client.get(f"{KNOWN}/bars?symbol=ALPHA&from_=never"), 422)
    assert found["kind"] == "ConfigError" and "'never' is not a date" in found["message"]
    window = "from_=2024-01-10&to=2024-01-20T00:00:00Z"
    answer = client.get(f"{KNOWN}/bars?symbol=ALPHA&{window}")
    assert answer.status_code == 200 and answer.json()["datetime"]
    whole = client.get(f"{KNOWN}/bars?symbol=ALPHA&from_=1500-01-01&to=9999-12-30")
    assert whole.json() == client.get(f"{KNOWN}/bars?symbol=ALPHA").json()


def test_the_known_ids_still_answer(client: TestClient) -> None:
    for path in (
        f"{API}/connectors/fake",
        f"{ACCOUNT}/a/doctor",
        KNOWN,
        f"{KNOWN}/quotes",
        f"{API}/profiles/binance_spot",
        f"{API}/sources/synthetic/symbols?market=factor-sim",
    ):
        assert client.get(path).status_code == 200, path
    idle = {"dataset_id": "syn", "running": False, "job_id": None}
    assert client.get(f"{KNOWN}/live").json() == idle  # known, with no feed


def test_the_missing_source_of_a_known_dataset_is_not_an_unknown_id(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import sources

    monkeypatch.setattr(sources, "SOURCES", {})
    found = error(client.get(f"{KNOWN}/quotes"), 422)
    assert "unknown data source 'synthetic'" in found["message"]


def test_a_profile_with_a_problem_is_not_an_unknown_id(
    client: TestClient, settings: Settings
) -> None:
    text = "market_id: child\nextends: zzz_none\n"
    (settings.profiles_dir / "child.yaml").write_text(text)
    error(client.get(f"{API}/profiles/child"), 422)


def test_the_cli_code_of_an_unknown_id_is_unchanged(settings: Settings) -> None:
    with pytest.raises(DataError) as dataset:
        data_service.dataset_info(settings, "zzz_none")
    with pytest.raises(ConfigError) as profile:
        profiles.get_profile(settings, "zzz_none")
    codes = [runner.error_info(caught.value) for caught in (dataset, profile)]
    assert [(info["code"], exit_code) for info, exit_code in codes] == [
        ("DATA_ERROR", 1), ("CONFIG_ERROR", 1),
    ]  # fmt: skip
