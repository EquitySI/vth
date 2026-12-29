import type { TutorialLesson } from "../types";

export const lesson03FirstAlphaBacktest: TutorialLesson = {
  id: "03-first-alpha-backtest",
  order: 3,
  title: "Thực hành Backtest: Từ Dataset, Viết Alpha Đầu Tiên đến Phân Tích Kết Quả",
  summary:
    "Hướng dẫn thực chiến từng bước: chuẩn bị dữ liệu trong Datasets / OHLCV store, viết chiến lược Alpha bằng Python API, thực thi backtest trên CLI và Web Studio, và phân tích chi tiết báo cáo Runs.",
  level: "basic",
  topic: "usage",
  readMinutes: 16,
  keyTerms: [
    "vth data sample",
    "vth data inspect",
    "vth data download",
    "vth ohlcv sync",
    "vth backtest",
    "Alpha",
    "register_alpha",
    "equity curve",
    "MetricsGrid",
    "RiskPanel",
    "Runs",
    "Trang alpha",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Chuẩn bị Dữ liệu: Tải Dataset và Đồng bộ vào OHLCV store",
    },
    {
      kind: "paragraph",
      text: "Để bắt đầu nghiên cứu một chiến lược quant, bước đầu tiên luôn là chuẩn bị dữ liệu lịch sử sạch và được định dạng chuẩn. Vector Trading Harness hỗ trợ tải dữ liệu trực tiếp từ các sàn hoặc tạo dữ liệu mẫu ngẫu nhiên để kiểm thử.",
    },
    {
      kind: "code",
      language: "bash",
      title: "Các lệnh CLI chuẩn bị dữ liệu lịch sử",
      code: `# 1. Tạo tập dữ liệu mẫu tổng hợp (mặc định lưu tại data/sample_panel.parquet với dataset id 'sample_panel')
vth data sample

# 2. Kiểm tra schema, số dòng và dải thời gian của file Parquet (theo đường dẫn) hoặc xem theo dataset id
vth data inspect data/sample_panel.parquet
vth data show sample_panel

# 3. Hoặc tải dữ liệu thực tế từ Binance Spot (market spot-usdt, khung 1 ngày); cài plugin của nguồn dữ liệu một lần
vth plugins install equitysi/binance-market-data
vth data download --source binance --market spot-usdt --symbols BTCUSDT,ETHUSDT,SOLUSDT --interval 1d --id crypto_1d

# 4. Đồng bộ các dataset đã tải vào kho OHLCV store tập trung
vth ohlcv sync

# 5. Kiểm tra catalog các thanh bar đã sẵn sàng để truy vấn
vth ohlcv catalog`,
    },
    {
      kind: "paragraph",
      text: "Trên Web UI, bạn có thể thực hiện thao tác tương tự bằng cách truy cập trang Datasets (/research/datasets), bấm nút 'Download data' (mở /research/datasets/download), chọn nguồn dữ liệu (Binance, DNSE, Vietnam, Yahoo), nhập danh sách symbols và bấm Download. Tiến trình tải sẽ được hiển thị trực tiếp theo thời gian thực qua luồng job SSE. Sau đó, trong bảng Storage của trang Datasets (/research/datasets?panel=storage), bấm 'Sync datasets' để đưa toàn bộ thanh bar vào kho tập trung.",
    },
    {
      kind: "heading",
      text: "2. Viết Chiến Lược Alpha Đầu Tiên với Python API",
    },
    {
      kind: "paragraph",
      text: "Trong Vector Trading Harness, một chiến lược alpha là một hàm Python thuần tuý được đánh dấu bằng decorator @register_alpha. Hàm này nhận vào tham số đầu tiên là một DataFrame (được bọc từ Rust Polars, không phải pandas) và trả về một Series biểu thị trọng số mục tiêu (target weights) phân bổ cho từng mã tài sản.",
    },
    {
      kind: "code",
      language: "python",
      title: "Mã nguồn hoàn chỉnh chiến lược sample_momentum.py",
      code: `"""Sample Cross-Sectional Momentum Alpha Strategy."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="sample_momentum",
    description="Cross-sectional momentum filtered by 50-day EMA trend and RSI",
)
def sample_momentum(
    df: DataFrame,
    lookback: int = 20,
    ema_span: int = 50,
    rsi_max: float = 70.0,
    top_pct: float = 0.20,
) -> Series:
    # 1. Bộ lọc xu hướng (Trend Filter): giá đóng cửa vượt trên EMA 50 phiên
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)

    # 2. Bộ lọc vùng quá mua (Overbought Filter): RSI 14 phiên dưới 70
    rsi = ta.ts_rsi(df["close"], period=14)
    not_overbought = rsi < rsi_max

    # 3. Tính toán đà tăng trưởng % (Percentage Momentum) theo cửa sổ lookback
    mom = df["close"].pct_change(lookback)

    # 4. Xếp hạng phân vị cắt ngang (Cross-sectional Ranking) giữa các tài sản trong rổ
    ranks = ta.cs_rank(mom)

    # 5. Phân bổ vị thế mua (Long) cho nhóm top quantile thỏa mãn điều kiện
    long_condition = (ranks >= (1.0 - top_pct)) & trend & not_overbought
    return long_condition * 1.0`,
    },
    {
      kind: "bullets",
      items: [
        "ta.ts_ema(Series, span=N): Tính đường trung bình động hàm mũ theo chuỗi thời gian (time-series EMA).",
        "ta.ts_rsi(Series, period=N): Tính chỉ số sức mạnh tương đối RSI chuẩn causal.",
        "ta.cs_rank(Series): Tính thứ hạng tương đối (từ 0.0 đến 1.0) giữa tất cả các tài sản cùng một mốc thời gian bar.",
        "df['close'].pct_change(lookback): Tính tỷ lệ thay đổi giá so với N bar trong quá khứ.",
      ],
    },
    {
      kind: "heading",
      text: "3. Thực thi Backtest qua CLI (vth backtest)",
    },
    {
      kind: "paragraph",
      text: "Bạn có thể chạy thử nghiệm backtest ngay lập tức từ terminal với hiệu năng cực cao từ Rust engine:",
    },
    {
      kind: "code",
      language: "bash",
      title: "Các câu lệnh chạy backtest trong thực tế",
      code: `# Chạy backtest với tên alpha đã đăng ký trong alphas/ và dataset id trong data/
vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot

# Chạy trực tiếp từ tệp Python (--source / -s) và ghi đè tham số với --param / -P
vth backtest --source alphas/sample_momentum.py \\
  --dataset sample_panel \\
  --profile binance_spot \\
  --param lookback=30 \\
  --param rsi_max=65.0 \\
  --from 2024-01-01 \\
  --to 2024-12-31

# Xuất báo cáo dưới dạng JSON chuẩn để tích hợp vào pipeline CI/CD
vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot --json`,
    },
    {
      kind: "heading",
      text: "4. Làm việc trên trang alpha & Cấu hình RiskPanel",
    },
    {
      kind: "paragraph",
      text: "Khi mở một chiến lược từ danh sách Alphas (/research/alphas) để vào trang alpha (/research/alphas/:name, ví dụ /research/alphas/sample_momentum) cùng các tab Results, Setup, Optimize và Code, bạn sẽ có một môi trường tương tác đồ họa hoàn chỉnh:",
    },
    {
      kind: "bullets",
      items: [
        "Trình soạn mã: Cho phép xem, chỉnh sửa mã nguồn Python trực tiếp, tự động gợi ý cú pháp và kiểm tra lỗi cú pháp (linting).",
        "Tự động nhận diện tham số: Giao diện tự động phân tích chữ ký hàm (type annotations) của alpha để hiển thị các ô nhập liệu số như lookback, ema_span, rsi_max.",
        "Thiết lập kiểm soát rủi ro qua RiskPanel: Cho phép cấu hình các chốt chặn bảo vệ tài khoản trước khi gửi lệnh sang engine mô phỏng.",
      ],
    },
    {
      kind: "table",
      headers: ["Trường tham số trong RiskPanel", "Giá trị khả dụng", "Mô tả cơ chế bảo vệ"],
      rows: [
        [
          "position_mode",
          "LONG_ONLY, SHORT_ONLY, LONG_SHORT, LONG_SHORT_BALANCED",
          "Quy định chiều vị thế được phép mở. Ví dụ: LONG_ONLY ngăn chặn hoàn toàn việc bán khống.",
        ],
        [
          "max_gross_leverage",
          "1.0 (không đòn bẩy), 2.0, 3.0...",
          "Giới hạn tổng đòn bẩy gộp tối đa của toàn bộ danh mục tài sản.",
        ],
        [
          "stop_loss_pct",
          "Ví dụ: 3.0%",
          "Tự động cắt lỗ nếu mức lỗ của một vị thế vượt quá tỷ lệ này so với giá vào lệnh.",
        ],
        [
          "take_profit_pct",
          "Ví dụ: 8.0%",
          "Tự động chốt lời khi vị thế đạt được mức tỷ suất sinh lời kỳ vọng.",
        ],
        [
          "trailing_stop_pct",
          "Ví dụ: 2.5%",
          "Trailing stop (dừng lỗ trượt tự động): bám sát theo mức giá tốt nhất (best price) đạt được kể từ khi mở vị thế.",
        ],
        [
          "max_portfolio_dd_pct",
          "Ví dụ: 15.0%",
          "Chốt chặn khẩn cấp: nếu drawdown của toàn bộ danh mục chạm mức này, đóng sạch vị thế và dừng chạy.",
        ],
        [
          "daily_loss_limit_pct",
          "Ví dụ: 4.0%",
          "Giới hạn mức lỗ tối đa trong một ngày giao dịch; nếu chạm ngưỡng sẽ tạm dừng đến phiên hôm sau.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "5. Phân Tích Kết Quả: Runs, Equity Curve & MetricsGrid",
    },
    {
      kind: "paragraph",
      text: "Mỗi phiên backtest hoàn thành sẽ được lưu thành một bản ghi Run trong lịch sử (trang /research/runs). Khi bấm vào chi tiết một Run (/research/runs/:id), bạn có thể phân tích sâu toàn bộ hành vi của chiến lược:",
    },
    {
      kind: "bullets",
      items: [
        "Biểu đồ Equity Curve: Thể hiện sự tăng trưởng của giá trị tài sản ròng theo thời gian, đi kèm biểu đồ diện tích thể hiện mức sụt giảm drawdown tại từng thời điểm so với đỉnh vốn cao nhất (high watermark).",
        "Bảng MetricsGrid: Tổng hợp trực quan 19 chỉ số hiệu năng bao gồm Total return, CAGR, Annual Volatility, Sharpe ratio, Sortino ratio, Max drawdown, Calmar ratio, VaR 95, Win rate (win_rate), Profit factor, Win/Loss ratio, Turnover, Gross/Net exposure và Fees paid.",
        "Lịch sử Khớp (Fills & Trades): Cho phép kiểm tra từng lượt giao dịch round-trip (mua lúc nào, bán lúc nào, khối lượng bao nhiêu, giá vào/ra, lợi nhuận PnL và phí giao dịch chi trả) mô phỏng theo order book (sổ lệnh).",
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "Quy tắc tham khảo khi đánh giá sơ bộ chiến lược",
      text: "Theo quy tắc tham khảo mang tính kinh nghiệm (heuristic rule of thumb — không phải tiêu chuẩn cứng của nền tảng), một kết quả backtest thường được xem là đáng chú ý khi Sharpe ratio > 1.5, Profit factor > 1.8, Max drawdown < 20%, và số lượng round trips đủ lớn (> 100) để có ý nghĩa thống kê.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "register_alpha",
          meaning: "Decorator trong Python API dùng để đăng ký hàm tính toán tín hiệu và siêu dữ liệu cho alpha.",
        },
        {
          term: "equity curve",
          meaning: "Đường cong biểu diễn sự biến thiên tổng tài sản ròng của tài khoản trong suốt quá trình backtest.",
        },
        {
          term: "MetricsGrid",
          meaning: "Thành phần giao diện trong Vector Trading Harness hiển thị hệ thống 19 chỉ số hiệu năng và rủi ro chuẩn.",
        },
        {
          term: "RiskPanel",
          meaning: "Bảng cấu hình các quy tắc rủi ro của tài khoản (đòn bẩy, cắt lỗ, chốt lời, trailing stop, sụt giảm tối đa).",
        },
        {
          term: "Runs",
          meaning: "Trang lưu trữ và so sánh lịch sử các lần chạy backtest, check và optimize cùng các artifact tương ứng.",
        },
      ],
    },
  ],
};
