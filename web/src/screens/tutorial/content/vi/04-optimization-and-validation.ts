import type { TutorialLesson } from "../types";

export const lesson04OptimizationAndValidation: TutorialLesson = {
  id: "04-optimization-and-validation",
  order: 4,
  title: "Tối ưu hoá & Đánh giá Chiến lược: Grid Search, Walk-Forward và Tránh Overfitting",
  summary:
    "Làm chủ quy trình tối ưu hoá tham số alpha khoa học: phân chia in-sample và out-of-sample, cơ chế walk-forward validation, nhận diện hiện tượng overfitting, survivorship bias và trực quan hoá độ nhạy qua Heatmap.",
  level: "intermediate",
  topic: "quant",
  readMinutes: 18,
  keyTerms: [
    "grid search",
    "in-sample",
    "out-of-sample",
    "walk-forward",
    "overfitting",
    "survivorship bias",
    "Optimize",
    "vth optimize",
    "Heatmap",
    "objective",
    "constraint",
  ],
  blocks: [
    {
      kind: "heading",
      text: "1. Hiểm Họa Của Tối Ưu Hóa: Cạm Bẫy Overfitting Trong Quant",
    },
    {
      kind: "paragraph",
      text: "Trong khoa học dữ liệu và tài chính định lượng, hiện tượng overfitting (khớp quá mức hay curve-fitting) là nguyên nhân hàng đầu khiến các chiến lược backtest có lợi nhuận phi thường nhưng sụp đổ ngay khi bước vào giao dịch thực tế. Khi người nghiên cứu thử nghiệm hàng trăm tổ hợp tham số trên cùng một tập dữ liệu, thuật toán sẽ vô tình 'học thuộc lòng' cả những tín hiệu nhiễu ngẫu nhiên của quá khứ thay vì tìm ra quy luật kinh tế học thực sự.",
    },
    {
      kind: "table",
      headers: ["Hiện tượng sai lệch (Bias)", "Cơ chế phát sinh lỗi", "Hậu quả thực tế", "Giải pháp phòng ngừa trong Vector Trading Harness"],
      rows: [
        [
          "overfitting (Curve Fitting)",
          "Thử quá nhiều tham số trên cùng một tập dữ liệu đóng, chọn bộ tham số có điểm số cao nhất một cách mù quáng.",
          "Chiến lược hoạt động cực kém trên dữ liệu mới (out-of-sample decay).",
          "Bắt buộc tách tập kiểm định out-of-sample, áp dụng walk-forward và kiểm tra độ phẳng của bề mặt tham số qua Heatmap.",
        ],
        [
          "survivorship bias",
          "Chỉ lựa chọn các mã cổ phiếu hoặc token tiền số hiện đang còn giao dịch ở thời điểm hiện tại để backtest cho 5 năm trước.",
          "Loại bỏ toàn bộ các công ty phá sản hoặc token sập giá, làm phóng đại lợi nhuận backtest lên gấp nhiều lần.",
          "Sử dụng bảng universe lịch sử có tính toán thời điểm huỷ niêm yết (delisted assets) và point-in-time constituent lists.",
        ],
        [
          "look-ahead bias",
          "Sử dụng thông tin chưa xảy ra tại thời điểm t để ra quyết định mua/bán tại t.",
          "Lợi nhuận ảo phi thực tế; không thể khớp lệnh ngoài đời thực.",
          "Cưỡng chế toán tử causal và nguyên lý Next Bar Execution trong vt-core.",
        ],
      ],
    },
    {
      kind: "heading",
      text: "2. Kỹ Thuật Phân Chia Dữ Liệu: In-Sample vs Out-Of-Sample",
    },
    {
      kind: "paragraph",
      text: "Để kiểm định tính bền vững của chiến lược, dữ liệu lịch sử phải được chia thành hai giai đoạn độc lập:",
    },
    {
      kind: "bullets",
      items: [
        "In-Sample (Train Set): Khoảng thời gian dùng để tìm kiếm và tinh chỉnh tham số tối ưu (ví dụ: 70% dữ liệu đầu tiên).",
        "Out-Of-Sample (Test Set): Khoảng thời gian hoàn toàn 'mù' đối với thuật toán tối ưu (30% dữ liệu cuối cùng). Bộ tham số được chọn từ in-sample sẽ được chạy kiểm định trên out-of-sample mà không được phép thay đổi bất kỳ giá trị nào.",
      ],
    },
    {
      kind: "paragraph",
      text: "Theo quy tắc tham khảo mang tính kinh nghiệm (heuristic rule of thumb), nếu hiệu năng trên out-of-sample (như Sharpe ratio hay CAGR) giữ ổn định hoặc giảm không quá 20-30% so với in-sample, chiến lược thường có độ tin cậy tốt hơn. Ngược lại, nếu Sharpe ratio trên in-sample đạt 3.0 nhưng out-of-sample âm hoặc về 0, rất có thể chiến lược đã bị overfitting.",
    },
    {
      kind: "heading",
      text: "3. Phương Pháp Kiểm Định Walk-Forward Validation",
    },
    {
      kind: "paragraph",
      text: "Thị trường tài chính luôn biến động với các chế độ (regimes) khác nhau: thị trường có xu hướng mạnh (trending), đi ngang (ranging), hay biến động hỗn loạn (high volatility). Phương pháp walk-forward mô phỏng chính xác cách một nhà quản lý quỹ vận hành trong thế giới thực: trượt cửa sổ thời gian liên tục về phía trước.",
    },
    {
      kind: "bullets",
      items: [
        "Giai đoạn 1: Tối ưu hoá trên Năm 1 (In-Sample) -> Áp dụng giao dịch trên Quý 1 Năm 2 (Out-Of-Sample).",
        "Giai đoạn 2: Tối ưu hoá trên khoảng thời gian từ Năm 1 đến hết Quý 1 Năm 2 -> Áp dụng cho Quý 2 Năm 2.",
        "Nối chuỗi kết quả out-of-sample của tất cả các lát cắt lại để tạo thành một đường cong lợi nhuận walk-forward chân thực duy nhất.",
      ],
    },
    {
      kind: "heading",
      text: "4. Thực Thi Grid Search Với vth optimize",
    },
    {
      kind: "paragraph",
      text: "Vector Trading Harness cung cấp công cụ tối ưu hóa không gian tham số tốc độ cao qua lệnh vth optimize. Bạn khai báo lưới quét cho từng tham số bằng các cờ --grid (-g) lặp lại theo cú pháp name=8..16:2 hoặc name=[1,2,3], lựa chọn hàm mục tiêu (--objective) và áp đặt ràng buộc giữa các tham số (--constraint, chỉ được tham chiếu tên tham số của alpha chứ không tham chiếu tên chỉ số hiệu năng như max_drawdown):",
    },
    {
      kind: "code",
      language: "bash",
      title: "Các câu lệnh tối ưu hoá tham số bằng vth optimize",
      code: `# Quét lưới tham số lookback, ema_span và rsi_max với mục tiêu tối đa hóa Sharpe ratio
vth optimize --alpha sample_momentum \\
  --dataset sample_panel \\
  --profile binance_spot \\
  --grid "lookback=[10,20,30]" \\
  --grid "ema_span=[30,50,100]" \\
  --grid "rsi_max=60..80:10" \\
  --objective sharpe_ratio \\
  --test-frac 0.3 \\
  --min-trades 15

# Chạy từ tệp nguồn (--source) với --constraint chỉ tham chiếu tên tham số alpha (ví dụ lookback < ema_span)
vth optimize --source alphas/sample_momentum.py \\
  --dataset sample_panel \\
  --profile binance_spot \\
  --grid "lookback=10..30:5" \\
  --grid "ema_span=[20,30,50]" \\
  --grid "top_pct=[0.1,0.2,0.3]" \\
  --constraint "lookback < ema_span" \\
  --objective calmar_ratio \\
  --test-frac 0.25`,
    },
    {
      kind: "table",
      headers: ["Hàm mục tiêu (Objective)", "Ý nghĩa tối ưu", "Tình huống áp dụng phù hợp"],
      rows: [
        ["sharpe_ratio", "Tối đa hoá tỷ số lợi nhuận / biến động tổng thể", "Chiến lược đa tài sản, danh mục cân bằng."],
        ["sortino_ratio", "Tối đa hoá lợi nhuận trên mỗi đơn vị rủi ro giảm giá", "Chiến lược bán khống hoặc giao dịch phái sinh."],
        ["calmar_ratio", "Tối đa hoá CAGR / Max Drawdown", "Chiến lược theo xu hướng (trend following) dài hạn."],
        ["profit_factor", "Tối đa hoá tỷ lệ tổng lãi / tổng lỗ", "Chiến lược giao dịch tần suất trung bình đến cao."],
        ["win_rate", "Tối đa hoá tỷ lệ thắng", "Chiến lược Mean Reversion hoặc chênh lệch giá (arbitrage)."],
      ],
    },
    {
      kind: "heading",
      text: "5. Phân Tích Bề Mặt Độ Nhạy Bằng Heatmap",
    },
    {
      kind: "paragraph",
      text: "Trên trang Optimize (/research/optimize), kết quả của quá trình grid search được hiển thị trực quan dưới dạng biểu đồ nhiệt Heatmap hai chiều giữa hai tham số bất kỳ.",
    },
    {
      kind: "bullets",
      items: [
        "Nhận diện robust plateau (cao nguyên ổn định): Vùng có màu sắc đậm đồng đều thể hiện các giá trị tham số lân cận nhau đều cho kết quả tốt. Đây là dấu hiệu của một chiến lược có tính khái quát cao và chịu được sự thay đổi điều kiện thị trường.",
        "Cảnh giác với isolated sharp peak (đỉnh nhọn đơn lẻ): Nếu tại điểm lookback=20, Sharpe ratio vọt lên 2.8, nhưng tại lookback=19 và lookback=21 Sharpe ratio tụt dốc về 0.4, đây là biểu hiện kinh điển của overfitting. Tuyệt đối không chọn đỉnh nhọn này để giao dịch tiền thật.",
      ],
    },
    {
      kind: "callout",
      tone: "warning",
      title: "Nguyên tắc chọn bộ tham số cuối cùng",
      text: "Đừng chọn bộ tham số đứng thứ 1 (Rank 1) chỉ vì điểm in-sample cao nhất. Hãy chọn bộ tham số nằm ở trung tâm của robust plateau, có tỷ lệ suy giảm out-of-sample thấp nhất và số lượng trade vượt ngưỡng kiểm định thống kê.",
    },
    {
      kind: "terms",
      items: [
        {
          term: "grid search",
          meaning: "Phương pháp vét cạn tìm kiếm tham số tối ưu bằng cách thử nghiệm toàn bộ các tổ hợp được định nghĩa sẵn.",
        },
        {
          term: "in-sample",
          meaning: "Tập dữ liệu dùng để huấn luyện và tối ưu hoá tham số cho mô hình chiến lược.",
        },
        {
          term: "out-of-sample",
          meaning: "Tập dữ liệu tách biệt chưa từng xuất hiện trong quá trình tối ưu, dùng để kiểm định độ tin cậy thực tế.",
        },
        {
          term: "walk-forward",
          meaning: "Quy trình kiểm định trượt liên tục các cửa sổ in-sample và out-of-sample theo dòng thời gian.",
        },
        {
          term: "overfitting",
          meaning: "Hiện tượng mô hình khớp quá chặt với nhiễu của dữ liệu quá khứ, làm mất khả năng dự báo trong tương lai.",
        },
        {
          term: "survivorship bias",
          meaning: "Sai số sống sót do chỉ chọn lọc những tài sản còn tồn tại tới hiện tại mà bỏ qua các tài sản đã bị huỷ niêm yết.",
        },
        {
          term: "Heatmap",
          meaning: "Biểu đồ nhiệt trực quan hoá bề mặt tương quan giữa 2 tham số quét và hàm mục tiêu cần tối ưu.",
        },
      ],
    },
  ],
};
