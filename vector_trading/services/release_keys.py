"""The public keys that sign the releases of vth: the only source of trust for ``vth update``.

Each entry is the second line of a minisign ``.pub`` file, oldest key first. A release is installed
only when one of these keys signed its ``SHA256SUMS.txt`` (see ``release_trust``). No environment
variable, file, flag or setting can add a key; an empty tuple refuses every update.

This tuple changes only through a pull request whose key id the owner of the release key confirmed
on that pull request (docs/releasing.md).
"""

from __future__ import annotations

from typing import Final

__all__ = ["RELEASE_KEYS"]

RELEASE_KEYS: Final[tuple[str, ...]] = ()
