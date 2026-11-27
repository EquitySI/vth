"""Write the TA-Lib reference values of the ``ta`` operators (Spec 05, section 9, rule 5).

Usage: python scripts/make_ta_reference.py [output-directory]

Needs TA-Lib and polars in the interpreter that runs it (the ``reference`` extra); CI never runs
it. The default output directory is ``tests/golden/ta``. It writes:

- ``bars.csv``: 3,000 synthetic hourly bars from a seeded random walk (no market data).
- ``cases.csv``: one row per compared output: the operator, its inputs and parameters, the
  TA-Lib function it is compared with, the longest span and the bars skipped (10 x that span).
- ``reference.csv``: the TA-Lib value of every case per bar, blank inside the skipped bars.
- ``manifest.csv``: this script, the seed, the tolerance and the TA-Lib and polars versions.

``crates/vt-frame/tests/ta_reference.rs`` reads these files and compares the operators with
relative tolerance 1e-6 (Spec 05, section 9). Spans are in bars of an exponential average: a
Wilder period ``p`` smooths with ``alpha = 1 / p``, which is the span ``2p - 1`` (Spec 05,
section 3.2), and the longest span of a chain of averages is the sum of its stages' spans.
"""

from __future__ import annotations

import csv
import itertools
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path

import polars as pl
import talib

SEED = 20261127
BARS = 3000
SKIP_FACTOR = 10
RTOL = 1e-6
DIGITS = 12
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "tests" / "golden" / "ta"
PRICES = ("open", "high", "low", "close", "volume", "bench", "ret_close", "ret_bench")
C = "close"
HL = "high;low"
HLC = "high;low;close"
OHLC = "open;high;low;close"
HLCV = "high;low;close;volume"
WILDER_14 = 2 * 14 - 1
# Wilder-smoothed +DM, -DM and true range, then the Wilder average of DX.
ADX_CHAIN = 2 * WILDER_14


@dataclass(frozen=True)
class Case:
    """One operator output compared with one TA-Lib output.

    Inputs and parameters are written as in ``cases.csv``: ``high;low`` and ``window=20;k=2.0``.
    """

    operator: str
    inputs: str
    talib: str
    span: int
    params: str = ""
    talib_params: str = ""
    output: int = 0
    talib_output: int = 0
    name: str = ""
    talib_inputs: str = ""

    @property
    def column(self) -> str:
        return f"{self.operator}_{self.name}" if self.name else self.operator


def numbers(params: str) -> dict[str, float | int]:
    """``timeperiod=20;nbdev=1.0`` as keyword arguments; a value with a point is a float."""
    pairs = (p.split("=") for p in params.split(";") if p)
    return {k: float(v) if "." in v else int(v) for k, v in pairs}


def outputs(case: Case, names: tuple[str, ...], ta_index: tuple[int, ...] = ()) -> list[Case]:
    """One case per output of a multi-output operator."""
    ta_index = ta_index or tuple(range(len(names)))
    return [
        Case(
            case.operator, case.inputs, case.talib, case.span, case.params, case.talib_params,
            i, ta_index[i], name,
        )
        for i, name in enumerate(names)
    ]  # fmt: skip


PATTERNS = (
    "3blackcrows", "3whitesoldiers", "darkcloudcover", "doji", "engulfing", "eveningstar",
    "hammer", "hangingman", "harami", "invertedhammer", "marubozu", "morningstar", "piercing",
    "shootingstar",
)  # fmt: skip

# fmt: off
CASES: tuple[Case, ...] = (
    Case("ts_sma", C, "SMA", 20, "window=20", "timeperiod=20"),
    Case("ts_ema", C, "EMA", 20, "span=20", "timeperiod=20"),
    Case("ts_wma", C, "WMA", 20, "window=20", "timeperiod=20"),
    Case("ts_dema", C, "DEMA", 2 * 20, "span=20", "timeperiod=20"),
    Case("ts_tema", C, "TEMA", 3 * 20, "span=20", "timeperiod=20"),
    Case("ts_trima", C, "TRIMA", 20, "window=20", "timeperiod=20"),
    Case("ts_trima", C, "TRIMA", 21, "window=21", "timeperiod=21", name="odd"),
    Case("ts_t3", C, "T3", 6 * 5, "span=5;vfactor=0.7", "timeperiod=5;vfactor=0.7"),
    Case("ts_kama", C, "KAMA", 30, "period=10;fast_span=2;slow_span=30", "timeperiod=10"),
    *outputs(
        Case("ts_bollinger", C, "BBANDS", 20, "window=20;k=2.0",
             "timeperiod=20;nbdevup=2.0;nbdevdn=2.0;matype=0"),
        ("upper", "mid", "lower"),
    ),
    Case("ts_rsi", C, "RSI", WILDER_14, "period=14", "timeperiod=14"),
    *outputs(
        Case("ts_macd", C, "MACD", 26 + 9, "fast=12;slow=26;signal=9",
             "fastperiod=12;slowperiod=26;signalperiod=9"),
        ("macd", "signal", "hist"),
    ),
    Case("ts_roc", C, "ROC", 10, "period=10", "timeperiod=10"),
    Case("ts_mom", C, "MOM", 10, "period=10", "timeperiod=10"),
    *outputs(
        Case("ts_stoch", HLC, "STOCH", 14, "k_period=14;k_smooth=3;d_smooth=3",
             "fastk_period=14;slowk_period=3;slowk_matype=0;slowd_period=3;slowd_matype=0"),
        ("k", "d"),
    ),
    *outputs(
        Case("ts_stoch_fast", HLC, "STOCHF", 14, "k_period=14;d_smooth=3",
             "fastk_period=14;fastd_period=3;fastd_matype=0"),
        ("fastk", "fastd"),
    ),
    *outputs(
        Case("ts_stoch_rsi", C, "STOCHRSI", WILDER_14, "period=14;fastk_period=5;fastd_period=3",
             "timeperiod=14;fastk_period=5;fastd_period=3;fastd_matype=0"),
        ("fastk", "fastd"),
    ),
    Case("ts_willr", HLC, "WILLR", 14, "period=14", "timeperiod=14"),
    Case("ts_cci", HLC, "CCI", 20, "period=20", "timeperiod=20"),
    Case("ts_adx", HLC, "ADX", ADX_CHAIN, "period=14", "timeperiod=14"),
    Case("ts_adxr", HLC, "ADXR", ADX_CHAIN, "period=14", "timeperiod=14"),
    Case("ts_dx", HLC, "DX", WILDER_14, "period=14", "timeperiod=14"),
    Case("ts_plus_di", HLC, "PLUS_DI", WILDER_14, "period=14", "timeperiod=14"),
    Case("ts_minus_di", HLC, "MINUS_DI", WILDER_14, "period=14", "timeperiod=14"),
    Case("ts_plus_dm", HL, "PLUS_DM", WILDER_14, "period=14", "timeperiod=14"),
    Case("ts_minus_dm", HL, "MINUS_DM", WILDER_14, "period=14", "timeperiod=14"),
    # TA-Lib returns (aroondown, aroonup); the operator returns (aroon_up, aroon_down).
    *outputs(Case("ts_aroon", HL, "AROON", 25, "period=25", "timeperiod=25"), ("up", "down"), (1, 0)),
    Case("ts_aroon_osc", HL, "AROONOSC", 25, "period=25", "timeperiod=25"),
    Case("ts_trange", HLC, "TRANGE", 1),
    Case("ts_atr", HLC, "ATR", WILDER_14, "period=14", "timeperiod=14"),
    Case("ts_natr", HLC, "NATR", WILDER_14, "period=14", "timeperiod=14"),
    Case("ts_obv", "close;volume", "OBV", 1),
    Case("ts_ad", HLCV, "AD", 1),
    Case("ts_adosc", HLCV, "ADOSC", 10, "fast=3;slow=10", "fastperiod=3;slowperiod=10"),
    Case("ts_mfi", HLCV, "MFI", 14, "period=14", "timeperiod=14"),
    Case("ts_apo", C, "APO", 26, "fast=12;slow=26", "fastperiod=12;slowperiod=26;matype=1"),
    Case("ts_ppo", C, "PPO", 26, "fast=12;slow=26", "fastperiod=12;slowperiod=26;matype=1"),
    Case("ts_trix", C, "TRIX", 3 * 30, "period=30", "timeperiod=30"),
    Case("ts_cmo", C, "CMO", WILDER_14, "period=14", "timeperiod=14"),
    Case("ts_ultimate_osc", HLC, "ULTOSC", 28, "period1=7;period2=14;period3=28",
         "timeperiod1=7;timeperiod2=14;timeperiod3=28"),
    Case("ts_linear_regression", C, "LINEARREG_SLOPE", 14, "window=14", "timeperiod=14",
         name="slope"),
    Case("ts_linear_regression", C, "LINEARREG_INTERCEPT", 14, "window=14", "timeperiod=14",
         output=1, name="intercept"),
    Case("ts_tsf", C, "TSF", 14, "window=14", "timeperiod=14"),
    # TA-Lib STDDEV and VAR are the population statistics.
    Case("ts_std", C, "STDDEV", 20, "window=20;ddof=0", "timeperiod=20;nbdev=1.0"),
    Case("ts_var", C, "VAR", 20, "window=20;ddof=0", "timeperiod=20;nbdev=1.0"),
    Case("ts_corr", "close;bench", "CORREL", 20, "window=20", "timeperiod=20"),
    # TA-Lib BETA(a, b) is cov(ra, rb) / var(ra) of the returns; the operator gets the returns.
    Case("ts_beta", "ret_close;ret_bench", "BETA", 60, "window=60", "timeperiod=60",
         talib_inputs="bench;close"),
    Case("ts_max", C, "MAX", 20, "window=20", "timeperiod=20"),
    Case("ts_min", C, "MIN", 20, "window=20", "timeperiod=20"),
    Case("ts_sum", C, "SUM", 20, "window=20", "timeperiod=20"),
    Case("ts_median", C, "MEDIAN", 20, "window=20", "timeperiod=20"),
    Case("ts_kurtosis", C, "KURTOSIS", 30, "window=30", "timeperiod=30"),
    Case("ts_mass_index", HL, "MASSI", 25, "fast=9;slow=25", "fastperiod=9;slowperiod=25"),
    Case("ts_eom", "high;low;volume", "EMV", 14, "window=14;divisor=10000.0",
         "timeperiod=14;volumedivisor=10000.0"),
    Case("ts_volume_osc", "volume", "PVO", 28, "fast=14;slow=28",
         "fastperiod=14;slowperiod=28;matype=0"),
    Case("ts_bop", OHLC, "BOP", 1),
    Case("ts_psar", HL, "SAR", 50, "af_step=0.02;af_max=0.2", "acceleration=0.02;maximum=0.2"),
    Case("tf_average_price", OHLC, "AVGPRICE", 1),
    Case("tf_median_price", HL, "MEDPRICE", 1),
    Case("tf_typical_price", HLC, "TYPPRICE", 1),
    Case("tf_weighted_close", HLC, "WCLPRICE", 1),
    *(Case(f"cdl_{p}", OHLC, f"CDL{p.upper()}", 10) for p in PATTERNS),
)
# fmt: on


def make_bars(seed: int, n: int) -> dict[str, list[float | None]]:
    """A seeded random walk of hourly OHLCV bars plus a correlated benchmark close."""
    rng = random.Random(seed)  # noqa: S311 - fixture data, not a secret
    close = 100.0
    bench = 50.0
    columns: dict[str, list[float | None]] = {name: [] for name in PRICES}
    for _ in range(n):
        common = rng.gauss(0.0, 0.006)
        open_ = close * math.exp(rng.gauss(0.0, 0.002))
        close = open_ * math.exp(common + rng.gauss(0.0, 0.008))
        columns["open"].append(open_)
        columns["high"].append(max(open_, close) * (1.0 + abs(rng.gauss(0.0, 0.004))))
        columns["low"].append(min(open_, close) * (1.0 - abs(rng.gauss(0.0, 0.004))))
        columns["close"].append(close)
        columns["volume"].append(1000.0 + rng.random() * 9000.0)
        bench = bench * math.exp(common + rng.gauss(0.0, 0.005))
        columns["bench"].append(bench)
    return columns


def rounded(columns: dict[str, list[float | None]]) -> dict[str, list[float | None]]:
    """The bars at the precision they are written with, so both sides read the same numbers."""
    return {
        name: [None if v is None else float(f"{v:.{DIGITS}g}") for v in values]
        for name, values in columns.items()
    }


def with_returns(columns: dict[str, list[float | None]]) -> dict[str, list[float | None]]:
    """Adds the simple returns of the close and the benchmark (``None`` on the first bar)."""
    for name in ("close", "bench"):
        values = [v for v in columns[name] if v is not None]
        columns[f"ret_{name}"] = [None, *(b / a - 1.0 for a, b in itertools.pairwise(values))]
    return columns


def run_case(case: Case, bars: dict[str, list[float | None]]) -> list[float | None]:
    """The TA-Lib output of one case, ``None`` where TA-Lib gives NaN."""
    names = (case.talib_inputs or case.inputs).split(";")
    series = [pl.Series(name, bars[name], dtype=pl.Float64) for name in names]
    result = getattr(talib, case.talib)(*series, **numbers(case.talib_params))
    output = result[case.talib_output] if isinstance(result, tuple) else result
    return [None if v is None or math.isnan(v) else float(v) for v in output.to_list()]


def text(value: float | None) -> str:
    return "" if value is None else f"{value:.{DIGITS}g}"


def write(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else DEFAULT_OUT
    out.mkdir(parents=True, exist_ok=True)
    bars = rounded(with_returns(rounded(make_bars(SEED, BARS))))
    write(
        out / "bars.csv",
        ["bar", *PRICES],
        [[str(i), *(text(bars[name][i]) for name in PRICES)] for i in range(BARS)],
    )
    columns: list[list[float | None]] = []
    case_rows: list[list[str]] = []
    for case in CASES:
        skip = SKIP_FACTOR * case.span
        values = run_case(case, bars)
        missing = [i for i in range(skip, BARS) if values[i] is None]
        if missing:
            raise SystemExit(f"{case.column}: TA-Lib gives no value at bar {missing[0]}")
        columns.append([None if i < skip else v for i, v in enumerate(values)])
        case_rows.append(
            [
                case.column, case.operator, case.inputs, case.params, str(case.output),
                case.talib, str(case.talib_output), str(case.span), str(skip),
            ]
        )  # fmt: skip
    write(
        out / "cases.csv",
        ["column", "operator", "inputs", "params", "output", "talib", "talib_output", "span",
         "skip"],
        case_rows,
    )  # fmt: skip
    write(
        out / "reference.csv",
        ["bar", *(case.column for case in CASES)],
        [[str(i), *(text(column[i]) for column in columns)] for i in range(BARS)],
    )
    write(
        out / "manifest.csv",
        ["key", "value"],
        [
            ["generator", "scripts/make_ta_reference.py"],
            ["ta_lib_python", talib.__version__],
            ["ta_lib_c", talib.__ta_version__.decode().split(" ")[0]],
            ["polars", pl.__version__],
            ["seed", str(SEED)],
            ["bars", str(BARS)],
            ["digits", str(DIGITS)],
            ["skip_factor", str(SKIP_FACTOR)],
            ["rtol", repr(RTOL)],
        ],
    )
    print(f"wrote {len(CASES)} cases over {BARS} bars to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
