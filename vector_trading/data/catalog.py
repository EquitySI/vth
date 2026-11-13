"""Dataset catalog management and metadata sidecar tracking."""

from pathlib import Path

__all__ = ["get_dataset_metadata", "list_datasets"]


def get_dataset_metadata(path: str | Path) -> dict[str, object]:
    """Read metadata sidecar dictionary for a dataset file."""
    raise NotImplementedError("get_dataset_metadata is not yet implemented")


def list_datasets(data_dir: str | Path) -> list[dict[str, object]]:
    """List all available datasets and their metadata in the specified directory."""
    raise NotImplementedError("list_datasets is not yet implemented")
