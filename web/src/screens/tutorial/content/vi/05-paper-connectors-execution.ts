import type { TutorialLesson } from "../types";

export const lesson05PaperConnectorsExecution: TutorialLesson = {
  id: "05-paper-connectors-execution",
  order: 5,
  title: "Từ Paper Trading đến Sàn Giao Dịch: Connectors, Risk Guard & Execution Algorithms",
  summary:
    "Chuyển dịch an toàn từ backtest sang Paper Trading và Live Trading: thiết lập Connectors (Binance, OKX, DNSE, SSI), cơ chế Sandbox vs Live halves, bảo mật thông tin xác thực, chốt chặn rủi ro (kill switch) và các thuật toán thực thi lệnh (market và limit có sẵn; TWAP, VWAP và best-bid-ask nằm trong plugin).",
  level: "intermediate",
  topic: "usage",
  readMinutes: 20,
  keyTerms: [
    "paper trading",
    "sandbox",
    "live",
    "Connectors",
    "vth paper",
    "vth connectors",
    "vth exec run",
    "tick size",
    "lot size",
    "min notional",
    "TWAP",
    "VWAP",
    "best-bid-ask",
    "spread",
    "touch",
    "join",
    "take",
    "GTC",
    "IOC",
    "FOK",
    "kill switch",
    "halt",
    "circuit breaker",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Lộ Trình Ba Bước Triển Khai Chiến Lược An Toàn",
    },
    {
      kind: "paragraph",
      text: "Trong quản trị rủi ro định lượng, việc đưa một chiến lược từ môi trường mô phỏng sang giao dịch tiền thật bắt buộc phải trải qua quy trình chuyển tiếp ba bước nghiêm ngặt:",
    },
    {
      kind: "bullets",
      items: [
        "Bước 1 - Backtest: Kiểm tra giả lập trên dữ liệu lịch sử tĩnh (đã đóng). Giúp kiểm chứng logic toán học và phân tích thống kê.",
        "Bước 2 - Paper Trading: Chạy chiến lược theo luồng dữ liệu thời gian thực (realtime feed), sinh tín hiệu và đặt lệnh ảo (mock fills) theo đúng độ trễ và order book (sổ lệnh) của sàn giao dịch mà không dùng tiền thật.",
        "Bước 3 - Live Execution: Kết nối tài khoản sàn thật thông qua Connectors có chốt chặn rủi ro (risk guards), gửi lệnh market và limit đơn giản, và dùng thuật toán chia nhỏ lệnh từ plugin (TWAP, VWAP, best-bid-ask) để tối ưu chi phí thực thi.",
      ],
    },
    {
      kind: "heading",
      text: "2. Vận Hành Paper Trading Với vth paper và trang Runs",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness tích hợp sẵn engine Paper Trading hoàn chỉnh. Khi khởi động một phiên paper trading, hệ thống sẽ kết nối với feed dữ liệu thị trường trực tiếp, định kỳ tính toán hàm alpha mỗi khi có thanh bar mới đóng và ghi lại toàn bộ quyết định giao dịch vào các bảng quan sát.",
    },
    {
      kind: "code",
      language: "bash",
      title: "Các lệnh điều khiển Paper Trading qua dòng lệnh",
      code: `# Khởi động phiên paper trading theo dataset được cập nhật bởi 'vth data live' (bắt buộc có --max-order-value)
vth paper start --alpha sample_momentum --feed dataset:crypto_1d:follow --profile binance_spot --initial-cash 10000 --max-order-value 2000

# Hoặc khởi động trực tiếp với live feed từ nguồn dữ liệu (live:SOURCE:MARKET:SYMBOLS[:INTERVAL]);
# binance nằm trong plugin equitysi/binance-market-data
vth paper start --alpha sample_momentum --feed live:binance:spot-usdt:BTCUSDT,ETHUSDT:1m --profile binance_spot --initial-cash 10000 --max-order-value 2000

# Kiểm tra trạng thái hoạt động của phiên paper trading hiện tại
vth paper status

# Truy vấn bảng lịch sử thay đổi vốn chủ sở hữu (equity)
vth paper table equity --limit 50

# Xem các lệnh đã được khớp ảo (fills)
vth paper table fills --limit 20

# Tạm dừng (pause) hoặc tiếp tục (resume) phiên giao dịch
vth paper pause
vth paper resume

# Dừng hẳn phiên giao dịch và tự động thanh lý toàn bộ vị thế đang mở (--flatten)
vth paper stop --flatten`,
    },
    {
      kind: "paragraph",
      text: "Trong danh sách Runs (/research/runs?kind=paper), một phiên paper có trang riêng, nơi bạn có thể theo dõi trực tiếp biểu đồ tài sản theo thời gian thực, bảng vị thế mở, danh sách lệnh chờ khớp và lịch sử fills kèm theo các nút điều khiển nhanh (Pause, Resume, Stop).",
    },
    {
      kind: "heading",
      text: "3. Hệ Thống Connectors: Kiến Trúc SANDBOX vs LIVE Halves",
    },
    {
      kind: "paragraph",
      text: "Connector là lớp adapter chuyển đổi giữa định dạng lệnh nội bộ của Vector Trading Harness và giao thức API của từng sàn giao dịch cụ thể (hỗ trợ các sàn tiền số như Binance, OKX cũng như các công ty chứng khoán Việt Nam như DNSE, SSI).",
    },
    {
      kind: "paragraph",
      text: "Mỗi tài khoản được định danh theo cú pháp {connector}:{account} (ví dụ: binance:main hoặc dnse:trading) và gắn với một trong hai môi trường độc lập (Halves):",
    },
    {
      kind: "table",
      headers: ["Môi trường (Half)", "Host kết nối", "Bản chất rủi ro", "Mục đích sử dụng"],
      rows: [
        [
          "SANDBOX",
          "Testnet hoặc máy chủ demo của sàn (hoặc cờ x-simulated-trading: 1)",
          "Không có rủi ro tài chính (tiền ảo)",
          "Kiểm tra tính tương thích của API, kiểm thử quy trình xác thực hai lớp (OTP) và luồng bắt lỗi mạng.",
        ],
        [
          "LIVE",
          "Máy chủ giao dịch thật của sàn (Production)",
          "Giao dịch bằng tài sản thật",
          "Chỉ được kích hoạt sau khi đã kiểm tra qua doctor và bật cờ chấp nhận rủi ro.",
        ],
      ],
    },
    {
      kind: "callout",
      tone: "info",
      title: "Cơ chế bảo mật API Credentials",
      text: "Mọi thông tin nhạy cảm (API Key, API Secret, Private Key) đều được lưu trữ mã hóa chuẩn AES-GCM tại $VT_HOME/connectors/{connector}-{account}.enc với phân quyền tệp tin 0600. Hệ thống không bao giờ ghi nhật ký (log) hoặc hiển thị lộ các khóa này ra màn hình hay qua API công khai.",
    },
    {
      kind: "heading",
      text: "4. Kiểm Định Kết Nối và Chốt Chặn Rủi Ro (Kill Switch)",
    },
    {
      kind: "paragraph",
      text: "Trước khi cho phép bất kỳ lệnh nào được gửi lên sàn thật, Vector Trading Harness áp dụng quy tắc phòng vệ nhiều lớp để bảo vệ tài khoản khỏi các lỗi thuật toán hoặc sự cố thị trường bất thường:",
    },
    {
      kind: "code",
      language: "bash",
      title: "Quy trình thiết lập và kích hoạt an toàn cho Connector",
      code: `# 1. Thêm tài khoản mới với thông tin xác thực lưu trong tệp an toàn
vth connectors add binance --account main --env live --fields-file secrets/binance_live.json

# 2. Chạy chẩn đoán toàn diện: kiểm tra kết nối mạng, số dư, quyền hạn API và độ trễ
vth connectors doctor binance:main

# 3. Kích hoạt tài khoản với các hạn mức bảo vệ nghiêm ngặt
vth connectors enable binance:main \\
  --max-order-value 2000 \\
  --max-orders-per-day 50 \\
  --max-notional-per-day 20000 \\
  --live \\
  --i-understand-live-risk

# 4. Khi xảy ra biến cố khẩn cấp: kích hoạt kill switch (cầu dao ngắt / halt)
vth connectors halt binance:main --reason "Thị trường biến động cực đoan hoặc mất kết nối feed"

# 5. Gỡ bỏ trạng thái dừng khẩn cấp khi hệ thống an toàn trở lại
vth connectors resume binance:main`,
    },
    {
      kind: "callout",
      tone: "warning",
      title: "Cơ chế Halt: Chốt chặn ở mức phần cứng",
      text: "Khi một tài khoản ở trạng thái halt, tệp khóa ngắt sẽ được ghi xuống đĩa. Toàn bộ các yêu cầu gửi lệnh mới (submit) đều bị từ chối ngay lập tức từ tầng logic bảo vệ trước khi chạm đến mạng, trong khi các yêu cầu hủy lệnh (cancel) vẫn được phép thực thi để thoát vị thế.",
    },
    {
      kind: "heading",
      text: "5. Thuật Toán Thực Thi Lệnh Nâng Cao (vth exec run)",
    },
    {
      kind: "paragraph",
      text: "Trong giao dịch khối lượng lớn, việc gửi một lệnh mẹ (parent order) duy nhất ra thị trường sẽ làm sụp đổ order book (sổ lệnh), gây ra trượt giá slippage khổng lồ. Lệnh vth exec run nhận lệnh mẹ và một thuật toán. market và limit có sẵn và gửi một lệnh duy nhất; ba thuật toán còn lại chia lệnh mẹ thành các lát lệnh con (child slices), mỗi thuật toán nằm trong một plugin mà bạn cài một lần:",
    },
    {
      kind: "bullets",
      items: [
        "market: Khớp ngay lập tức toàn bộ khối lượng tại giá thị trường.",
        "limit: Đặt lệnh giới hạn theo mức giá quy định trên thang bước giá tick size.",
        "best-bid-ask (plugin equitysi/best-bid-ask): Đặt lệnh bám sát mức giá chào mua tốt nhất (best bid) hoặc chào bán tốt nhất (best ask). Hỗ trợ hai chế độ: touch join (đặt lệnh bị động phía sau hàng đợi với thời hạn GTC - Good 'Til Cancelled) hoặc touch take (chủ động ăn qua bước giá spread của phe đối ứng với thời hạn IOC - Immediate Or Cancel).",
        "twap (plugin equitysi/twap), Time-Weighted Average Price: Chia đều khối lượng cần mua/bán theo các lát cắt thời gian bằng nhau (ví dụ: mỗi 5 phút gửi 1 slice) để làm phẳng tác động thị trường.",
        "vwap (plugin equitysi/vwap), Volume-Weighted Average Price: Phân bổ khối lượng theo hồ sơ phân bố khối lượng giao dịch lịch sử trong ngày (historical volume profile), mua nhiều ở các khung giờ thanh khoản cao và mua ít ở các khung giờ thanh khoản cạn kiệt.",
      ],
    },
    {
      kind: "code",
      language: "bash",
      title: "Lệnh limit: thử nghiệm dry-run trước khi gửi lệnh live",
      code: `# Bước 1: Chạy mô phỏng trước (dry-run là chế độ mặc định an toàn)
# Lệnh sẽ lên kế hoạch (plan) chi tiết mà không gửi bất kỳ lệnh nào lên sàn
vth exec run --account binance:main \\
  --symbol BTCUSDT \\
  --side buy \\
  --qty 0.5 \\
  --algo limit \\
  --limit-price 90000 \\
  --window 2026-11-25T12:00:00Z/2026-11-25T14:00:00Z \\
  --dry-run

# Bước 2: Thực thi chính thức trên sàn thật với cờ --live
vth exec run --account binance:main \\
  --symbol BTCUSDT \\
  --side buy \\
  --qty 0.5 \\
  --algo limit \\
  --limit-price 90000 \\
  --window 2026-11-25T12:00:00Z/2026-11-25T14:00:00Z \\
  --live`,
    },
    {
      kind: "code",
      language: "bash",
      title: "Chạy TWAP: cài plugin trước, rồi thử nghiệm dry-run",
      code: `# twap không có sẵn: cài plugin của nó một lần
vth plugins install equitysi/twap

# Các lát cắt bằng nhau, 5 phút một lát; thêm --live khi kế hoạch đã đúng
vth exec run --account binance:main \\
  --symbol BTCUSDT \\
  --side buy \\
  --qty 0.5 \\
  --algo twap \\
  --window 2026-11-25T12:00:00Z/2026-11-25T14:00:00Z \\
  --interval 5m \\
  --dry-run`,
    },
    {
      kind: "table",
      headers: ["Ràng buộc cấu trúc vi mô", "Quy định kỹ thuật", "Cách xử lý trong Vector Trading Harness"],
      rows: [
        ["tick size", "Bước giá nhỏ nhất được phép đặt lệnh", "Mọi mức giá limit_price đều được làm tròn chính xác theo tick size; không được gửi giá lẻ."],
        ["lot size (step_size)", "Bước khối lượng nhỏ nhất được phép gửi", "Tổng khối lượng qty và từng slice phải là bội số chính xác của step_size."],
        ["min notional", "Giá trị danh nghĩa tối thiểu cho một lệnh", "Bất kỳ lát cắt lệnh con nào có giá trị (price * qty) dưới ngưỡng min notional của sàn sẽ bị từ chối."],
      ],
    },
    {
      kind: "terms",
      items: [
        {
          term: "paper trading",
          meaning: "Chế độ giao dịch mô phỏng theo dữ liệu thời gian thực nhưng không sử dụng vốn thực tế.",
        },
        {
          term: "sandbox",
          meaning: "Môi trường thử nghiệm ảo (testnet) do sàn giao dịch cung cấp để lập trình viên kiểm thử.",
        },
        {
          term: "live",
          meaning: "Môi trường giao dịch thực tế trên sàn với tiền và tài sản tài chính thật.",
        },
        {
          term: "TWAP",
          meaning: "Thuật toán thực thi trung bình hoá theo thời gian, chia đều khối lượng qua các khoảng cách đều đặn. Nằm trong plugin equitysi/twap.",
        },
        {
          term: "VWAP",
          meaning: "Thuật toán thực thi tỷ lệ thuận theo đường cong phân bố khối lượng giao dịch lịch sử của thị trường. Nằm trong plugin equitysi/vwap.",
        },
        {
          term: "best-bid-ask",
          meaning: "Chiến lược thực thi bám sát mức giá chào mua cao nhất hoặc chào bán thấp nhất của order book (sổ lệnh). Nằm trong plugin equitysi/best-bid-ask.",
        },
        {
          term: "join",
          meaning: "Đặt lệnh thụ động xếp hàng cùng mức giá chào mua/bán tốt nhất hiện tại (Maker).",
        },
        {
          term: "take",
          meaning: "Chủ động khớp lệnh ngay lập tức bằng cách ăn vào mức giá đối ứng tốt nhất (Taker).",
        },
        {
          term: "GTC",
          meaning: "Good 'Til Cancelled: Lệnh duy trì hiệu lực trên order book (sổ lệnh) cho đến khi khớp hết hoặc người dùng chủ động huỷ.",
        },
        {
          term: "IOC",
          meaning: "Immediate Or Cancel: Khớp ngay lập tức phần khối lượng có thể khớp, phần còn lại bị huỷ bỏ ngay.",
        },
        {
          term: "FOK",
          meaning: "Fill Or Kill: Yêu cầu khớp toàn bộ khối lượng ngay lập tức, nếu không thể khớp hết thì huỷ toàn bộ lệnh.",
        },
        {
          term: "kill switch",
          meaning: "Cơ chế chốt chặn khẩn cấp cấp độ hệ thống, lập tức phong toả quyền đặt lệnh mới khi có rủi ro.",
        },
      ],
    },
  ],
};
