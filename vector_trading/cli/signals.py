"""Signal handling for graceful cancellation of CLI commands."""

__all__ = ["install_signal_handlers"]


def install_signal_handlers(cancel_token: object) -> None:
    """Register SIGINT and SIGTERM signal handlers to trigger CancelToken."""
    raise NotImplementedError("install_signal_handlers is not yet implemented")
