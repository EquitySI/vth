"""Safe expression evaluator for parameter grid constraints."""

__all__ = ["evaluate_constraint"]


def evaluate_constraint(expr: str, params: dict[str, object]) -> bool:
    """Safely evaluate an AST-restricted constraint expression against parameters."""
    raise NotImplementedError("evaluate_constraint is not yet implemented")
