"""Data panel fingerprinting for reproducible backtests and audit trails."""

__all__ = ["compute_fingerprint"]


def compute_fingerprint(df: object) -> str:
    """Compute a deterministic hash fingerprint of a bar panel DataFrame."""
    raise NotImplementedError("compute_fingerprint is not yet implemented")
