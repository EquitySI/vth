"""Dataset recipes from the catalog (Spec 41 section 17.3, Spec 37 CCR-37-15).

A dataset item is a recipe (``dataset.json``: ``vth.dataset.v2`` in the ``src/`` of a release,
which states its version, ``vth.dataset.v1`` in a version folder), not a file: the install reads it
with git, checks it and runs the **existing download job** (``downloads.run_download``, the one
behind ``vth data download`` and the Datasets page) into the dataset named like the item. No new
host: the ``hosts`` of a recipe must equal the ones its sources name for these downloads
(``Source.download_hosts``), a recipe that names any other host, or a source that is not installed,
is refused before anything runs, at most 4 requests and 200 symbols, one interval, and no live feed
starts.
The record of the install is kept in ``~/.vector-trading/plugins/dataset/<dataset id>.json``
(``records_dir``; a record in the former ``plugins/datasets/`` folder is still read until ``vth
plugins migrate`` moves it); a dataset of that id that vth did not install from this item is never
written over.

``remove`` deletes only the dataset vth installed from the item, and its record.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import CatalogVersion
from vector_trading.extensions.contracts import Dataset, parse_dataset
from vector_trading.extensions.release import in_src, other_version
from vector_trading.services import data as data_service
from vector_trading.services import downloads, sources
from vector_trading.services.settings import Settings

if TYPE_CHECKING:
    from vector_trading.services.plugin_install import Item

__all__ = [
    "RECIPE_BYTES",
    "former_records_dir",
    "install_dataset",
    "pin_record",
    "place_dataset",
    "recipe_rows",
    "record_of",
    "records",
    "records_dir",
    "remove_dataset",
]

RECIPE_BYTES = 20_000
RECORD_SCHEMA = "vt.plugins.dataset.v1"
_MAX_REQUESTS = 4
_MAX_SYMBOLS = 200

Notice = Callable[[str], None]
Progress = Callable[..., None]


def records_dir() -> Path:
    """Where install records are written: the folder of the ``dataset`` kind."""
    return Path.home() / ".vector-trading" / "plugins" / "dataset"


def former_records_dir() -> Path:
    """The folder of the records written before the kinds were renamed; read, never written."""
    return Path.home() / ".vector-trading" / "plugins" / "datasets"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.tmp")
    scratch.write_bytes(data)
    os.replace(scratch, path)


def _save(dataset_id: str, record: dict[str, Any]) -> None:
    """Write the record to ``records_dir`` and drop a copy left in the former folder."""
    _write(records_dir() / f"{dataset_id}.json", json.dumps(record, indent=1).encode("utf-8"))
    (former_records_dir() / f"{dataset_id}.json").unlink(missing_ok=True)


def _record_paths() -> list[Path]:
    """The record files, sorted by name: a file of ``records_dir`` hides the one of the same name
    in the former folder."""
    found: dict[str, Path] = {}
    for folder in (former_records_dir(), records_dir()):
        for path in folder.glob("*.json") if folder.is_dir() else []:
            found[path.name] = path
    return [found[name] for name in sorted(found)]


def _records() -> list[dict[str, Any]]:
    out = []
    for path in _record_paths():
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (
            isinstance(record, dict)
            and record.get("schema") == RECORD_SCHEMA
            and isinstance(record.get("dataset_id"), str)
            and path.stem == record["dataset_id"]
        ):
            out.append(record)
    return out


def records() -> list[dict[str, Any]]:
    """Every install record that reads, sorted by dataset id."""
    return _records()


def record_of(item_id: str) -> dict[str, Any] | None:
    """The record of the dataset installed from ``item_id`` (``owner/name``), or ``None``."""
    return next((r for r in _records() if r.get("id") == item_id), None)


def check_recipe(text: str, *, src: bool = False) -> Dataset:
    """The recipe of a ``dataset.json`` text after every rule; ``ConfigError`` names the first
    one it breaks. ``src`` says it is the file of a release's ``src/``, which states its version. A
    host that its sources do not name for its requests is refused here."""
    recipe = parse_dataset(text, src=src)
    if len({request.interval for request in recipe.requests}) != 1:
        raise ConfigError(
            "dataset.json: a recipe makes one dataset, so its requests share one interval"
        )
    return recipe


def recipe_rows(recipe: Dataset) -> dict[str, Any]:
    """What a page says of ``recipe`` (``recipe`` of ``vt.plugins.entry.v1``): the downloads it
    runs, the hosts they reach and the limits of a recipe. A request has its ``symbols`` or its
    ``group``; how many symbols a group has is not asked of anybody."""
    return {
        "requests": [
            {
                "source": request.source, "market": request.market, "interval": request.interval,
                "symbols": list(request.symbols), "group": request.group, "start": request.start,
            }
            for request in recipe.requests
        ],
        "hosts": list(recipe.hosts),
        "limits": {"requests": _MAX_REQUESTS, "symbols": _MAX_SYMBOLS},
    }  # fmt: skip


def _symbols(request: Any, http: Any) -> list[str]:
    """The symbols of one request: its list, or its ``group`` read from the source (the same host
    the download reaches)."""
    if request.symbols:
        return list(request.symbols)
    source = sources.get_source(request.source, http)
    market = source.market(request.market)
    if request.group not in {group.id for group in source.groups(market)}:
        raise ConfigError(f"{request.source} {request.market} has no group {request.group}")
    return [info.symbol for info in source.symbols(market, group=request.group, limit=_MAX_SYMBOLS)]


def _http(cancel: Any, log: Notice) -> sources.Http:
    """The transport of the download job (the tests give it a recorded vendor)."""
    return sources.Http(cancel=cancel, log=log)


def _doc(
    action: str, name: str, before: Any, after: Any, status: str, manifest: Any = None
) -> dict[str, Any]:
    return {
        "action": action, "name": name, "before": before, "after": after, "status": status,
        "error": None, "restart_required": False, "manifest": manifest,
    }  # fmt: skip


def _state(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None:
        return None
    return {"version": record["version"], "commit": record.get("commit")}


def _exists(settings: Settings, dataset_id: str) -> bool:
    return any((settings.data_dir / f"{dataset_id}{s}").is_file() for s in (".parquet", ".csv"))


def install_dataset(
    item: Item,
    chosen: CatalogVersion,
    *,
    settings: Settings,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
    action: str = "install",
    cancel: Any = None,
) -> dict[str, Any]:
    """Run the recipe of ``chosen`` as the download job into the dataset ``<name>``."""
    from vector_trading.services.plugin_install import read_payload

    if chosen.folder is None:
        raise ConfigError(f"{item.id} {chosen.version} has no folder")
    text, commit = read_payload(
        item, chosen.folder, "dataset.json", RECIPE_BYTES, commit=chosen.commit
    )
    return place_dataset(
        item.id, chosen.version, commit, text, src=in_src(chosen.folder),
        source={"id": item.source.id, "url": item.source.url}, settings=settings, dry_run=dry_run,
        notice=notice, progress=progress, action=action, cancel=cancel,
    )  # fmt: skip


def place_dataset(
    item_id: str,
    version: str,
    commit: str | None,
    text: str,
    *,
    src: bool,
    source: dict[str, Any],
    settings: Settings,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
    action: str = "install",
    cancel: Any = None,
) -> dict[str, Any]:
    """Check the ``dataset.json`` ``text`` of ``version`` and run it. ``src`` says it is the file of
    a ``src/`` folder, which states its version; ``source`` is what the record says of where it came
    from (``commit`` is ``None`` for a local folder)."""
    recipe = check_recipe(text, src=src)
    if src and recipe.version != version:
        raise other_version(item_id, version, str(commit), recipe.version)
    dataset_id = item_id.partition("/")[2]
    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(f"{item_id} cannot name a dataset")
    mine = record_of(item_id)
    other = next((r for r in _records() if r["dataset_id"] == dataset_id), None)
    if other is not None and other.get("id") != item_id:
        raise ConfigError(
            f"the dataset {dataset_id} was installed from {other.get('id')}; remove that first: "
            "nothing ran"
        )
    if _exists(settings, dataset_id) and mine is None:
        raise ConfigError(
            f"a dataset {dataset_id} exists that vth did not install from {item_id}; nothing ran"
        )
    for request in recipe.requests:
        what = ", ".join(request.symbols) if request.symbols else f"group {request.group}"
        notice(
            f"request: {request.source} {request.market} {request.interval} from "
            f"{request.start}: {what[:200]}"
        )
    notice(f"hosts: {', '.join(recipe.hosts)}")
    notice(f"sends: {recipe.sends}")
    manifest = {
        "kind": "dataset", "dataset_id": dataset_id, "hosts": list(recipe.hosts),
        "sends": recipe.sends, "requests": len(recipe.requests),
    }  # fmt: skip
    after = {"version": version, "commit": commit}
    if dry_run:  # the review of a change (CCR-41-33); it asks no vendor, so a group has no size
        listed = [len(r.symbols) for r in recipe.requests if r.symbols]
        shown = {
            "recipe": recipe_rows(recipe),
            "symbols": sum(listed) if len(listed) == len(recipe.requests) else None,
        }
        return _doc(action, item_id, _state(mine), after, "dry_run", {**manifest, **shown})
    http = _http(cancel, notice)
    legs = [
        {"source": r.source, "market": r.market, "symbols": _symbols(r, http), "start": r.start}
        for r in recipe.requests
    ]
    if sum(len(leg["symbols"]) for leg in legs) > _MAX_SYMBOLS:
        raise ConfigError(f"the recipe of {item_id} comes to more than {_MAX_SYMBOLS} symbols")
    body = {
        "dataset_id": dataset_id, "legs": legs, "interval": recipe.requests[0].interval,
        "start": min(r.start for r in recipe.requests), "end": None, "mode": "replace",
    }  # fmt: skip
    progress("install", 20.0, "downloading")

    def downloaded(percent: float, label: str, info: dict[str, Any]) -> None:
        if percent >= 100.0:
            return  # the file is written: the report of the result below says it
        progress("install", 20.0 + 0.75 * percent, label, **info)

    result = downloads.run_download(
        settings, body, cancel=cancel, progress=downloaded, log=notice, http=http
    )
    progress("install", 95.0, "done", **_downloaded(result))
    record = {
        "schema": RECORD_SCHEMA, "id": item_id, "version": version, "commit": commit,
        "source": source, "dataset_id": dataset_id,
        "pinned": bool(mine and mine.get("pinned")),
        "installed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }  # fmt: skip
    _save(dataset_id, record)
    rows = result.get("rows") if isinstance(result, dict) else None
    notice(f"{dataset_id}: downloaded" + (f", {rows} rows" if rows is not None else ""))
    return _doc(action, item_id, _state(mine), after, "changed", manifest)


def _downloaded(result: dict[str, Any]) -> dict[str, int]:
    """What the download made, for the job of the change (CCR-41-34): the rows of the dataset, its
    symbols, and the symbols that the vendor had no bars of."""
    return {
        "rows": int(result.get("rows") or 0),
        "symbols": len(result.get("symbols") or ()),
        "skipped": len(result.get("skipped") or ()),
    }


def remove_dataset(item_id: str, *, settings: Settings, notice: Notice) -> dict[str, Any]:
    """Delete the dataset vth installed from ``item_id``, and its record."""
    record = record_of(item_id)
    if record is None:
        raise ConfigError(f"no dataset was installed from {item_id}")
    dataset_id = str(record["dataset_id"])
    if _exists(settings, dataset_id):
        data_service.delete_dataset(settings, dataset_id)
    for folder in (records_dir(), former_records_dir()):
        (folder / f"{dataset_id}.json").unlink(missing_ok=True)
    notice(f"{item_id}: removed the dataset {dataset_id}")
    return _doc("remove", item_id, _state(record), None, "changed")


def pin_record(
    item_id: str, version: str | None, *, pinned: bool, notice: Notice
) -> dict[str, Any]:
    """Pin or unpin an installed dataset in its record: ``update`` then needs ``--version``."""
    record = record_of(item_id)
    if record is None:
        raise ConfigError(f"no dataset was installed from {item_id}")
    if version is not None and version != record["version"]:
        raise ConfigError(f"{item_id} {record['version']} is installed, not {version[:64]}")
    state = _state(record)
    action = "pin" if pinned else "unpin"
    if bool(record.get("pinned")) == pinned:
        return _doc(action, item_id, state, state, "unchanged")
    record["pinned"] = pinned
    _save(str(record["dataset_id"]), record)
    notice(f"{item_id}: " + (f"pinned at {record['version']}" if pinned else "unpinned"))
    return _doc(action, item_id, state, state, "changed")
