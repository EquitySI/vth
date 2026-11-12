"""Canonical JSON serialization and stable configuration hashing."""

__all__ = ["canonical_json", "config_hash"]


def canonical_json(data: object) -> str:
    """Serialize object to deterministic, sorted-key JSON string."""
    raise NotImplementedError("canonical_json is not yet implemented")


def config_hash(config_dict: dict[str, object]) -> str:
    """Compute deterministic SHA-256 hash of configuration dictionary."""
    raise NotImplementedError("config_hash is not yet implemented")
