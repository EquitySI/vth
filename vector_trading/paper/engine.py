"""Real-time event loop coordinating data feeds, alphas, and execution."""

__all__ = ["PaperEngine"]


class PaperEngine:
    """Coordinator executing live alpha recomputation on closed bars."""

    def __init__(
        self,
        feed: object,
        broker: object,
        alpha: object,
        profile: object,
    ) -> None:
        self.feed = feed
        self.broker = broker
        self.alpha = alpha
        self.profile = profile

    def run(self) -> None:
        """Start the paper trading event loop."""
        raise NotImplementedError("PaperEngine.run is not yet implemented")

    def stop(self) -> None:
        """Gracefully stop the paper trading event loop."""
        raise NotImplementedError("PaperEngine.stop is not yet implemented")
