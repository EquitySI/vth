"""The five market profiles that left the core, as their official plugins install them.

``tests/fixtures/profiles/`` holds the texts; ``test_moved_profiles.py`` keeps each at the hash its
plugin has. A test that needs a leveraged, a short or a Vietnamese profile puts one into its home.
"""

from __future__ import annotations

import shutil
from pathlib import Path

FOLDER = Path(__file__).parent / "fixtures" / "profiles"

#: The first 16 digits of ``profile_hash``: what saved runs and strategies hold.
HASHES = {
    "binance_perp": "cd4266d0552ab0ed",
    "vn_futures_vn30": "a4455c67f4b5839f",
    "vn_stock_hnx": "f06ab408e29b2a73",
    "vn_stock_hose": "b36cbcfa051f01df",
    "vn_stock_upcom": "123031a78c5ac7db",
}


def text(profile_id: str) -> str:
    return (FOLDER / f"{profile_id}.yaml").read_text(encoding="utf-8")


def put(profiles_dir: Path, *ids: str) -> None:
    """The files of ``ids`` in the profiles folder of a home, as an installed plugin leaves them."""
    profiles_dir.mkdir(parents=True, exist_ok=True)
    for profile_id in ids:
        shutil.copyfile(FOLDER / f"{profile_id}.yaml", profiles_dir / f"{profile_id}.yaml")
