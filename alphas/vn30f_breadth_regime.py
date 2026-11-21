"""VN30 futures with the VN30 stocks as a breadth gauge."""

from vector_trading import DataFrame, Series, register_alpha, ta

VN30 = (
    "ACB,BID,BSR,CTG,FPT,GAS,GVR,HDB,HPG,LPB,MBB,MCH,MSN,MWG,SAB,SHB,SSB,SSI,STB,TCB,TCX,"
    "VCB,VHM,VIB,VIC,VJC,VNM,VPB,VPL,VRE"
)


@register_alpha(
    name="vn30f_breadth_regime",
    description="Long VN30F1M when most VN30 stocks are above their trend and the index agrees; "
    "short when most are below and it agrees; flat in between",
    data={
        "instruments": ["VN30F1M", "VN30", *VN30.split(",")],
        "interval": "1d",
        "align_to": "VN30F1M",
        "start": "2022-01-01",
    },
)
def vn30f_breadth_regime(
    df: DataFrame,
    target: str = "VN30F1M",
    index: str = "VN30",
    members: str = VN30,
    anchor: str = "VCB",
    trend_span: int = 50,
    bull: float = 0.60,
    bear: float = 0.40,
) -> Series:
    close = df["close"]
    above = (close > ta.ts_ema(close, span=trend_span)) * 1.0

    # share of the member stocks above their own EMA, read back on every row through one member
    is_member = df["symbol"].isin(members.split(","))
    breadth = ta.ref(ta.cs_mean(above.where(is_member)), symbol=anchor)

    index_up = ta.ref(above, symbol=index) > 0.5
    bullish = (breadth >= bull) & index_up
    bearish = (breadth <= bear) & ~index_up

    weight = bullish * 1.0 - bearish * 1.0
    return weight.where(df["symbol"] == target, 0.0)
