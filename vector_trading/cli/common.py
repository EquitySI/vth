"""Shared CLI options, flag definitions, and configuration resolution."""

__all__ = ["resolve_data_path", "resolve_database_path"]


def resolve_database_path(cli_flag: str | None) -> str:
    """Resolve database path from flag, environment variable, or default."""
    raise NotImplementedError("resolve_database_path is not yet implemented")


def resolve_data_path(cli_flag: str | None) -> str:
    """Resolve panel data file path from flag, environment variable, or default."""
    raise NotImplementedError("resolve_data_path is not yet implemented")
