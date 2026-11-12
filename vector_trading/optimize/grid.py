"""Combinatorial Grid Expansion and Constraint Filtering."""

import itertools
import ast
import re
from typing import Dict, List, Any, Optional, Callable, Tuple, Union


def parse_grid_spec(spec: str) -> Tuple[str, List[Any]]:
    """Parse a grid string expression into (param_name, list_of_values).
    
    Supported formats:
        - "fast_span=[8, 10, 12]"
        - "fast_span=8..16:2" (start..stop:step)
        - "fast_span=8..16"   (step defaults to 1)
    """
    if "=" not in spec:
        raise ValueError(f"Invalid grid specification (missing '='): '{spec}'")

    param_name, val_part = spec.split("=", 1)
    param_name = param_name.strip()
    val_part = val_part.strip()

    # Format 1: [8, 10, 12] list
    if val_part.startswith("[") and val_part.endswith("]"):
        vals = ast.literal_eval(val_part)
        return param_name, list(vals)

    # Format 2: start..stop:step or start..stop
    match = re.match(r"^(\d+(?:\.\d+)?)\.\.(\d+(?:\.\d+)?)(?::(\d+(?:\.\d+)?))?$", val_part)
    if match:
        start_s, stop_s, step_s = match.groups()
        is_float = "." in start_s or "." in stop_s or (step_s and "." in step_s)
        if is_float:
            start = float(start_s)
            stop = float(stop_s)
            step = float(step_s) if step_s else 1.0
            vals = []
            curr = start
            while curr <= stop + 1e-9:
                vals.append(round(curr, 4))
                curr += step
            return param_name, vals
        else:
            start = int(start_s)
            stop = int(stop_s)
            step = int(step_s) if step_s else 1
            vals = list(range(start, stop + 1, step))
            return param_name, vals

    # Format 3: single scalar literal
    try:
        val = ast.literal_eval(val_part)
        return param_name, [val]
    except Exception:
        return param_name, [val_part]


def expand_grid(
    grid: Dict[str, Any],
    constraint: Optional[Union[Callable[[dict], bool], str]] = None,
    max_combos: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Expands candidate parameters into a Cartesian product and applies constraints."""
    keys = list(grid.keys())
    values = [grid[k] if isinstance(grid[k], (list, tuple)) else [grid[k]] for k in keys]
    combos = [dict(zip(keys, v)) for v in itertools.product(*values)]

    # Constraint filter
    if constraint:
        if callable(constraint):
            combos = [c for c in combos if constraint(c)]
        elif isinstance(constraint, str):
            # Safe evaluation with parameter dictionary
            filtered = []
            for c in combos:
                try:
                    if eval(constraint, {"__builtins__": {}}, c):
                        filtered.append(c)
                except Exception:
                    pass
            combos = filtered

    if max_combos and max_combos > 0:
        combos = combos[:max_combos]

    return combos
