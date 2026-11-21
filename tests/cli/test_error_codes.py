"""Every error class maps to its error code and exit code (Spec 13 section 3.4)."""

import pytest

from vector_trading import errors
from vector_trading.cli.runner import error_info

CASES = [
    (errors.ConfigError, "CONFIG_ERROR", 1),
    (errors.ProfileValidationError, "PROFILE_INVALID", 1),
    (errors.DataError, "DATA_ERROR", 1),
    (errors.AlphaNotFoundError, "ALPHA_NOT_FOUND", 1),
    (errors.DuplicateAlphaError, "ALPHA_DUPLICATE", 1),
    (errors.AlphaImportError, "ALPHA_IMPORT", 1),
    (errors.AlphaOutputError, "ALPHA_OUTPUT", 1),
    (errors.BannedMethodError, "BANNED_METHOD", 1),
    (errors.StoreError, "STORE_ERROR", 1),
    (errors.PaperError, "PAPER_ERROR", 1),
    (errors.LookaheadBiasError, "LOOKAHEAD", 3),
    (errors.CancelledError, "CANCELLED", 4),
    (errors.InternalError, "INTERNAL", 2),
]


@pytest.mark.parametrize(("cls", "code", "exit_code"), CASES)
def test_each_error_class_has_its_code_and_exit_code(
    cls: type[Exception], code: str, exit_code: int
) -> None:
    error, got = error_info(cls("something went wrong"))
    assert (error["code"], got) == (code, exit_code)
    assert error["message"] == "something went wrong"


def test_an_unknown_exception_is_internal() -> None:
    error, code = error_info(RuntimeError("boom"))
    assert (error["code"], code) == ("INTERNAL", 2)
