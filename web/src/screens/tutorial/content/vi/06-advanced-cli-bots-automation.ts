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
    "vth",
    "JSON schema",
    "Bots",
    "Schedules",
    "Agent Chat",
    "Father",
    "Chief of staff",
    "ExecutionAlgo",
    "vth-exec-contrib",
    "client_order_id",
    "idempotency",
    "venue-template",
    "rebalance",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Tự Động Hoá Cấp Độ Production với vth JSON Schemas",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness được thiết kế theo nguyên lý 'The CLI is the one interface'. Mọi câu lệnh của vth đều hỗ trợ cờ --json để xuất kết quả dưới dạng cấu trúc phong bì chuẩn (envelope format) với định danh schema phiên bản hóa rõ ràng theo từng lệnh — ví dụ vt.backtest.v1, vt.optimize.v1, vt.check.v1, vt.runs.list.v1, vt.bots.schedules.add.v1, vt.exec.run.v1, và vt.error.v1 khi có lỗi. Điều này cho phép các kỹ sư DevOps và Quant dễ dàng viết kịch bản bash/Python để tích hợp vào hệ thống CI/CD tự động.",
    },
    {
      kind: "code",
      language: "json",
      title: "Cấu trúc phong bì chuẩn (Standard JSON Envelope) trả về từ vth --json",
      code: `{
  "ok": true,
  "schema": "vt.backtest.v1",
  "data": {
    "run_id": "r_8a9f1830",
    "alpha": "sample_momentum",
    "profile": "binance_spot",
    "metrics": {
      "sharpe_ratio": 1.842,
      "sortino_ratio": 2.415,
      "max_drawdown": -0.142,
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

# Chạy backtest với cờ --json ở cuối lệnh và trích xuất Sharpe ratio cùng Max Drawdown (số âm) qua jq
RESULT=$(vth backtest --alpha sample_momentum --dataset sample_panel --profile binance_spot --json)

SHARPE=$(echo "$RESULT" | jq -r '.data.metrics.sharpe_ratio')
MAX_DD=$(echo "$RESULT" | jq -r '.data.metrics.max_drawdown')

echo "Đánh giá chiến lược: Sharpe = $SHARPE, Max Drawdown = $MAX_DD"

# Ngưỡng kiểm tra chất lượng tham khảo theo kinh nghiệm (heuristic quality gate)
if (( $(echo "$SHARPE > 1.5" | bc -l) )) && (( $(echo "$MAX_DD > -0.20" | bc -l) )); then
  echo "Chiến lược đạt ngưỡng tham khảo. Đủ điều kiện chuyển sang Paper Trading!"
else
  echo "Chiến lược chưa đạt ngưỡng tham khảo!" >&2
  exit 1
fi`,
    },
    {
      kind: "heading",
      text: "2. Hệ Thống Agents, Tổ Chức Phòng Ban & Schedules",
    },
    {
      kind: "paragraph",
      text: "Để quản lý một quỹ định lượng hoặc danh mục lớn với hàng chục chiến lược hoạt động liên tục, Vector Trading Harness cung cấp mô hình tổ chức Bot Mode:",
    },
    {
      kind: "bullets",
      items: [
        "Chief of staff (Father): Bot đặc biệt có định danh cố định father, nắm quyền quản trị tối cao đối với toàn bộ hệ thống. Chief of staff có thể tạo, chỉnh sửa phòng ban, phân công nhiệm vụ và quản lý quyền của các bot cấp dưới.",
        "Departments (Phòng ban): Nhóm các bot theo phân hệ chuyên môn (ví dụ: Quant Research, Risk Management, Execution Operations). Trưởng bộ phận (Department Head) có quyền quản lý các bot trong nội bộ phòng ban của mình.",
        "Biệt lập không gian làm việc: Mỗi bot sở hữu một thư mục riêng biệt tại $VT_HOME/bots/<bot_id>/ chứa các tệp AGENT.md (hướng dẫn hành vi), bot.json, skills/ (kỹ năng công cụ), memory/ (bộ nhớ dài hạn) và files/ (tệp làm việc), còn lịch trình nằm tại $VT_HOME/bots/.schedules/ (quản lý trên Web tại /agents và /agents/:id; lịch trình của mọi agent ở /schedules và các lượt chạy ở /schedules/runs).",
        "Agent Chat đa mô hình: Tương tác trực tiếp với các mô hình ngôn ngữ lớn hàng đầu thông qua các harness chuyên biệt như agy, claude, codex, omp, opencode, grok, qwen, devin (giao diện Web tại /chat).",
        "Schedules: Cơ chế lập lịch tự động kích hoạt lượt trò chuyện hoặc thực thi tác vụ không cần người điều khiển (non-interactive chat turn) theo biểu thức cron hoặc chu kỳ định kỳ.",
      ],
    },
    {
      kind: "code",
      language: "bash",
      title: "Các câu lệnh quản lý Bots và Schedules qua CLI",
      code: `# Liệt kê danh sách các bot đang hoạt động trong hệ thống
vth bots list

# Tạo phòng ban và một bot mới (ID chỉ dùng chữ thường, số và dấu gạch ngang)
vth departments create quant-research --name "Quant Research"
vth bots create momentum-specialist --name "Momentum Specialist" --department quant-research

# Lưu prompt vào files/ của bot rồi gắn lịch tự động bằng --prompt-file (hoặc truyền '-' từ stdin)
vth bots files write momentum-specialist prompts/daily-rebalance.md - < prompt.md
vth bots schedules add momentum-specialist daily-rebalance \\
  --cron "0 8 * * 1-5" \\
  --prompt-file prompts/daily-rebalance.md

# Hoặc đọc trực tiếp prompt từ stdin qua tham số '-'
vth bots schedules add momentum-specialist daily-rebalance - \\
  --cron "0 8 * * 1-5" <<< "Kiểm tra dữ liệu mới, tính toán tỷ trọng alpha và rebalance danh mục"

# Xem lịch sử các lượt chạy theo lịch trình của bot
vth bots schedules runs momentum-specialist`,
    },
    {
      kind: "heading",
      text: "3. Mở Rộng Thuật Toán Execution Tùy Biến (ExecutionAlgo Protocol)",
    },
    {
      kind: "paragraph",
      text: "Bên cạnh hai thuật toán thực thi có sẵn (market và limit) và các plugin equitysi/twap, equitysi/vwap và equitysi/best-bid-ask, Vector Trading Harness cho phép lập trình viên tự phát triển các thuật toán chia nhỏ lệnh độc quyền (như Iceberg, Sniper, Percent-of-Volume POV) thông qua giao diện ExecutionAlgo protocol:",
    },
    {
      kind: "code",
      language: "python",
      title: "Khung mã nguồn chuẩn cho một Custom ExecutionAlgo",
      code: `from decimal import Decimal
from typing import Mapping

from vector_trading.connectors.models import Constraints, OrderType, TimeInForce
from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Child,
    Decision,
    ExecutionAlgo,
    Finish,
    HistoryPlanner,
    ParentOrder,
    ParentState,
    Send,
    Slice,
    Snapshot,
    Wait,
)


class CustomIcebergAlgo:
    """Thuật toán Iceberg tuỳ biến: chỉ hiển thị một phần nhỏ khối lượng lên order book (sổ lệnh)."""

    name: str = "custom-iceberg"
    version: str = "1.0.0"
    contract_revision: int = EXEC_CONTRACT_REVISION
    options_schema: Mapping[str, str] = {
        "display_qty": "decimal",
        "variance_pct": "decimal",
    }
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        # Kiểm tra bước giá, bước khối lượng và các ràng buộc hợp lệ
        if parent.qty <= Decimal("0"):
            raise ValueError("Khối lượng parent order phải lớn hơn 0")

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        # Lập kế hoạch chia nhỏ lệnh mẹ thành các lát cắt con thuần tuý (pure function)
        # Toàn bộ tổng khối lượng các lát cắt phải khớp chính xác với parent.qty
        slices: list[Slice] = []
        # Logic tính toán các lát cắt Slice tại đây...
        return tuple(slices)

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        # Hàm thuần khiết: dùng state.remaining_qty, state.next_index và state.children
        parent = state.parent
        if state.remaining_qty <= Decimal("0"):
            return Finish(reason="plan-complete")
        if snapshot.at >= parent.period.end:
            return Finish(reason="window-end")
        # Xây dựng Child tiếp theo dựa trên state.next_index và trả về Send(child=...)
        child = Child(
            index=state.next_index,
            qty=min(state.remaining_qty, Decimal(parent.options.get("display_qty", state.remaining_qty))),
            price=parent.limit_price,
            order_type=OrderType.LIMIT if parent.limit_price is not None else OrderType.MARKET,
            tif=TimeInForce.GTC if parent.limit_price is not None else TimeInForce.IOC,
        )
        return Send(child=child)`,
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
        ["venue.toml", "Khai báo id, name, version, description, environments, [hosts], [base_urls], [markers], [capabilities] (bao gồm supports_quote) và [wire]."],
        ["wire.py.tmpl", "Phần mapping bị niêm phong (sealed): HOSTS, MARKERS, sign, các hàm parse_*, map_status, map_error / ERROR_TABLE và fills_cursor."],
        ["base.py.tmpl", "Lớp flow dùng chung kế thừa VenueBase: hiện thực connect, close, auth, instruments, constraints, account, submit, cancel, open_orders, fills_since, doctor (dùng request_headers())."],
        ["half.py.tmpl", "Khai báo lớp half theo từng môi trường (SANDBOX hoặc LIVE): id, version, contract_revision, fields, auth_steps, capabilities (bao gồm supports_quote) và base_urls."],
        ["testing.py.tmpl", "Bộ kiểm thử hợp đồng gồm Mock (httpx.MockTransport), ContractCase(ConnectorContract) và test_registry_gate_contract_revision."],
        ["NOTES.md.tmpl", "Checklist hướng dẫn sinh ra (NOTES.md) theo từng chế độ render (sandbox, live, both) liệt kê các mục # FILL: và quy tắc không được vi phạm."],
        ["REQUIREMENTS.md", "Tài liệu đặc tả các thẻ # REQ:{name} được kiểm tra đột biến (mutation-tested) bởi tests/python/test_venue_template.py."],
      ],
    },
    {
      kind: "callout",
      tone: "tip",
      title: "Kiểm định chất lượng Connector trước khi release",
      text: "Chạy lệnh vth connectors doctor {venue}:{account} trên môi trường Sandbox để xác nhận mọi bài kiểm tra ping mạng, kiểm tra quyền API, đối soát số dư và mô phỏng gửi/hủy lệnh đều đạt kết quả xanh trước khi đưa vào vận hành.",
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
