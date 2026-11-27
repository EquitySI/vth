import type { GlossaryItem, TutorialLesson, TutorialLevel, TutorialTopic } from "./types";
import { lesson01PlatformArchitecture } from "./sections/01-platform-architecture";
import { lesson02QuantFoundations } from "./sections/02-quant-foundations";
import { lesson03FirstAlphaBacktest } from "./sections/03-first-alpha-backtest";
import { lesson04OptimizationAndValidation } from "./sections/04-optimization-and-validation";
import { lesson05PaperConnectorsExecution } from "./sections/05-paper-connectors-execution";
import { lesson06AdvancedCliBotsAutomation } from "./sections/06-advanced-cli-bots-automation";

export * from "./types";

export const TUTORIAL_LESSONS: TutorialLesson[] = [
  lesson01PlatformArchitecture,
  lesson02QuantFoundations,
  lesson03FirstAlphaBacktest,
  lesson04OptimizationAndValidation,
  lesson05PaperConnectorsExecution,
  lesson06AdvancedCliBotsAutomation,
];

export const LEVEL_LABELS: Record<TutorialLevel, { label: string; description: string }> = {
  basic: {
    label: "Cơ bản (Basic)",
    description: "Nhập môn kiến trúc Vector Trading Harness, tư duy bar-based quant và thực hiện backtest đầu tiên.",
  },
  intermediate: {
    label: "Trung cấp (Intermediate)",
    description: "Tối ưu hoá tham số, chống overfitting, thiết lập Paper Trading, Connectors và thuật toán execution.",
  },
  advanced: {
    label: "Nâng cao (Advanced)",
    description: "Tự động hoá CLI qua JSON schemas, quản trị lực lượng Bots, Schedules và mở rộng ExecutionAlgo/Venues.",
  },
};

export const TOPIC_LABELS: Record<TutorialTopic, { label: string; description: string }> = {
  platform: {
    label: "Nền tảng & Kiến trúc (Platform)",
    description: "Kiến trúc Rust core, hệ thống lưu trữ, CLI vth, JSON schemas, Bots và Venue integration.",
  },
  quant: {
    label: "Lý thuyết & Tư duy Quant (Quant)",
    description: "Bar-based modeling, causality, performance metrics, phân chia dữ liệu và kỹ thuật tối ưu hoá.",
  },
  usage: {
    label: "Thực hành & Vận hành (Usage)",
    description: "Quy trình thực chiến từ chuẩn bị dữ liệu, chạy backtest, paper trading đến gửi lệnh sàn thật.",
  },
};

export const GLOSSARY_TERMS: GlossaryItem[] = [
  {
    term: "alpha",
    topic: "quant",
    meaning: "Hàm logic hoặc mô hình định lượng dự báo lợi nhuận vượt trội và tính toán tỷ trọng phân bổ tài sản trong danh mục.",
    notes: "Được định nghĩa trong Python bằng decorator @register_alpha.",
  },
  {
    term: "backtest",
    topic: "quant",
    meaning: "Quá trình chạy giả lập một chiến lược giao dịch trên dữ liệu giá lịch sử để đánh giá hiệu suất và rủi ro trong quá khứ.",
  },
  {
    term: "OHLCV",
    topic: "quant",
    meaning: "Bộ dữ liệu thanh bar chuẩn gồm Open (mở cửa), High (cao nhất), Low (thấp nhất), Close (đóng cửa), và Volume (khối lượng).",
  },
  {
    term: "bar",
    topic: "quant",
    meaning: "Khối thời gian rời rạc tổng hợp dữ liệu giao dịch (ví dụ: thanh nến 1m, 5m, 1h, 1d). Mốc thời gian luôn là thời điểm đóng thanh bar theo chuẩn UTC.",
  },
  {
    term: "look-ahead bias",
    topic: "quant",
    meaning: "Lỗi rò rỉ dữ liệu tương lai vào thời điểm tính toán tín hiệu hiện tại, làm kết quả backtest bị sai lệch và không thể tái lập trong thực tế.",
  },
  {
    term: "causal",
    topic: "quant",
    meaning: "Tính chất nhân - quả nghiêm ngặt: các toán tử và chỉ báo chỉ được phép sử dụng dữ liệu từ quá khứ đến thời điểm hiện tại.",
  },
  {
    term: "position",
    topic: "quant",
    meaning: "Khối lượng hoặc số lượng hợp đồng/cổ phiếu của một tài sản đang được nắm giữ trong danh mục (dương là Long, âm là Short).",
  },
  {
    term: "exposure",
    topic: "quant",
    meaning: "Mức độ phơi bày rủi ro của danh mục đối với thị trường, chia thành gross exposure (tổng độ lớn tuyệt đối) và net exposure (chênh lệch Long - Short).",
  },
  {
    term: "leverage",
    topic: "quant",
    meaning: "Hệ số đòn bẩy tài chính sử dụng vốn vay để gia tăng quy mô vị thế so với vốn chủ sở hữu ban đầu.",
  },
  {
    term: "slippage",
    topic: "quant",
    meaning: "Độ trượt giá: mức chênh lệch bất lợi giữa giá kỳ vọng khi phát lệnh và mức giá khớp thực tế trên order book (sổ lệnh) của sàn.",
  },
  {
    term: "commission",
    topic: "quant",
    meaning: "Phí hoa hồng mà nhà đầu tư phải chi trả cho sàn giao dịch hoặc công ty môi giới trên mỗi lượt giao dịch thành công.",
  },
  {
    term: "order",
    topic: "usage",
    meaning: "Yêu cầu giao dịch mua hoặc bán một lượng tài sản xác định được gửi tới sàn hoặc engine mô phỏng.",
  },
  {
    term: "fill",
    topic: "usage",
    meaning: "Sự kiện lệnh được khớp thành công một phần hoặc toàn bộ trên thị trường tại một mức giá và khối lượng cụ thể.",
  },
  {
    term: "market order",
    topic: "usage",
    meaning: "Lệnh thị trường: ưu tiên khớp ngay lập tức tại mức giá đối ứng tốt nhất hiện có trên order book (sổ lệnh).",
  },
  {
    term: "limit order",
    topic: "usage",
    meaning: "Lệnh giới hạn: chỉ cho phép khớp tại mức giá được chỉ định hoặc mức giá tốt hơn.",
  },
  {
    term: "stop-loss",
    topic: "usage",
    meaning: "Lệnh dừng lỗ tự động: đóng vị thế khi mức giá chạm ngưỡng thua lỗ định trước để bảo vệ nguồn vốn.",
  },
  {
    term: "take-profit",
    topic: "usage",
    meaning: "Lệnh chốt lời tự động: đóng vị thế khi tài sản đạt mức lợi nhuận mục tiêu mong muốn.",
  },
  {
    term: "turnover",
    topic: "quant",
    meaning: "Tốc độ quay vòng vốn của danh mục: tổng giá trị giao dịch phát sinh chia cho quy mô tài sản trung bình.",
  },
  {
    term: "equity curve",
    topic: "quant",
    meaning: "Đường cong biểu diễn sự biến động tổng tài sản ròng (Net Asset Value - NAV) theo chuỗi thời gian.",
  },
  {
    term: "benchmark",
    topic: "quant",
    meaning: "Chỉ số hoặc danh mục tham chiếu tiêu chuẩn (như BTC, VN-Index, S&P 500) dùng để so sánh hiệu quả tương đối của chiến lược.",
  },
  {
    term: "Sharpe ratio",
    topic: "quant",
    meaning: "Tỷ số lợi nhuận vượt trội trên mỗi đơn vị tổng rủi ro biến động thường niên hoá.",
  },
  {
    term: "Sortino ratio",
    topic: "quant",
    meaning: "Biến thể của Sharpe ratio nhưng chỉ đo lường và phạt các biến động tiêu cực gây giảm giá (downside deviation).",
  },
  {
    term: "Calmar ratio",
    topic: "quant",
    meaning: "Tỷ số giữa tốc độ tăng trưởng kép hàng năm (CAGR) và độ sụt giảm tối đa (max drawdown).",
  },
  {
    term: "win_rate",
    topic: "quant",
    meaning: "Win rate: Tỷ lệ phần trăm số giao dịch sinh lãi trên tổng số giao dịch đã thực hiện trong kỳ.",
  },
  {
    term: "profit factor",
    topic: "quant",
    meaning: "Hệ số tỷ lệ giữa tổng số tiền lãi kiếm được và tổng số tiền lỗ phải gánh chịu từ các giao dịch.",
  },
  {
    term: "max drawdown",
    topic: "quant",
    meaning: "Tỷ lệ sụt giảm phần trăm lớn nhất từ đỉnh tài sản cao nhất tới đáy sâu nhất trong lịch sử backtest.",
  },
  {
    term: "CAGR",
    topic: "quant",
    meaning: "Compound Annual Growth Rate: Tốc độ tăng trưởng lợi nhuận kép bình quân mỗi năm.",
  },
  {
    term: "volatility",
    topic: "quant",
    meaning: "Độ lệch chuẩn thường niên hoá của chuỗi lợi nhuận, biểu thị mức độ biến động thất thường của chiến lược.",
  },
  {
    term: "in-sample",
    topic: "quant",
    meaning: "Tập dữ liệu lịch sử dùng để nghiên cứu, huấn luyện mô hình và tìm kiếm tham số tối ưu.",
  },
  {
    term: "out-of-sample",
    topic: "quant",
    meaning: "Tập dữ liệu tách biệt hoàn toàn dùng để kiểm định mù chất lượng chiến lược nhằm phát hiện overfitting.",
  },
  {
    term: "walk-forward",
    topic: "quant",
    meaning: "Kỹ thuật kiểm định trượt liên tục các cửa sổ in-sample và out-of-sample nối tiếp nhau dọc theo trục thời gian.",
  },
  {
    term: "grid search",
    topic: "quant",
    meaning: "Thuật toán quét lưới toàn bộ các tổ hợp giá trị tham số rời rạc để tìm ra điểm tối ưu hoá hàm mục tiêu.",
  },
  {
    term: "overfitting",
    topic: "quant",
    meaning: "Hiện tượng mô hình học thuộc lòng các biến động ngẫu nhiên trong quá khứ dẫn đến thất bại khi giao dịch thực tế.",
  },
  {
    term: "survivorship bias",
    topic: "quant",
    meaning: "Sai lệch sống sót: lỗi nghiên cứu chỉ chọn các tài sản còn tồn tại tới hiện tại mà bỏ quên các tài sản đã phá sản.",
  },
  {
    term: "paper trading",
    topic: "usage",
    meaning: "Chế độ giao dịch thử nghiệm theo dữ liệu thời gian thực nhưng khớp lệnh mô phỏng ảo, không rủi ro vốn.",
  },
  {
    term: "sandbox",
    topic: "usage",
    meaning: "Môi trường mạng thử nghiệm (testnet) do các sàn cung cấp để kiểm tra tích hợp API.",
  },
  {
    term: "live",
    topic: "usage",
    meaning: "Môi trường giao dịch thật trên sàn giao dịch với tiền mặt và tài sản tài chính thực tế.",
  },
  {
    term: "tick size",
    topic: "usage",
    meaning: "Bước nhảy giá tối thiểu được sàn giao dịch cho phép khi đặt lệnh.",
  },
  {
    term: "lot size",
    topic: "usage",
    meaning: "Bước nhảy khối lượng tối thiểu (step_size) của một hợp đồng hoặc cổ phiếu được phép giao dịch.",
  },
  {
    term: "min notional",
    topic: "usage",
    meaning: "Giá trị danh nghĩa tối thiểu (Price x Quantity) bắt buộc để một lệnh được sàn chấp nhận xử lý.",
  },
  {
    term: "spread",
    topic: "usage",
    meaning: "Khoảng cách chênh lệch giữa mức giá chào bán thấp nhất (best ask) và chào mua cao nhất (best bid).",
  },
  {
    term: "best-bid-ask",
    topic: "usage",
    meaning: "Chiến lược thực thi lệnh bám sát mức giá chào mua cao nhất hoặc chào bán thấp nhất của order book (sổ lệnh).",
  },
  {
    term: "touch",
    topic: "usage",
    meaning: "Cơ chế tương tác với hàng đợi giá của order book (sổ lệnh): touch join (đặt lệnh cùng hàng đợi) hoặc touch take (ăn qua spread).",
  },
  {
    term: "join",
    topic: "usage",
    meaning: "Đặt lệnh thụ động xếp hàng cùng mức giá chào tốt nhất hiện tại (Maker), giảm phí giao dịch.",
  },
  {
    term: "take",
    topic: "usage",
    meaning: "Chủ động khớp ngay lập tức vào lệnh đối ứng của order book (sổ lệnh) (Taker), chấp nhận trả phí cao hơn để khớp nhanh.",
  },
  {
    term: "TWAP",
    topic: "usage",
    meaning: "Time-Weighted Average Price: Thuật toán thực thi chia đều khối lượng lệnh mẹ theo các lát cắt thời gian bằng nhau.",
  },
  {
    term: "VWAP",
    topic: "usage",
    meaning: "Volume-Weighted Average Price: Thuật toán thực thi chia khối lượng tỷ lệ thuận theo đường cong phân bố khối lượng lịch sử.",
  },
  {
    term: "GTC",
    topic: "usage",
    meaning: "Good 'Til Cancelled: Lệnh giữ nguyên trạng thái chờ khớp cho tới khi khớp hết hoặc người dùng huỷ bỏ.",
  },
  {
    term: "IOC",
    topic: "usage",
    meaning: "Immediate Or Cancel: Lệnh khớp ngay phần khối lượng có thể, phần dư lập tức bị huỷ bỏ.",
  },
  {
    term: "FOK",
    topic: "usage",
    meaning: "Fill Or Kill: Yêu cầu khớp toàn bộ khối lượng ngay tức khắc, nếu không thể thì huỷ bỏ toàn bộ lệnh.",
  },
  {
    term: "kill switch",
    topic: "usage",
    meaning: "Cơ chế chốt chặn khẩn cấp (kill switch / halt): phong tỏa toàn bộ quyền đặt lệnh mới khi phát hiện sự cố hệ thống hoặc thị trường bất thường.",
  },
  {
    term: "halt",
    topic: "usage",
    meaning: "Trạng thái đình chỉ giao dịch đối với một tài khoản hoặc toàn hệ thống nhằm ngăn chặn tổn thất tài chính.",
  },
  {
    term: "circuit breaker",
    topic: "usage",
    meaning: "Cơ chế tự động tạm dừng giao dịch khi thị trường sụt giảm quá một ngưỡng biên độ phần trăm quy định.",
  },
  {
    term: "rebalance",
    topic: "usage",
    meaning: "Hoạt động tái cân bằng danh mục: điều chỉnh số lượng nắm giữ của các tài sản về đúng tỷ trọng mục tiêu do alpha sinh ra.",
  },
  {
    term: "VT_HOME",
    topic: "platform",
    meaning: "Biến môi trường định vị thư mục gốc lưu trữ toàn bộ dữ liệu, cấu hình, profiles, runs và khóa bí mật.",
  },
  {
    term: "OHLCV store",
    topic: "platform",
    meaning: "Kho lưu trữ tập trung dữ liệu thanh bar của Vector Trading Harness dựa trên Parquet và chỉ mục SQLite.",
  },
  {
    term: "Datasets",
    topic: "platform",
    meaning: "Các tập dữ liệu chuỗi thời gian dạng tệp Parquet/CSV tải về từ các nguồn dữ liệu cụ thể kèm sidecar metadata.",
  },
  {
    term: "Profiles",
    topic: "platform",
    meaning: "Tệp cấu hình quy định các đặc tính vi mô của sàn giao dịch (phí maker/taker, trượt giá, đòn bẩy, lịch làm việc).",
  },
  {
    term: "MetricsGrid",
    topic: "platform",
    meaning: "Thành phần giao diện Web hiển thị bảng tổng hợp 19 chỉ số hiệu năng và đo lường rủi ro của backtest.",
  },
  {
    term: "RiskPanel",
    topic: "platform",
    meaning: "Thành phần giao diện cho phép cấu hình nhanh các tham số quản trị rủi ro trước khi thực thi backtest hoặc paper.",
  },
  {
    term: "Bots",
    topic: "platform",
    meaning: "Các thực thể agent tự hành sở hữu thư mục cấu hình, kỹ năng, bộ nhớ và khả năng tương tác với mô hình AI.",
  },
  {
    term: "Schedules",
    topic: "platform",
    meaning: "Hệ thống lập lịch tự động dựa trên cron để kích hoạt các lượt phân tích hoặc tác vụ định kỳ của Bot.",
  },
  {
    term: "Agent Chat",
    topic: "platform",
    meaning: "Giao diện trò chuyện tương tác đa mô hình (agy, claude, codex, grok, v.v.) gắn liền với ngữ cảnh làm việc của Bot.",
  },
  {
    term: "ExecutionAlgo",
    topic: "platform",
    meaning: "Giao diện Python protocol thuần tuý định nghĩa logic lập kế hoạch và ra quyết định chia nhỏ lệnh giao dịch.",
  },
  {
    term: "client_order_id",
    topic: "platform",
    meaning: "Mã định danh duy nhất của lệnh do client sinh ra một cách tất định nhằm chống trùng lặp lệnh trên sàn.",
  },
  {
    term: "idempotency",
    topic: "platform",
    meaning: "Tính chất bất biến: việc gửi lặp lại cùng một yêu cầu lệnh nhiều lần không làm thay đổi trạng thái kết quả so với lần gửi đầu.",
  },
];
