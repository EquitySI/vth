"""The objects every request shares."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request

from vector_trading.services.jobs import JobManager
from vector_trading.services.settings import Settings
from vector_trading.services.sources import Http
from vector_trading.services.store import Store


@dataclass
class Context:
    settings: Settings
    store: Store
    jobs: JobManager
    #: Builds the HTTP client of a download (tests inject a mock transport).
    http_factory: Callable[[Any, Callable[[str], None] | None], Http] | None = None
    #: dataset id -> id of its running live feed job
    live: dict[str, str] = field(default_factory=dict)
    #: held while a feed is looked up and started, so a dataset never gets two
    live_lock: threading.Lock = field(default_factory=threading.Lock)

    def make_http(
        self, cancel: Any = None, log: Callable[[str], None] | None = None
    ) -> Http | None:
        return self.http_factory(cancel, log) if self.http_factory else None


def get_context(request: Request) -> Context:
    ctx: Context = request.app.state.ctx
    return ctx
