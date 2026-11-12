"""Weight pipeline for clipping, scaling, and portfolio risk allocation."""

__all__ = ["apply_weight_pipeline"]


def apply_weight_pipeline(raw_weights: object, risk_config: object | None = None) -> object:
    """Transform raw alpha weights through clipping, scaling, and risk rules."""
    raise NotImplementedError("apply_weight_pipeline is not yet implemented")
