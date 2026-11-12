"""CLI output formatting: JSON envelopes, tables, and exit codes."""

__all__ = ["format_json_envelope", "print_table"]


def format_json_envelope(data: object, schema: str) -> str:
    """Wrap output data into the standard JSON response envelope."""
    raise NotImplementedError("format_json_envelope is not yet implemented")


def print_table(title: str, headers: list[str], rows: list[list[str]]) -> None:
    """Render and print a styled terminal table."""
    raise NotImplementedError("print_table is not yet implemented")
