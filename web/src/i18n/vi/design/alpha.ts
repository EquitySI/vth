// The alpha page (`/research/alphas/:name`): its header, the four tabs, the runs of the alpha and the Code tab.
// Quant terms stay in the original language.

export const alpha: Readonly<Record<string, string>> = {
  "Opening the alpha": "Đang mở alpha",
  "Loading the header": "Đang tải phần đầu",
  "{} pages": "Các trang của {}",
  "More about this alpha": "Thêm về alpha này",
  "Backtested": "Đã backtest",
  "Run repeats run {}: its dataset, its days, its profile and its parameter values.": "Run chạy lại lần chạy {}: cùng dataset, cùng khoảng ngày, cùng hồ sơ và cùng giá trị tham số.",
  "Last run failed": "Lần chạy gần nhất bị lỗi",
  "Never run, owner {}": "Chưa chạy, chủ sở hữu {}",
  "Last run {}, just now, owner {}": "Lần chạy gần nhất {}, vừa xong, chủ sở hữu {}",
  "Last run {}, {n} min ago, owner {}": "Lần chạy gần nhất {}, {} phút trước, chủ sở hữu {}",
  "Last run {}, {n} h ago, owner {}": "Lần chạy gần nhất {}, {} giờ trước, chủ sở hữu {}",
  "Last run {}, {n} d ago, owner {}": "Lần chạy gần nhất {}, {} ngày trước, chủ sở hữu {}",
  "Run is off. {}": "Chưa chạy được. {}",
  "Duplicate is an example": "Nhân bản chỉ là ví dụ",
  "Archive is an example": "Lưu trữ chỉ là ví dụ",
  "Switching to another version is an example": "Chuyển sang phiên bản khác chỉ là ví dụ",
  "This page draws the action; the mock library does not change.": "Trang này chỉ vẽ thao tác; thư viện mẫu không thay đổi.",
  "Showing what was read before.": "Đang hiện dữ liệu đã đọc trước đó.",
  "Built in slice B5": "Làm ở phần B5",

  // Results
  "This alpha has not run yet": "Alpha này chưa chạy lần nào",
  "Open Setup": "Mở Thiết lập",
  "Run starts a backtest with the setup of the alpha. Its numbers, its three curves and the run show here.":
    "Nút Chạy bắt đầu một backtest với thiết lập của alpha. Số liệu, ba đường cong và lượt chạy sẽ hiện ở đây.",
  "No backtest of this alpha has succeeded yet.": "Chưa có backtest nào của alpha này thành công.",
  "No backtest of this alpha has succeeded yet, so there are no numbers or curves.": "Chưa có backtest nào của alpha này thành công, nên chưa có số liệu hay đường cong.",
  "The backtest failed (run {})": "Backtest bị lỗi (lượt chạy {})",
  "Progress of the backtest of {}": "Tiến độ backtest của {}",
  "Backtest of {} while it runs": "Backtest của {} khi đang chạy",
  "Latest backtest of {}": "Backtest gần nhất của {}",
  "Latest backtest: run {}, {d} to {d}, profile {}, {n} bars.": "Backtest gần nhất: lượt chạy {}, {} đến {}, hồ sơ {}, {} bar.",
  "Run {} is running: the curves hold the bars it has simulated so far.": "Lượt chạy {} đang chạy: các đường cong gồm những bar đã mô phỏng đến lúc này.",

  // the runs of the alpha
  "Runs of this alpha": "Lượt chạy của alpha này",
  "{n} in all, newest first": "{} lượt, mới nhất trước",
  "{n} of {n} runs, {}, newest first": "{} / {} lượt chạy, {}, mới nhất trước",
  "{n} of {n} runs, all time, newest first": "{} / {} lượt chạy, toàn bộ thời gian, mới nhất trước",
  "This alpha has {n} runs in all. Widen the period to see more.": "Alpha này có {} lượt chạy tất cả. Hãy mở rộng giai đoạn để xem thêm.",
  "This alpha has {n} run in all. Widen the period to see more.": "Alpha này có {} lượt chạy tất cả. Hãy mở rộng giai đoạn để xem thêm.",
  "{}. Runs of the {}. Updated {}.": "{}. Lượt chạy trong {}. Cập nhật {}.",
  "Optimize trial": "Lượt thử Optimize",
  "{}, Optimize trial": "{}, Lượt thử tối ưu",
  "Optimize trials and paper runs are not served as run kinds yet; their rows are an example":
    "Lượt thử tối ưu và lượt chạy paper chưa được cung cấp như một loại lượt chạy; các dòng này chỉ là ví dụ",
  "Tick one more run to compare. Up to {n} runs.": "Chọn thêm một lượt chạy để so sánh. Tối đa {} lượt.",
  "the selected runs": "các lượt chạy đã chọn",
  "Select run {}": "Chọn lượt chạy {}",
  "Paper": "Paper",

  // Code
  "Code actions": "Thao tác với mã",
  "Checks": "Kiểm tra",
  "Problems {n}": "Vấn đề {}",
  "{n} error and {n} warning. An error blocks Run.": "{} lỗi và {} cảnh báo. Còn lỗi thì không chạy được.",
  "{n} errors and {n} warning. An error blocks Run.": "{} lỗi và {} cảnh báo. Còn lỗi thì không chạy được.",
  "{n} errors and {n} warnings. An error blocks Run.": "{} lỗi và {} cảnh báo. Còn lỗi thì không chạy được.",
  "Run did not finish": "Lần chạy chưa xong",
};
