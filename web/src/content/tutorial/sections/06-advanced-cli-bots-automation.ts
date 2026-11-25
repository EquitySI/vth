import type { TutorialLesson } from "../types";

export const lesson06AdvancedCliBotsAutomation: TutorialLesson = {
  id: "06-advanced-cli-bots-automation",
  order: 6,
  title: "Tự Động Hoá & Vận Hành Nâng Cao: CLI Scripting, Bots, Custom Execution & Venue Integration",
  summary:
    "Làm chủ hạ tầng vận hành cấp độ tổ chức: lập trình tự động hoá qua JSON schemas, quản trị lực lượng Bots và Schedules, trò chuyện đa mô hình qua Agent Chat, phát triển thuật toán ExecutionAlgo tuỳ biến và tích hợp sàn giao dịch mới qua Venue Template.",
  level: "advanced",
  topic: "platform",
  readMinutes: 22,
  keyTerms: [
    "pbt",
    "JSON schema",
    "Bots",
    "Schedules",
    "Agent Chat",
    "Father",
    "Chief of staff",
    "ExecutionAlgo",
    "exec-contrib",
    "client_order_id",
    "idempotency",
    "venue-template",
    "rebalance",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Tự Động Hoá Cấp Độ Production với pbt JSON Schemas",
    },
    {
      kind: "paragraph",
      text: "VectorTrading được thiết kế theo nguyên lý 'The CLI is the one interface' (Quyết định D-69). Mọi câu lệnh của pbt đều hỗ trợ cờ --json để xuất kết quả dưới dạng cấu trúc phong bì chuẩn (envelope format) với định danh phiên bản nghiêm ngặt: vt.<topic>.<action>.v1. Điều này cho phép các kỹ sư DevOps và Quant dễ dàng viết kịch bản bash/Python để tích hợp vào hệ thống CI/CD tự động.",
    },
    {
      kind: "code",
      language: "json",
      title: "Cấu trúc phong bì chuẩn (Standard JSON Envelope) trả về từ pbt --json",
      code: `{
  "ok": true,
  "schema": "vt.backtest.run.v1",
  "data": {
    "run_id": "run-20261125-183042-8a9f",
    "alpha": "sample_momentum",
    "metrics": {
      "sharpe_ratio": 1.842,
      "sortino_ratio": 2.415,
      "max_drawdown": 0.142,
      "cagr": 0.384,
      "win_rate": 0.542,
      "profit_factor": 1.954
    }
  }
}`,
    },
    {
      kind: "code",
      language: "bash",
      title: "Ví dụ trích xuất chỉ số tự động bằng jq trong kịch bản shell",
      code: `#!/usr/bin/env bash
set -euo pipefail

# Chạy backtest và trích xuất trực tiếp Sharpe ratio và Max Drawdown qua jq
RESULT=$(pbt --json backtest --alpha sample_momentum --data data/sample_crypto_panel.parquet --profile binance_spot)

SHARPE=$(echo "$RESULT" | jq -r '.data.metrics.sharpe_ratio')
MAX_DD=$(echo "$RESULT" | jq -r '.data.metrics.max_drawdown')

echo "Đánh giá chiến lược: Sharpe = $SHARPE, Max Drawdown = $MAX_DD"

# Kiểm tra điều kiện triển khai tự động (Quality Gate)
if (( $(echo "$SHARPE > 1.5" | bc -l) )) && (( $(echo "$MAX_DD < 0.20" | bc -l) )); then
  echo "Chiến lược đạt chuẩn chất lượng. Đủ điều kiện chuyển sang Paper Trading!"
else
  echo "Chiến lược không đạt tiêu chuẩn an toàn!" >&2
  exit 1
fi`,
    },
    {
      kind: "heading",
      text: "2. Hệ Thống Bot Mode, Tổ Chức Phòng Ban & Schedules (Spec 31 & 32)",
    },
    {
      kind: "paragraph",
      text: "Để quản lý một quỹ định lượng hoặc danh mục lớn với hàng chục chiến lược hoạt động liên tục, VectorTrading cung cấp mô hình tổ chức Bot Mode:",
    },
    {
      kind: "bullets",
      items: [
        "Chief of staff (Father): Bot đặc biệt có định danh cố định father, nắm quyền quản trị tối cao đối với toàn bộ hệ thống. Chief of staff có thể tạo, chỉnh sửa phòng ban, phân công nhiệm vụ và quản lý quyền của các bot cấp dưới.",
        "Departments (Phòng ban): Nhóm các bot theo phân hệ chuyên môn (ví dụ: Quant Research, Risk Management, Execution Operations). Trưởng bộ phận (Department Head) có quyền quản lý các bot trong nội bộ phòng ban của mình.",
        "Biệt lập không gian làm việc: Mỗi bot sở hữu một thư mục riêng biệt tại $VT_HOME/bots/<bot_id>/ chứa các tệp instructions.md (hướng dẫn hành vi), skills/ (kỹ năng công cụ), memory/ (bộ nhớ dài hạn) và lịch sử trò chuyện.",
        "Agent Chat đa mô hình (Spec 29): Tương tác trực tiếp với các mô hình ngôn ngữ lớn hàng đầu thông qua các harness chuyên biệt như agy, claude, codex, omp, opencode, grok, qwen, devin.",
        "Schedules: Cơ chế lập lịch tự động kích hoạt lượt trò chuyện hoặc thực thi tác vụ không cần người điều khiển (non-interactive chat turn) theo biểu thức cron hoặc chu kỳ định kỳ.",
      ],
    },
    {
      kind: "code",
      language: "bash",
      title: "Các câu lệnh quản lý Bots và Schedules qua CLI",
      code: `# Liệt kê danh sách các bot đang hoạt động trong hệ thống
pbt bots list

# Tạo một bot mới thuộc phòng ban nghiên cứu định lượng
pbt bots create --name momentum_specialist --department quant_research

# Thiết lập lịch tự động rebalance danh mục vào 08:00 sáng từ thứ Hai đến thứ Sáu
pbt schedules add --bot momentum_specialist \\
  --cron "0 8 * * 1-5" \\
  --prompt "Kiểm tra dữ liệu mới, tính toán tỷ trọng alpha và thực hiện rebalance danh mục"

# Xem lịch sử các lượt chạy theo lịch trình
pbt schedules runs --bot momentum_specialist`,
    },
    {
      kind: "heading",
      text: "3. Mở Rộng Thuật Toán Execution Tùy Biến (ExecutionAlgo Protocol)",
    },
    {
      kind: "paragraph",
      text: "Bên cạnh 5 thuật toán thực thi có sẵn (market, limit, best-bid-ask, twap, vwap), VectorTrading cho phép lập trình viên tự phát triển các thuật toán chia nhỏ lệnh độc quyền (như Iceberg, Sniper, Percent-of-Volume POV) thông qua giao diện ExecutionAlgo protocol (Spec 35 §4):",
    },
    {
      kind: "code",
      language: "python",
      title: "Khung mã nguồn chuẩn cho một Custom ExecutionAlgo",
      code: `from decimal import Decimal
from typing import Mapping
from vector_trading.execution.protocol import (
    Constraints,
    Decision,
    ExecutionAlgo,
    ParentOrder,
    ParentState,
    Slice,
    Snapshot,
    Send,
    Finish,
)


class CustomIcebergAlgo:
    """Thuật toán Iceberg tuỳ biến: chỉ hiển thị một phần nhỏ khối lượng lên sổ lệnh."""

    name: str = "custom-iceberg"
    version: str = "1.0.0"
    contract_revision: int = 1
    options_schema: Mapping[str, str] = {
        "display_qty": "decimal",
        "variance_pct": "decimal",
    }

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        # Kiểm tra bước giá, bước khối lượng và các ràng buộc hợp lệ
        if parent.qty <= Decimal("0"):
            raise ValueError("Khối lượng parent order phải lớn hơn 0")

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        # Lập kế hoạch chia nhỏ lệnh mẹ thành các lát cắt con thuần tuý (pure function)
        # Toàn bộ tổng khối lượng các lát cắt phải khớp chính xác với parent.qty
        slices = []
        # Logic tính toán các lát cắt slice tại đây...
        return tuple(slices)

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        # Hàm thuần khiết: nhận trạng thái hiện tại và đưa ra quyết định tiếp theo
        if state.is_complete:
            return Finish(reason="All slices executed")
        next_slice = state.next_unsent_slice()
        return Send(slice=next_slice)`,
    },
    {
      kind: "callout",
      tone: "info",
      title: "Nguyên Tắc Bất Biến (Purity) & Deterministic client_order_id",
      text: "Hàm validate, plan và decide phải là hàm thuần tuý (pure functions): không được gọi mạng, không đọc đồng hồ hệ thống (datetime.now) và không dùng số ngẫu nhiên không có hạt giống. Mã client_order_id cho từng lát cắt phải được sinh hoàn toàn tất định từ thông tin của parent order để đảm bảo tính bất biến (idempotency) — nếu đường truyền mạng bị ngắt và lệnh được gửi lại, sàn giao dịch sẽ từ chối việc nhân bản lệnh trùng lặp.",
    },
    {
      kind: "paragraph",
      text: "Để đăng ký thuật toán mới vào hệ thống, chỉ cần khai báo entry point vector_trading.execution trong pyproject.toml của gói mở rộng.",
    },
    {
      kind: "heading",
      text: "4. Tích Hợp Sàn Giao Dịch Mới Qua Venue Template",
    },
    {
      kind: "paragraph",
      text: "Khi cần kết nối với một sàn giao dịch hoặc nhà môi giới mới chưa có sẵn trong danh mục hỗ trợ, bạn có thể sử dụng bộ khung mẫu docs/venue-template/ được đóng gói sẵn:",
    },
    {
      kind: "table",
      headers: ["Tệp mẫu trong template", "Trách nhiệm và Nội dung cần hiện thực"],
      rows: [
        ["venue.toml", "Khai báo định danh sàn (venue id), tên hiển thị, các tính năng hỗ trợ và cấu hình URL của Sandbox và Live."],
        ["wire.py.tmpl", "Xử lý kết nối mạng HTTP/WebSocket cấp thấp: ký chữ ký điện tử HMAC/RSA, gửi request và chuyển đổi mã lỗi sàn."],
        ["half.py.tmpl", "Hiện thực lớp logic cho từng môi trường (SandboxHalf và LiveHalf), xử lý xác thực và quản lý phiên."],
        ["base.py.tmpl", "Lớp adapter chuẩn hóa: hiện thực các phương thức authenticate, doctor, account, instruments, submit, cancel, orders, fills, và quote (kèm cờ supports_quote)."],
        ["testing.py.tmpl", "Bộ kiểm thử tự động (TestSuite) xác minh rằng connector mới đáp ứng 100% hợp đồng kỹ thuật Spec 33."],
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "Kiểm định chất lượng Connector trước khi release",
      text: "Chạy lệnh pbt connectors doctor <venue>:<account> trên môi trường Sandbox để xác nhận mọi bài kiểm tra ping mạng, kiểm tra quyền API, đối soát số dư và mô phỏng gửi/hủy lệnh đều đạt kết quả xanh trước khi đưa vào vận hành.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "JSON schema",
          meaning: "Hợp đồng định nghĩa cấu trúc dữ liệu JSON chặt chẽ và phiên bản hóa cho các lệnh CLI.",
        },
        {
          term: "Bots",
          meaning: "Các thực thể agent có không gian làm việc, bộ nhớ, kỹ năng và ngữ cảnh hoạt động độc lập.",
        },
        {
          term: "Chief of staff",
          meaning: "Danh xưng quản trị cao nhất của bot 'father', có quyền lực kiểm soát và phân công toàn bộ hệ thống.",
        },
        {
          term: "Schedules",
          meaning: "Lịch trình tự động hoá kích hoạt các lượt hội thoại hoặc tác vụ định kỳ dựa trên cron.",
        },
        {
          term: "ExecutionAlgo",
          meaning: "Giao thức Python thuần túy định nghĩa logic chia nhỏ và điều phối lệnh mẹ thành các lệnh con.",
        },
        {
          term: "idempotency",
          meaning: "Tính chất đảm bảo rằng việc thực hiện một yêu cầu gửi lệnh nhiều lần vẫn chỉ sinh ra đúng một kết quả duy nhất trên sàn.",
        },
        {
          term: "client_order_id",
          meaning: "Mã định danh duy nhất của lệnh do client tự sinh ra, dùng để chống trùng lệnh và đối soát với sàn.",
        },
        {
          term: "venue-template",
          meaning: "Bộ khung mẫu tiêu chuẩn hóa giúp lập trình viên phát triển connector kết nối sàn giao dịch mới một cách nhanh chóng.",
        },
        {
          term: "rebalance",
          meaning: "Hoạt động tái cân bằng danh mục, điều chỉnh khối lượng nắm giữ của các tài sản về đúng tỷ trọng mục tiêu.",
        },
      ],
    },
  ],
};
