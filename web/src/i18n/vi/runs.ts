// Words of the runs screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const runs: Readonly<Record<string, string>> = {
  // the run detail and Compare, over the real commands
  "none": "không có",
  "Equity and metrics": "Equity và metrics",
  "Loading the setup and checks": "Đang tải thiết lập và kiểm tra",
  "Every bar of the dataset": "Mọi bar của dataset",
  // the folds of an optimization started with --walk-forward
  "Walk-forward folds": "Các fold walk-forward",
  "{}, window {n} bars, step {n}, embargo {n}": "{}, cửa sổ {} bar, bước {}, embargo {}",
  "Fold": "Fold",
  "Folds": "Số fold",
  "Search period": "Giai đoạn tìm kiếm",
  "Test period": "Giai đoạn test",
  "No eligible step": "Không có bước đủ điều kiện",
  "Stability of the choice": "Độ ổn định của lựa chọn",
  "Rank stability": "Độ ổn định thứ hạng",
  "Out-of-sample return": "Lợi nhuận out-of-sample",
  "Out-of-sample drawdown": "Drawdown out-of-sample",
  "Folds with a positive test": "Fold có test dương",
  // the runs list with paper, and Compare
  "Alpha A to Z": "Alpha A đến Z",
  "Alpha Z to A": "Alpha Z đến A",
  "Best total return": "Tổng lợi nhuận cao nhất",
  "Worst total return": "Tổng lợi nhuận thấp nhất",
  "Deepest drawdown": "Drawdown sâu nhất",
  "A paper session is not stored as a run yet": "Phiên paper chưa được lưu thành lượt chạy",
  "The list shows the session the app holds now, with its result so far. Open it to see the alpha or the strategy it runs.":
    "Danh sách cho thấy phiên mà ứng dụng đang giữ, với kết quả đến lúc này. Mở phiên để xem alpha hoặc chiến lược nó đang chạy.",
  "The session now": "Phiên hiện tại",
  "Paper: Compare takes backtests": "Paper: So sánh chỉ nhận backtest",
  "Run {} is an optimization": "Lượt chạy {} là một lần tối ưu",
  "Remove run {}": "Bỏ lượt chạy {}",
  "An optimization has no equity curve, so it is left out of the chart. The other runs are compared without it.":
    "Một lần tối ưu không có đường equity nên không nằm trong biểu đồ. Các lượt chạy khác vẫn được so sánh.",
  "An optimization has no equity curve, so it is left out of the chart. Add finished backtests to compare.":
    "Một lần tối ưu không có đường equity nên không nằm trong biểu đồ. Thêm các backtest đã xong để so sánh.",
  "{n} of {n} runs: that is the most this screen draws. Remove a run to add another. {}":
    "{}/{} lượt chạy: màn hình này không vẽ được nhiều hơn. Bỏ một lượt chạy để thêm lượt khác. {}",
  "{n} of {n} runs. Each line has its own colour and pattern. {}": "{}/{} lượt chạy. Mỗi đường có màu và kiểu nét riêng. {}",
  "The trades of this run are still stored. Try the page again.": "Các giao dịch của lượt chạy này vẫn được lưu. Hãy thử lại trang này.",
  "{} elapsed": "đã chạy {}",
  "Zone of the end": "Múi giờ của thời điểm cuối",
  "The computer that made this run set the zone. Its figures stay as they are; the same run today can read other bars at its end.":
    "Máy tính đã chạy lượt này quyết định múi giờ. Các số liệu của lượt chạy giữ nguyên; chạy lại lượt này hôm nay có thể đọc các bar khác ở cuối giai đoạn.",
};
