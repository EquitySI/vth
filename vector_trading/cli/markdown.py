"""Markdown formatting helpers for default terminal output."""

__all__ = ["render_key_values", "render_markdown_table"]


def render_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    """Format tabular data as a clean Markdown table string."""
    raise NotImplementedError("render_markdown_table is not yet implemented")


def render_key_values(items: dict[str, str]) -> str:
    """Format key-value pairs as a Markdown bullet list."""
    raise NotImplementedError("render_key_values is not yet implemented")
