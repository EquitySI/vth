"""Rolling and exponentially weighted moving window objects for Series."""

__all__ = ["Ewm", "Rolling"]


class Rolling:
    """Rolling window evaluation object for Series."""

    def __init__(self, series: object, window: int, min_periods: int | None = None) -> None:
        self.series = series
        self.window = window
        self.min_periods = min_periods

    def mean(self) -> object:
        """Compute rolling mean over the window."""
        raise NotImplementedError("Rolling.mean is not yet implemented")

    def std(self, ddof: int = 1) -> object:
        """Compute rolling standard deviation over the window."""
        raise NotImplementedError("Rolling.std is not yet implemented")

    def var(self, ddof: int = 1) -> object:
        """Compute rolling variance over the window."""
        raise NotImplementedError("Rolling.var is not yet implemented")

    def min(self) -> object:
        """Compute rolling minimum over the window."""
        raise NotImplementedError("Rolling.min is not yet implemented")

    def max(self) -> object:
        """Compute rolling maximum over the window."""
        raise NotImplementedError("Rolling.max is not yet implemented")

    def sum(self) -> object:
        """Compute rolling sum over the window."""
        raise NotImplementedError("Rolling.sum is not yet implemented")

    def median(self) -> object:
        """Compute rolling median over the window."""
        raise NotImplementedError("Rolling.median is not yet implemented")

    def skew(self) -> object:
        """Compute rolling skewness over the window."""
        raise NotImplementedError("Rolling.skew is not yet implemented")

    def kurt(self) -> object:
        """Compute rolling kurtosis over the window."""
        raise NotImplementedError("Rolling.kurt is not yet implemented")

    def quantile(self, q: float) -> object:
        """Compute rolling quantile over the window."""
        raise NotImplementedError("Rolling.quantile is not yet implemented")


class Ewm:
    """Exponentially weighted moving window evaluation object for Series."""

    def __init__(
        self,
        series: object,
        span: float | None = None,
        alpha: float | None = None,
        min_periods: int = 0,
        adjust: bool = True,
    ) -> None:
        self.series = series
        self.span = span
        self.alpha = alpha
        self.min_periods = min_periods
        self.adjust = adjust

    def mean(self) -> object:
        """Compute exponentially weighted moving average."""
        raise NotImplementedError("Ewm.mean is not yet implemented")

    def std(self) -> object:
        """Compute exponentially weighted moving standard deviation."""
        raise NotImplementedError("Ewm.std is not yet implemented")

    def var(self) -> object:
        """Compute exponentially weighted moving variance."""
        raise NotImplementedError("Ewm.var is not yet implemented")
