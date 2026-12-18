import type { TutorialCourse } from "../types";

export const levelsVi: TutorialCourse["levels"] = {
  basic: {
    label: "Cơ bản",
    description: "Nhập môn kiến trúc Vector Trading Harness, tư duy bar-based quant và thực hiện backtest đầu tiên.",
  },
  intermediate: {
    label: "Trung cấp",
    description: "Tối ưu hoá tham số, chống overfitting, thiết lập Paper Trading, Connectors và thuật toán execution.",
  },
  advanced: {
    label: "Nâng cao",
    description: "Tự động hoá CLI qua JSON schemas, quản trị lực lượng Bots, Schedules và mở rộng ExecutionAlgo/Venues.",
  },
};

export const topicsVi: TutorialCourse["topics"] = {
  platform: {
    label: "Nền tảng & Kiến trúc",
    description: "Kiến trúc Rust core, hệ thống lưu trữ, CLI vth, JSON schemas, Bots và Venue integration.",
  },
  quant: {
    label: "Lý thuyết & Tư duy Quant",
    description: "Bar-based modeling, causality, performance metrics, phân chia dữ liệu và kỹ thuật tối ưu hoá.",
  },
  usage: {
    label: "Thực hành & Vận hành",
    description: "Quy trình thực chiến từ chuẩn bị dữ liệu, chạy backtest, paper trading đến gửi lệnh sàn thật.",
  },
};
