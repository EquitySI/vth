"""VN30 futures against the VN30 index: trade the basis back to its recent average."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="vn30f_basis_reversion",
    description="Short VN30F1M when it trades rich to the VN30 index, long when cheap; "
    "enter at |z| > entry and hold until the basis returns inside exit_z",
    data={
        "instruments": ["VN30F1M", "VN30"],
        "interval": "1d",
        "align_to": "VN30F1M",
        "start": "2022-01-01",
    },
)
def vn30f_basis_reversion(
    df: DataFrame,
    target: str = "VN30F1M",
    index: str = "VN30",
    window: int = 60,
    entry: float = 1.5,
    exit_z: float = 0.25,
) -> Series:
    close = df["close"]
    spot = ta.ref(close, symbol=index)

    # the futures are scaled by a constant (one point = 100,000 VND); a z-score removes it
    basis = close.log() - spot.log()
    z = ta.ts_zscore(basis, window=window)

    long_book = ta.ts_latch(z < -entry, z > -exit_z)
    short_book = ta.ts_latch(z > entry, z < exit_z)
    weight = long_book * 1.0 - short_book * 1.0
    return weight.where(df["symbol"] == target, 0.0)
