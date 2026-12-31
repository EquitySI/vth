"""The ``src/execution-profile.yaml`` of a catalog entry of the kind ``execution-profile`` (Spec 44,
Spec 41 section 17.3).

The file is the one a person saves with ``vth exec profiles save``, and the core has one reader of
it, ``services/execution/profiles/read.py``. This module is the way from the checker, the catalog
and the page of a plugin to that reader: it adds that the ``id`` of the file is the name of the
entry. The file states its version and names no host, no program and no credential.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from vector_trading.errors import ConfigError

if TYPE_CHECKING:
    from vector_trading.services.execution.profiles.model import ExecutionProfile

__all__ = ["FILENAME", "parse_execution_profile_file"]

FILENAME: Final = "execution-profile.yaml"


def parse_execution_profile_file(
    raw: str | bytes, *, name: str | None = None, version: str | None = None
) -> ExecutionProfile:
    """The execution profile of the file ``raw``; ``ConfigError`` when it breaks a rule of the
    format (its class says ``EXEC_PROFILE_INVALID``), or its ``id`` or ``version`` is another than
    the ``name`` or ``version`` of the entry."""
    from vector_trading.services.execution.profiles.read import read_profile, refusal

    try:
        found = read_profile(raw)
    except RecursionError as exc:
        raise ConfigError(f"{FILENAME} is nested too deeply.") from exc
    if name is not None and found.id != name:
        raise refusal("id", f"{found.id} is not the name of the entry", name)
    if version is not None and found.version != version:
        raise refusal("version", f"{found.version} is not the version of the entry", version)
    return found
