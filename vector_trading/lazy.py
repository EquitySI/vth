"""Heavy libraries imported on first use (BACK-02).

A module that needs polars, httpx or yaml only inside its functions takes the library from here
with one import line, ``from vector_trading.lazy import polars as pl``, so importing the module
does not import the library. Type checkers see the real module. At run time the name is a
:class:`LazyModule`: the first attribute read (``pl.DataFrame``) imports the library, and every
read is answered by the library itself, so a name patched on it later is seen too. Nothing is
put in ``sys.modules`` before that, so ``"polars" in sys.modules`` still says whether the library
loaded.
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import TYPE_CHECKING, Any


class LazyModule(ModuleType):
    """Stands in for the module ``name`` until an attribute of it is read."""

    def _module(self) -> ModuleType:
        found = self.__dict__.get("_lazy_target")
        if found is None:
            found = importlib.import_module(self.__name__)
            self.__dict__["_lazy_target"] = found
        return found

    def __getattr__(self, attribute: str) -> Any:
        if attribute.startswith("__") and attribute.endswith("__"):
            raise AttributeError(attribute)  # copy, pickle and introspection probes
        return getattr(self._module(), attribute)

    def __dir__(self) -> list[str]:
        return dir(self._module())

    def __repr__(self) -> str:
        return f"<lazy module {self.__name__!r}>"


def lazy(name: str) -> Any:
    """A stand-in for the module ``name`` that imports it on the first attribute read."""
    return LazyModule(name)


if TYPE_CHECKING:
    import httpx as httpx
    import polars as polars
    import yaml as yaml
else:
    httpx = lazy("httpx")
    polars = lazy("polars")
    yaml = lazy("yaml")
