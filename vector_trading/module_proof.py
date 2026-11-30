"""Which text a plain-import module ran (Spec 06 section 3.5). Standard library only.

The look-ahead check sends the module of a plain-import alpha or operator to a fresh process as
text. That text must be the one the running module came from, constants, defaults and helpers
included, not whatever the file holds when the check runs. So when such a function registers
while its module's body runs, :func:`record` reads the module file and keeps the text for that
function only when the text compiles to exactly the code object of that body (pytest's assertion
rewriting is applied first for a module pytest imported). :func:`proven_text` gives that text
later, or the reason there is none. Values changed in memory after the body ran are not seen.

Recording never raises: any error means "no record", and the check then refuses the function.
It reads only the module's own file and keeps the text in memory.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
import types
from typing import Any

_LOCK = threading.Lock()
#: id of a registered function -> (the function, the text its module's body was compiled from,
#: or None, and the reason when None).
_BY_FUNCTION: dict[int, tuple[Any, str | None, str]] = {}
#: id of a module body's code object -> (that code object, its text or None, the reason).
_BY_BODY: dict[int, tuple[types.CodeType, str | None, str]] = {}

NOT_RECORDED = (
    "the check cannot tell which text its module ran: it must be registered while its module is "
    "imported, at the top level of the module's file"
)


def record(fn: Any) -> None:
    """Keep, for the plain function ``fn``, the text of the module whose body is registering it,
    when that text is proven to be what the body was compiled from. Does nothing for another kind
    of object, a module without a ``.py`` file, ``__main__``, or a call outside the body of
    ``fn``'s own module. Never raises."""
    try:
        _record(fn)
    except Exception:  # recording must never make a registration fail
        with _LOCK:
            _BY_FUNCTION.pop(id(fn), None)


def _record(fn: Any) -> None:
    if type(fn) is not types.FunctionType:
        return
    scope = fn.__globals__
    name = scope.get("__name__")
    file = scope.get("__file__")
    if not isinstance(name, str) or name == "__main__":
        return
    if not isinstance(file, str) or not file.endswith(".py"):
        return
    frame: types.FrameType | None = sys._getframe(2)
    while frame is not None and not (
        frame.f_globals is scope and frame.f_code.co_name == "<module>"
    ):
        frame = frame.f_back
    if frame is None:
        with _LOCK:
            _BY_FUNCTION.pop(id(fn), None)
        return
    body = frame.f_code
    with _LOCK:
        known = _BY_BODY.get(id(body))
    if known is None or known[0] is not body:
        text, reason = _text_of(file, body, scope)
        known = (body, text, reason)
        with _LOCK:
            _BY_BODY[id(body)] = known
    with _LOCK:
        _BY_FUNCTION[id(fn)] = (fn, known[1], known[2])


def _text_of(file: str, body: types.CodeType, scope: dict[str, Any]) -> tuple[str | None, str]:
    changed = (
        f"its module file {file} is not the text its module ran (the file changed during the "
        "import, or a loader or a stale .pyc gave other code): restart the program"
    )
    try:
        data, text = read_source(file)
        if compile(data, file, "exec", dont_inherit=True) == body:
            return text, ""
        if _rewritten_by_pytest(scope) and _pytest_code(data, file) == body:
            return text, ""
    except (OSError, SyntaxError, ValueError, LookupError):
        pass
    return None, changed


def read_source(file: str) -> tuple[bytes, str]:
    """The bytes of the module file ``file`` and its text decoded as Python's import decodes it:
    by its coding cookie or byte order mark (UTF-8 otherwise), with universal newlines. Every
    reading of a module's text for the check goes through here."""
    with open(file, "rb") as handle:
        data = handle.read()
    return data, importlib.util.decode_source(data)


def _rewritten_by_pytest(scope: dict[str, Any]) -> bool:
    loader = scope.get("__loader__")
    return type(loader).__module__ == "_pytest.assertion.rewrite" and (
        "_pytest.assertion.rewrite" in sys.modules
    )


def _pytest_code(data: bytes, file: str) -> types.CodeType:
    import ast

    rewrite = sys.modules["_pytest.assertion.rewrite"]
    tree = ast.parse(data, filename=file)
    rewrite.rewrite_asserts(tree, data, file, None)
    code: types.CodeType = compile(tree, file, "exec", dont_inherit=True)
    return code


def proven_text(fn: Any) -> tuple[str | None, str]:
    """``(text, "")``: the text of the module body that registered ``fn``, as proven by
    :func:`record`; ``(None, reason)`` when there is no proven text."""
    with _LOCK:
        known = _BY_FUNCTION.get(id(fn))
    if known is None or known[0] is not fn:
        return None, NOT_RECORDED
    return known[1], known[2]
