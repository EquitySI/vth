import type { TutorialLesson } from "../types";

export const lesson02QuantFoundations: TutorialLesson = {
  id: "02-quant-foundations",
  order: 2,
  title: "Nền tảng Quant Trading: Bar-based Simulation, Causality & Performance Metrics",
  summary:
    "Khám phá tư duy quant định lượng dựa trên thanh bar, nguyên lý causality bất biến để chống look-ahead bias, cơ chế khớp lệnh và các chỉ số đánh giá hiệu quả chiến lược bắt buộc phải nắm vững.",
  level: "basic",
  topic: "quant",
  readMinutes: 15,
  keyTerms: [
    "OHLCV",
    "bar",
    "causal",
    "look-ahead bias",
    "position",
    "exposure",
    "slippage",
    "commission",
    "market order",
    "limit order",
    "Sharpe ratio",
    "Sortino ratio",
    "Calmar ratio",
    "win_rate",
    "profit factor",
    "max drawdown",
    "CAGR",
    "volatility",
    "turnover",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Bản chất của mô hình Bar-based Quant Trading",
    },
    {
      kind: "paragraph",
      text: "Trong giao dịch định lượng (quant trading), dữ liệu giá liên tục dạng tick thường được tổng hợp thành các thanh bar theo khung thời gian cố định (như 1m, 5m, 1h, 1d) dưới cấu trúc OHLCV gồm 5 trường dữ liệu cơ bản: Open (giá mở cửa), High (giá cao nhất), Low (giá thấp nhất), Close (giá đóng cửa), và Volume (khối lượng giao dịch trong thanh bar).",
    },
    {
      kind: "callout",
      tone: "example",
      title: "Quy ước thời gian trong Vector Trading Harness",
      text: "Mọi mốc thời gian datetime trong Vector Trading Harness đều là UTC và luôn đại diện cho thời điểm ĐÓNG thanh bar (bar close timestamp). Ví dụ, thanh bar 1 giờ ghi nhận mốc 10:00:00Z bao gồm toàn bộ giao dịch diễn ra từ 09:00:00.000Z đến 10:00:00.000Z.",
    },
    {
      kind: "heading",
      text: "2. Nguyên lý Nhân - Quả (Causality) và Hiểm hoạ Look-Ahead Bias",
    },
    {
      kind: "paragraph",
      text: "Một trong những sai lầm chết người và phổ biến nhất của các nhà nghiên cứu định lượng mới vào nghề là hiện tượng look-ahead bias (rò rỉ dữ liệu tương lai vào thời điểm ra quyết định hiện tại). Khi một thuật toán vô tình đọc được thông tin của tương lai, kết quả backtest sẽ có đồ thị lợi nhuận đẹp như mơ, nhưng khi chạy thực tế (live) thì tài khoản chắc chắn sẽ thua lỗ.",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness đặt ra hai quy tắc causality tối thượng được cưỡng chế trực tiếp từ tầng Rust core:",
    },
    {
      kind: "bullets",
      items: [
        "Toán tử Causal: Không bao giờ tính toán thống kê trên toàn bộ cột (whole-column statistics) như chuẩn hoá z-score toàn bộ chuỗi lịch sử hay tìm giá min/max của cả năm. Mọi chỉ báo kỹ thuật trong thư viện vector_trading.ta đều hoạt động theo dạng rolling window (cửa sổ trượt quá khứ) hoặc cross-sectional (mặt cắt ngang trên từng thanh bar độc lập).",
        "Next Bar Execution: Khi một thanh bar t đóng lại tại thời điểm T, tín hiệu alpha được tính toán dựa trên dữ liệu đến hết T. Lệnh giao dịch chỉ có thể được đưa vào thị trường và khớp tại thanh bar tiếp theo (t + 1) với mức giá mở cửa (Open) hoặc giá thực tế của thanh bar t + 1.",
      ],
    },
    {
      kind: "callout",
      tone: "warning",
      title: "Quy tắc 5 của Vector Trading Harness Review",
      text: "Tuyệt đối không sử dụng các hàm thống kê toàn cột như df['close'].mean() hay các hàm lọc hai chiều (centered moving averages, Savitzky-Golay filter). Mọi phép tính phải là quá khứ thuần tuý (backward-looking).",
    },
    {
      kind: "heading",
      text: "3. Cơ chế Khớp Lệnh, Phí Giao Dịch & Trượt Giá (Slippage)",
    },
    {
      kind: "paragraph",
      text: "Một hệ thống backtest trung thực không bao giờ giả định rằng mọi lệnh đều được khớp ngay lập tức tại mức giá đóng cửa Close mà không tốn chi phí. Trong thực tế, các yếu tố ma sát thị trường tác động rất lớn đến kết quả danh mục:",
    },
    {
      kind: "table",
      headers: ["Khái niệm", "Ý nghĩa trong Quant", "Cơ chế mô phỏng trong Vector Trading Harness"],
      rows: [
        [
          "market order",
          "Lệnh thị trường: chấp nhận khớp ngay lập tức tại giá tốt nhất hiện có của bên đối ứng.",
          "Khớp tại giá Open của bar tiếp theo, chịu toàn bộ spread và trượt giá slippage phụ thuộc khối lượng.",
        ],
        [
          "limit order",
          "Lệnh giới hạn: chỉ khớp nếu giá thị trường chạm hoặc vượt mức giá đặt trước.",
          "Chỉ kích hoạt fill khi khoảng dao động [Low, High] của bar tiếp theo bao trùm mức giá giới hạn.",
        ],
        [
          "slippage",
          "Độ trượt giá: chênh lệch giữa giá kỳ vọng khi gửi lệnh và giá khớp thực tế do độ sâu thị trường hạn chế.",
          "Mô hình hoá theo hàm tuyến tính, quadratic hoặc mô hình tác động thị trường (square-root law) dựa trên khối lượng.",
        ],
        [
          "commission",
          "Phí hoa hồng trả cho sàn giao dịch và phí môi giới trên mỗi giá trị giao dịch.",
          "Trừ trực tiếp vào số dư tiền mặt của sổ cái portfolio ledger sau mỗi lần lệnh được fill.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "4. Quản trị Vị Thế: Position, Exposure & Leverage",
    },
    {
      kind: "paragraph",
      text: "Đầu ra của hàm alpha trong Vector Trading Harness là một Series biểu thị trọng số mục tiêu (target weights) cho từng tài sản. Từ trọng số này, hệ thống sẽ tính toán số lượng hợp đồng hoặc cổ phiếu cần tái cân bằng:",
    },
    {
      kind: "bullets",
      items: [
        "Position: Khối lượng tài sản đang nắm giữ (dương là Long - mua kỳ vọng tăng, âm là Short - bán khống kỳ vọng giảm).",
        "Gross Exposure: Tổng độ lớn tuyệt đối của toàn bộ danh mục (|Long| + |Short|) chia cho vốn chủ sở hữu (Equity). Nếu tổng này lớn hơn 1.0, chiến lược đang sử dụng đòn bẩy (leverage).",
        "Net Exposure: Giá trị vị thế ròng (Long - Short) chia cho vốn chủ sở hữu. Thể hiện mức độ nhạy cảm của danh mục đối với xu hướng chung của thị trường (Beta).",
        "Turnover: Tổng giá trị giao dịch phát sinh khi tái cân bằng vị thế trong một khoảng thời gian chia cho quy mô danh mục. Turnover cao đồng nghĩa với chi phí commission và slippage lớn.",
      ],
    },
    {
      kind: "heading",
      text: "5. Các Chỉ Số Hiệu Năng và Rủi Ro Cốt Lõi (Performance & Risk Metrics)",
    },
    {
      kind: "paragraph",
      text: "Để đánh giá một chiến lược quant có khả thi để triển khai vốn thật hay không, các quỹ định lượng chuyên nghiệp không chỉ nhìn vào tổng lợi nhuận (Total Return) mà phải xem xét tương quan giữa lợi nhuận và rủi ro phải gánh chịu. Lưu ý rằng các ngưỡng giá trị nêu trong bảng dưới đây là quy tắc tham khảo mang tính kinh nghiệm (heuristic rules of thumb) phổ biến trong ngành, không phải ngưỡng cố định hay bảo chứng của nền tảng — ngưỡng thực tế luôn phụ thuộc vào thị trường, khung thời gian và khẩu vị rủi ro.",
    },
    {
      kind: "table",
      headers: ["Chỉ số (Metric)", "Công thức / Định nghĩa", "Ngưỡng tham khảo theo kinh nghiệm (Heuristic)", "Ý nghĩa tài chính"],
      rows: [
        [
          "Sharpe ratio",
          "(Lợi nhuận trung bình - Lãi suất phi rủi ro) / Annual Volatility",
          "Tham khảo: > 1.5 (Tốt), > 2.0 (Xuất sắc)",
          "Thước đo hiệu quả đầu tư trên mỗi đơn vị tổng rủi ro biến động.",
        ],
        [
          "Sortino ratio",
          "(Lợi nhuận - Lãi phi rủi ro) / Downside Volatility",
          "Tham khảo: > 2.0",
          "Chỉ phạt những phiên biến động giảm giá gây lỗ, không phạt những phiên tăng vọt tích cực.",
        ],
        [
          "Calmar ratio",
          "CAGR / Max Drawdown",
          "Tham khảo: > 1.5",
          "Tương quan giữa tốc độ tăng trưởng kép hàng năm và mức sụt giảm tài khoản lớn nhất từng gặp.",
        ],
        [
          "max drawdown (MDD)",
          "Sụt giảm % lớn nhất từ đỉnh vốn cao nhất (Peak) xuống đáy sâu nhất (Trough)",
          "Tham khảo: < 15% - 20%",
          "Mức chịu đựng tâm lý và giới hạn thanh lý rủi ro của nhà đầu tư.",
        ],
        [
          "win_rate (win rate)",
          "Số giao dịch có lãi / Tổng số giao dịch",
          "Tham khảo: > 40% (nếu Trend), > 60% (nếu Mean Reversion)",
          "Tỷ lệ số lần dự đoán đúng hướng thị trường.",
        ],
        [
          "profit factor",
          "Tổng tiền lãi từ các trade thắng / Tổng tiền lỗ từ các trade thua",
          "Tham khảo: > 1.5 (Khả thi), > 2.0 (Bền vững)",
          "Hệ số cho biết cứ mỗi 1 đồng lỗ thì chiến lược kiếm lại được bao nhiêu đồng lãi.",
        ],
        [
          "CAGR",
          "Compound Annual Growth Rate",
          "Tham khảo: > 20% - 30%",
          "Tốc độ tăng trưởng kép bình quân mỗi năm đã tính đến hiệu ứng lãi kép.",
        ],
        [
          "volatility",
          "Độ lệch chuẩn thường niên hoá của chuỗi lợi nhuận",
          "Phụ thuộc hồ sơ rủi ro",
          "Biên độ dao động và độ bấp bênh của đường cong tài sản equity curve.",
        ],
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "Nghịch lý win_rate và Profit Factor",
      text: "Một chiến lược theo sau xu hướng (Trend Following) có thể có win_rate chỉ 35%, nhưng nhờ quy tắc cắt lỗ sớm và gồng lãi dài (theo kinh nghiệm, tỷ lệ Win/Loss > 3.0), profit factor vẫn có thể vượt 2.0 và Sharpe ratio rất cao. Ngược lại, chiến lược có win_rate 90% nhưng lỗ một lần quét sạch tài khoản (như bán quyền chọn khống không phòng hộ) là cực kỳ nguy hiểm.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "OHLCV",
          meaning: "Bộ dữ liệu thanh bar gồm Open, High, Low, Close, Volume trong một khoảng thời gian chuẩn.",
        },
        {
          term: "look-ahead bias",
          meaning: "Lỗi rò rỉ dữ liệu tương lai vào các tính toán tín hiệu tại thời điểm hiện tại.",
        },
        {
          term: "Sharpe ratio",
          meaning: "Tỷ số đo lường lợi nhuận vượt trội so với độ biến động rủi ro thường niên hoá.",
        },
        {
          term: "Sortino ratio",
          meaning: "Tỷ số hiệu quả chỉ phạt độ lệch chuẩn của các khoản lợi nhuận âm (downside deviation).",
        },
        {
          term: "Calmar ratio",
          meaning: "Tỷ số giữa tốc độ tăng trưởng kép hàng năm (CAGR) và độ sụt giảm tối đa (max drawdown).",
        },
        {
          term: "max drawdown",
          meaning: "Mức sụt giảm phần trăm lớn nhất từ đỉnh vốn cao nhất tới đáy sâu nhất trong chu kỳ backtest.",
        },
        {
          term: "profit factor",
          meaning: "Tỷ lệ giữa tổng số tiền lãi kiếm được và tổng số tiền lỗ phải chịu qua toàn bộ các giao dịch.",
        },
        {
          term: "turnover",
          meaning: "Tỷ lệ luân chuyển tài sản, đo lường tổng khối lượng giao dịch phát sinh chia cho quy mô vốn.",
        },
      ],
    },
  ],
};
