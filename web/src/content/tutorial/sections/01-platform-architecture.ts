import type { TutorialLesson } from "../types";

export const lesson01PlatformArchitecture: TutorialLesson = {
  id: "01-platform-architecture",
  order: 1,
  title: "Kiến trúc nền tảng VectorTrading (Rust Core, Python Alphas & Multi-Client)",
  summary:
    "Tìm hiểu toàn diện kiến trúc phân lớp của VectorTrading: Rust core engine tốc độ cao, Python Alpha API tinh gọn, CLI pbt thống nhất, lưu trữ OHLCV store và hệ sinh thái đa giao diện (Web, Desktop, Mobile, TUI).",
  level: "basic",
  topic: "platform",
  readMinutes: 12,
  keyTerms: [
    "VT_HOME",
    "OHLCV store",
    "Datasets",
    "Profiles",
    "Alpha",
    "pbt",
    "Polars",
    "PyO3",
    "Overview",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Triết lý thiết kế: 'Everything is Rust, Python is only the alpha'",
    },
    {
      kind: "paragraph",
      text: "VectorTrading được xây dựng dựa trên nguyên tắc kiến trúc hiệu năng cao: toàn bộ phần tính toán nặng (simulation engine, chỉ báo kỹ thuật ta, xử lý dữ liệu cột bằng Polars crate, quản lý trạng thái tài khoản, risk pipeline, sổ cái ledger, optimizer và execution engine) đều được hiện thực hoàn toàn bằng ngôn ngữ Rust thuần khiết. Python chỉ đóng vai trò là lớp khai báo alpha chiến lược (@register_alpha) và các toán tử tuỳ biến của người dùng.",
    },
    {
      kind: "paragraph",
      text: "Nhờ cầu nối PyO3 không chi phí phụ (zero-cost abstraction) và định dạng bộ nhớ Apache Arrow của Polars, hệ thống hoàn toàn loại bỏ overhead của Python GIL khi thực thi mô phỏng hàng triệu thanh bar. Trong toàn bộ mã nguồn hệ thống, pandas và NumPy bị cấm tuyệt đối nhằm đảm bảo tính bất biến (immutability), an toàn luồng và tốc độ xử lý vượt trội.",
    },
    {
      kind: "table",
      headers: ["Phân tầng (Layer)", "Crate / Module", "Công nghệ", "Vai trò và Trách nhiệm chính"],
      rows: [
        [
          "Computation Core",
          "vt-core",
          "Rust",
          "Pure engine: Bar-based backtest engine, portfolio ledger, risk pipeline, metrics calculator, pure math.",
        ],
        [
          "Dataframe Engine",
          "vt-frame",
          "Rust (Polars)",
          "Xử lý Series, DataFrame, causal technical analysis operators (ta), tính toán cột ma trận tốc độ cao.",
        ],
        [
          "I/O & Persistence",
          "vt-io",
          "Rust, SQLite",
          "Lưu trữ Parquet datasets, catalog bar store SQLite, connector credential storage (AES-GCM).",
        ],
        [
          "Python Bindings",
          "vt-py",
          "Rust (PyO3)",
          "Export extension module _core sang Python runtime; cung cấp lớp AlphaProvider seam cho user alphas.",
        ],
        [
          "CLI & Clients",
          "pbt CLI, Web, Desktop, Mobile",
          "Rust (CLI), React/Vite, React Native",
          "Điểm chạm người dùng thống nhất: mọi hành vi đều gọi qua pbt CLI hoặc JSON/REST API chuẩn hoá.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "2. Không gian làm việc và cấu trúc thư mục VT_HOME",
    },
    {
      kind: "paragraph",
      text: "Mọi trạng thái, dữ liệu, tệp cấu hình và nhật ký của VectorTrading đều được lưu trữ tập trung tại thư mục được trỏ bởi biến môi trường VT_HOME (mặc định là ~/.vector-trading nếu chưa thiết lập). Việc phân định rõ ràng các thư mục con giúp các quy trình backtest, paper trading và bot tự động hóa hoạt động tách biệt, không gây xung đột dữ liệu.",
    },
    {
      kind: "code",
      language: "bash",
      title: "Cấu trúc thư mục chuẩn bên trong $VT_HOME",
      code: `$VT_HOME/
├── data/              # Các tệp Parquet dataset tải về từ nguồn bên ngoài (Binance, DNSE, SSI, ...)
├── ohlcv/             # OHLCV store: catalog SQLite và phân vùng Parquet tổng hợp
├── runs/              # Lưu trữ kết quả artifact của các phiên backtest, check, optimize
├── connectors/        # Tệp cấu hình tài khoản sàn mã hoá AES-GCM (<venue>-<account>.enc)
├── profiles/          # Cấu hình thị trường tùy biến (YAML) ghi đè lên các built-in profiles
└── bots/              # Định danh agent, bộ nhớ (memory), kỹ năng (skills) và prompt lịch trình`,
    },
    {
      kind: "callout",
      tone: "info",
      title: "Tính biệt lập và an toàn dữ liệu",
      text: "Mỗi phiên bản VectorTrading đều đọc ghi dữ liệu theo hợp đồng schema xác định. Tệp credentials của Connectors luôn được mã hoá với khóa bí mật của người dùng và thiết lập quyền truy cập tệp nghiêm ngặt (0600) nhằm ngăn chặn rò rỉ API secret.",
    },
    {
      kind: "heading",
      text: "3. Datasets và OHLCV store: Hệ thống dữ liệu hai tầng",
    },
    {
      kind: "paragraph",
      text: "VectorTrading phân tách rạch ròi giữa khái niệm Datasets và OHLCV store:",
    },
    {
      kind: "bullets",
      items: [
        "Datasets: Các tệp Parquet hoặc CSV được tải về từ các nguồn dữ liệu cụ thể (như Binance Spot, Binance Futures, DNSE, SSI) hoặc sinh ra từ mã lệnh. Mỗi dataset có mã định danh (id), schema kiểm định và sidecar metadata ghi lại nguồn gốc tải về.",
        "OHLCV store: Kho dữ liệu thanh bar tập trung toàn hệ thống. Mọi thanh bar sau khi được đồng bộ (sync) sẽ đưa vào một bảng duy nhất có khả năng truy vấn theo market, symbol, interval, mốc thời gian một cách cực kỳ tối ưu thông qua pbt ohlcv.",
      ],
    },
    {
      kind: "code",
      language: "bash",
      title: "Các lệnh kiểm tra trạng thái dữ liệu và hệ thống qua CLI",
      code: `# Kiểm tra thông tin phiên bản engine và Python runtime
pbt version

# Liệt kê các dataset hiện có trong không gian lưu trữ
pbt data list

# Xem tổng quan catalog trong kho dữ liệu OHLCV store
pbt ohlcv catalog

# Liệt kê danh sách market profiles có sẵn trên hệ thống
pbt profiles list`,
    },
    {
      kind: "heading",
      text: "4. Cơ chế Market Profiles: Chuẩn hoá tham số sàn giao dịch",
    },
    {
      kind: "paragraph",
      text: "Mỗi thị trường có cấu trúc vi mô khác nhau: phí giao dịch (commission), trượt giá (slippage), quy định ký quỹ (margin), lãi suất vay qua đêm (funding rate), và lịch làm việc của sở giao dịch (trading calendar). Thay vì mã hoá cứng vào chiến lược alpha, VectorTrading đóng gói các thông số này vào các Profiles chuẩn hoá như binance_spot, binance_futures, vn_stock_hose, vn_derivatives.",
    },
    {
      kind: "code",
      language: "toml",
      title: "Ví dụ cấu trúc Market Profile mẫu (trích lược profile YAML/TOML)",
      code: `id = "binance_spot"
name = "Binance Spot Market"
currency = "USDT"
exchange = "BINANCE"

[fees]
maker = 0.00075
taker = 0.00100

[slippage]
model = "linear"
factor = 0.0001

[settlement]
mode = "t_plus_0"
fractional_shares = true`,
    },
    {
      kind: "heading",
      text: "5. Kiến trúc Multi-Client: Giao diện đồng nhất",
    },
    {
      kind: "paragraph",
      text: "Người dùng có thể tương tác với VectorTrading thông qua nhiều phương thức tùy theo nhu cầu:",
    },
    {
      kind: "bullets",
      items: [
        "pbt CLI: Công cụ dòng lệnh nhanh gọn dành cho quant researcher và devops, hỗ trợ xuất định dạng bảng Markdown hoặc JSON chuẩn qua cờ --json.",
        "Web UI & Desktop App: Ứng dụng hiện đại xây dựng bằng React và Vite, tích hợp Monaco Editor trong Studio, bảng trực quan hoá Overview, Runs, Optimize, Paper, Connectors, Bots.",
        "Mobile App: Ứng dụng di động theo dõi danh mục, giám sát phiên paper trading, cảnh báo trạng thái và tương tác với Agent Chat.",
        "Terminal TUI: Giao diện trực quan trong terminal bằng Rust, phù hợp khi thao tác trên máy chủ headless.",
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "Quy tắc Một Cửa (The CLI is the one interface)",
      text: "Tất cả các hành động trên Web UI hay Desktop App thực chất đều gửi yêu cầu đến server backend để thực thi các lệnh tương đương với pbt CLI. Nhờ đó, kết quả nghiên cứu trên giao diện đồ họa và môi trường tự động hóa dòng lệnh luôn nhất quán 100%.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "VT_HOME",
          meaning: "Thư mục gốc chứa toàn bộ dữ liệu, cấu hình, profiles, runs và secrets của VectorTrading.",
        },
        {
          term: "OHLCV store",
          meaning: "Kho lưu trữ dữ liệu thanh bar tập trung dưới dạng Parquet/SQLite có đánh chỉ mục thời gian và mã tài sản.",
        },
        {
          term: "Datasets",
          meaning: "Các tập dữ liệu chuỗi thời gian thô hoặc đã chuẩn hoá được nhập từ sàn giao dịch hoặc tệp bên ngoài.",
        },
        {
          term: "Profiles",
          meaning: "Tệp cấu hình quy định cấu trúc vi mô của sàn giao dịch (phí, đòn bẩy, mô hình trượt giá, lịch giao dịch).",
        },
        {
          term: "Alpha",
          meaning: "Hàm logic định lượng tính toán tín hiệu giao dịch hoặc phân bổ tỷ trọng danh mục từ dữ liệu thị trường.",
        },
        {
          term: "pbt",
          meaning: "Giao diện dòng lệnh chính (CLI binary) của VectorTrading dùng để điều khiển mọi tác vụ nghiên cứu và vận hành.",
        },
      ],
    },
  ],
};
