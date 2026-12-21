"""A demo data source: daily bars from the demo feed."""

from datetime import datetime
from typing import Any

from vector_trading.extensions.contracts import Bar, Chunk, DownloadRequest, Market, Source

URL = "https://api.demo-feed.com/v1/bars"


class DemoSource(Source):
    id = "kimnt93-demo"
    name = "Demo feed"
    description = "Daily bars of the demo feed."
    hosts = ("api.demo-feed.com",)
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        return [Chunk(symbol, request.start, request.end) for symbol in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        rows: list[dict[str, Any]] = self.http.get_json(URL, {"symbol": chunk.symbol})
        return [
            Bar(
                datetime.fromisoformat(r["end"]),
                r["open"],
                r["high"],
                r["low"],
                r["close"],
                r["volume"],
            )
            for r in rows
        ]
