"""Build the plugins that the Docker image and the desktop app include (Spec 37 section 16.6).

Usage: python scripts/bundle_plugins.py OUT [ROWS]

``ROWS`` (default: ``scripts/bundled_plugins.json``) has one row for each plugin: its ``id``, its
``version`` and the ``commit`` the plugin catalog lists for that version. Run it with the Python
that has ``vth`` installed: each package is installed there first, through the install of
``vth plugins install``. ``OUT`` is a new or empty folder, laid out as ``site-packages`` is: the
files of the plugins and the bundle record. A commit the catalog does not list stops the build and
writes nothing. Without rows nothing is read from the network.

A bundle with ``equitysi/dnse-sandbox`` must also be able to order: ``check_orders`` sends two orders
through the files in ``OUT`` to the stand-in of DNSE that the package carries. It opens no socket.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import httpx

from vector_trading.connectors.errors import ConstraintViolation
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.errors import VectorTradingError
from vector_trading.services import plugin_bundle

ROWS = Path(__file__).resolve().with_name("bundled_plugins.json")
DNSE = "vth.community_equitysi.dnse_sandbox"
CHECK_ORDERS = "--check-orders"


async def check_orders(out: Path) -> None:
    """Without market data, the normal state of DNSE's sandbox, a BUY of 100 shares at 25,000 VND
    is sent once and a BUY of 150, which is part of a lot, is refused and not sent. Run it in a
    process of its own: it changes what Python imports."""
    sys.path.insert(0, str(out))
    # The module of the stand-in holds test cases too, and imports pytest for them. None runs here.
    sys.modules["pytest"] = MagicMock()
    package = importlib.import_module(DNSE)
    testing = importlib.import_module(f"{DNSE}._dnse.testing")
    if not Path(str(package.__file__)).is_relative_to(out):
        raise SystemExit(f"{DNSE} was not read from {out}")
    venue = testing.DnseMock(as_seen=True)
    sent = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/orders"):
            body = json.loads(request.content)
            sent.append((body["symbol"], int(body["quantity"]), int(body["price"])))
        return venue.handler(request)

    keys = {"api_key": testing.API_KEY, "api_secret": testing.API_SECRET}
    sandbox = Environment.SANDBOX
    config = ConnectorConfig("dnse-sandbox", "main", sandbox, fields=keys)
    async with httpx.AsyncClient(
        base_url=package.DnseSandbox.base_urls[sandbox], transport=httpx.MockTransport(answer)
    ) as http:
        connector = package.DnseSandbox(config, http=http, clock=venue.clock)
        await connector.connect()
        await connector.auth(keys)
        await connector.auth({"otp_type": "email_otp", "passcode": testing.OTP_CODE})
        for name, qty in (("whole-lot", 100), ("part-of-a-lot", 150)):
            order = OrderRequest(
                name, "ACB", Side.BUY, OrderType.LIMIT, Decimal(qty), Decimal(25_000),
                TimeInForce.DAY,
            )  # fmt: skip
            try:
                await connector.submit(order)
            except ConstraintViolation:
                if qty == 100:
                    raise
    if sent != [("ACB", 100, 25_000)]:
        raise SystemExit(f"100 shares must be sent and 150 refused, but these were sent: {sent}")


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == CHECK_ORDERS:
        asyncio.run(check_orders(Path(argv[1])))
        return 0
    if len(argv) not in (1, 2):
        sys.stderr.write("usage: python scripts/bundle_plugins.py OUT [ROWS]\n")
        return 2
    out = Path(argv[0]).resolve()
    rows = Path(argv[1]) if len(argv) == 2 else ROWS
    try:
        lines = plugin_bundle.build(
            plugin_bundle.read_rows(rows),
            out,
            notice=lambda line: print(line, file=sys.stderr),
        )
    except VectorTradingError as exc:
        sys.stderr.write(f"bundle: {exc}\n")
        return 1
    if (out / DNSE.replace(".", "/")).is_dir():
        check = [sys.executable, str(Path(__file__).resolve()), CHECK_ORDERS, str(out)]
        if subprocess.run(check, check=False).returncode != 0:  # noqa: S603
            sys.stderr.write("bundle: the bundled equitysi/dnse-sandbox cannot order\n")
            return 1
    print(f"bundle: {len(lines)} plugins in {argv[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
