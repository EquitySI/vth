"""Sliding window bar buffer for incremental real-time indicator evaluation."""

__all__ = ["BarBuffer"]


class BarBuffer:
    """Bounded sliding window holding the latest N bars per symbol."""

    def __init__(self, max_bars: int = 500) -> None:
        self.max_bars = max_bars

    def append_bar(self, bar: object) -> None:
        """Add a newly closed bar into the buffer."""
        raise NotImplementedError("BarBuffer.append_bar is not yet implemented")

    def to_dataframe(self) -> object:
        """Convert current buffer contents into a DataFrame panel."""
        raise NotImplementedError("BarBuffer.to_dataframe is not yet implemented")
