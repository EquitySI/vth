"""The objects every request shares."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from vector_trading.services.jobs import JobManager
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store


@dataclass
class Context:
    settings: Settings
    store: Store
    jobs: JobManager


def get_context(request: Request) -> Context:
    ctx: Context = request.app.state.ctx
    return ctx
