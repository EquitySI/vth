import type { TutorialLesson } from "../types";

export const lesson01PlatformArchitecture: TutorialLesson = {
  id: "01-platform-architecture",
  order: 1,
  title: "Kiến trúc nền tảng Vector Trading Harness (Rust Core, Python Alphas & Multi-Client)",
  summary:
    "Tìm hiểu toàn diện kiến trúc phân lớp của Vector Trading Harness: Rust core engine tốc độ cao, Python Alpha API tinh gọn, CLI vth thống nhất, lưu trữ OHLCV store và hệ sinh thái đa giao diện (Web, Desktop, Mobile, TUI).",
  level: "basic",
  topic: "platform",
  readMinutes: 12,
  keyTerms: [
    "VT_HOME",
    "OHLCV store",
    "Datasets",
    "Profiles",
    "Alpha",
    "vth",
    "Polars",
    "PyO3",
    "Home",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Triết lý thiết kế: 'Everything is Rust, Python is only the alpha'",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness được xây dựng dựa trên nguyên tắc kiến trúc hiệu năng cao: toàn bộ phần tính toán nặng (simulation engine, chỉ báo kỹ thuật ta, xử lý dữ liệu cột bằng Polars crate, quản lý trạng thái tài khoản, risk pipeline, sổ cái ledger, optimizer và execution engine) đều được hiện thực hoàn toàn bằng ngôn ngữ Rust thuần khiết. Python chỉ đóng vai trò là lớp khai báo alpha chiến lược (@register_alpha) và các toán tử tuỳ biến của người dùng.",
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
          "vth CLI, Web, Desktop, Mobile",
          "Rust (CLI), React/Vite, React Native",
          "Điểm chạm người dùng thống nhất: mọi hành vi đều gọi qua vth CLI hoặc JSON/REST API chuẩn hoá.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "2. Không gian làm việc và cấu trúc thư mục VT_HOME",
    },
    {
      kind: "paragraph",
      text: "Mọi trạng thái, dữ liệu, tệp cấu hình và nhật ký của Vector Trading Harness đều được lưu trữ tập trung tại thư mục được trỏ bởi biến môi trường VT_HOME (mặc định là thư mục làm việc hiện tại '.' theo load_settings() nếu chưa thiết lập; có thể ghi đè từng nhánh qua VT_DATA_DIR, VT_ALPHAS_DIR, VT_PROFILES_DIR và VT_DB_PATH). Việc phân định rõ ràng các thư mục con giúp các quy trình backtest, paper trading và bot tự động hóa hoạt động tách biệt, không gây xung đột dữ liệu.",
    },
    {
      kind: "code",
      language: "bash",
      title: "Cấu trúc thư mục chuẩn bên trong $VT_HOME",
      code: `$VT_HOME/
├── data/              # Datasets ({id}.parquet, {id}.meta.json), vt.sqlite (runs/jobs DB), paper.sqlite3 và store/ (OHLCV bar store)
├── alphas/            # Mã nguồn chiến lược alpha viết bằng Python (@register_alpha)
├── profiles/          # Cấu hình thị trường tùy biến (YAML) mở rộng hoặc ghi đè built-in profiles
├── connectors/        # Tài khoản sàn mã hoá AES-GCM ({connector}-{account}.enc), order audit & exec journals
├── bots/              # Không gian làm việc của bots (<bot_id>/AGENT.md, bot.json, skills/, memory/, files/), .schedules/ & audit.log
└── chat/              # Cấu hình harnesses (harnesses.json) và cơ sở dữ liệu hội thoại (chat.sqlite3)`,
    },
    {
      kind: "callout",
      tone: "info",
      title: "Tính biệt lập và an toàn dữ liệu",
      text: "Mỗi phiên bản Vector Trading Harness đều đọc ghi dữ liệu theo hợp đồng schema xác định. Tệp credentials của Connectors luôn được mã hoá với khóa bí mật của người dùng và thiết lập quyền truy cập tệp nghiêm ngặt (0600) nhằm ngăn chặn rò rỉ API secret.",
    },
    {
      kind: "heading",
      text: "3. Datasets và OHLCV store: Hệ thống dữ liệu hai tầng",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness phân tách rạch ròi giữa khái niệm Datasets và OHLCV store:",
    },
    {
      kind: "bullets",
      items: [
        "Datasets: Các tệp Parquet hoặc CSV lưu trong $VT_HOME/data/ được tải về từ các nguồn dữ liệu cụ thể (binance, dnse, vietnam, yahoo, synthetic) hoặc sinh ra từ mã lệnh. Mỗi dataset có mã định danh (id), schema kiểm định và sidecar metadata (.meta.json) ghi lại nguồn gốc tải về.",
        "OHLCV store: Kho dữ liệu thanh bar tập trung toàn hệ thống đặt tại $VT_HOME/data/store/. Mọi thanh bar sau khi được đồng bộ (sync) sẽ đưa vào kho phân vùng theo interval với khả năng truy vấn theo market, symbol, interval, mốc thời gian một cách cực kỳ tối ưu thông qua vth ohlcv.",
      ],
    },
    {
      kind: "code",
      language: "bash",
      title: "Các lệnh kiểm tra trạng thái dữ liệu và hệ thống qua CLI",
      code: `# Kiểm tra thông tin phiên bản engine và Python runtime
vth version

# Liệt kê các dataset hiện có trong không gian lưu trữ
vth data list

# Xem tổng quan catalog trong kho dữ liệu OHLCV store
vth ohlcv catalog

# Liệt kê danh sách market profiles có sẵn trên hệ thống
vth profiles list`,
    },
    {
      kind: "heading",
      text: "4. Cơ chế Market Profiles: Chuẩn hoá tham số sàn giao dịch",
    },
    {
      kind: "paragraph",
      text: "Mỗi thị trường có cấu trúc vi mô khác nhau: phí giao dịch (maker/taker fee bps), quy định bán khống (allow_short), đòn bẩy tối đa (max_leverage), bước giá/khối lượng (tick_size, lot_size, min_notional), và lịch giao dịch (timezone, trading_sessions, weekmask, trading_days_per_year). Thay vì mã hoá cứng vào chiến lược alpha, Vector Trading Harness đóng gói các thông số này vào các Profiles chuẩn hoá dưới dạng YAML. binance_spot có sẵn trong vth; binance_perp, vn_stock_hose, vn_stock_hnx, vn_stock_upcom và vn_futures_vn30 là plugin (còn trượt giá slippage được cấu hình riêng qua BacktestConfig).",
    },
    {
      kind: "code",
      language: "yaml",
      title: "Ví dụ cấu trúc Market Profile chuẩn (tệp YAML trong profiles/)",
      code: `market_id: binance_spot
description: Binance spot market, default fee tier, USDT quote
currency: USDT

timezone: UTC
trading_sessions: ["00:00-24:00"]
weekmask: "1111111"
trading_days_per_year: 365

allow_short: false
max_leverage: 1.0
lot_size: 0.00001
min_notional: 5.0
tick_size: 0.01

taker_fee_bps: 10.0
maker_fee_bps: 10.0`,
    },
    {
      kind: "heading",
      text: "5. Kiến trúc Multi-Client: Giao diện đồng nhất",
    },
    {
      kind: "paragraph",
      text: "Người dùng có thể tương tác với Vector Trading Harness thông qua nhiều phương thức tùy theo nhu cầu:",
    },
    {
      kind: "bullets",
      items: [
        "vth CLI: Công cụ dòng lệnh nhanh gọn dành cho quant researcher và devops, hỗ trợ xuất định dạng bảng Markdown hoặc JSON chuẩn qua cờ --json.",
        "Web UI & Desktop App: Ứng dụng hiện đại xây dựng bằng React và Vite, tích hợp trình soạn mã trong trang alpha (/research/alphas/:name), cùng các trang Home (/), Optimize (/research/optimize), Runs (/research/runs, cả các phiên paper), Accounts (/live/accounts), Connectors (/live/connectors), Datasets và kho OHLCV (/research/datasets), Profiles (/research/profiles), Schedules (/schedules, /schedules/runs), Agents (/agents) và Chat (/chat).",
        "Mobile App: Ứng dụng di động theo dõi danh mục, giám sát phiên paper trading, cảnh báo trạng thái và tương tác với Agent Chat.",
        "Terminal TUI: Giao diện trực quan trong terminal bằng Rust, phù hợp khi thao tác trên máy chủ headless.",
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "Quy tắc Một Cửa (The CLI is the one interface)",
      text: "Tất cả các hành động trên Web UI hay Desktop App thực chất đều gửi yêu cầu đến server backend để thực thi các lệnh tương đương với vth CLI. Nhờ đó, kết quả nghiên cứu trên giao diện đồ họa và môi trường tự động hóa dòng lệnh luôn nhất quán 100%.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "VT_HOME",
          meaning: "Thư mục gốc chứa toàn bộ dữ liệu, cấu hình, profiles, runs và secrets của Vector Trading Harness.",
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
          term: "vth",
          meaning: "Giao diện dòng lệnh chính (CLI binary) của Vector Trading Harness dùng để điều khiển mọi tác vụ nghiên cứu và vận hành.",
        },
      ],
    },
  ],
};
