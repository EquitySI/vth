// Words of the alphas screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const alphas: Readonly<Record<string, string>> = {
  "Choose a dataset": "Chọn một dataset",
  "Choose a profile": "Chọn một profile",
  "No errors": "Không có lỗi",
  "No profile fits": "Không có profile phù hợp",
  "This alpha has no data of its own. It reads the dataset chosen below.": "Alpha này không có dữ liệu riêng. Nó đọc dataset chọn bên dưới.",
  "Validate checks the imports, the signature, the output, a look-ahead and the lookback. Press Validate to run it on this version of the file.": "Validate kiểm tra import, chữ ký hàm, đầu ra, look-ahead và lookback. Bấm Validate để chạy trên bản này của tệp.",
  "No look-ahead: each bar read alone gives what the whole run gave": "Không có look-ahead: mỗi thanh đọc riêng cho kết quả như cả lần chạy",
  "The check did not finish.": "Lần kiểm tra chưa xong.",
  "The run failed.": "Lần chạy thất bại.",
  "A number above 0, for example 10000.": "Một số lớn hơn 0, ví dụ 10000.",
  "A number, for example 0.5.": "Một số, ví dụ 0.5.",
  "A whole number, for example 24.": "Một số nguyên, ví dụ 24.",
  "Choose a dataset.": "Chọn một dataset.",
  "No profile fits the data of this alpha.": "Không có profile nào phù hợp với dữ liệu của alpha này.",
  "A flat position until you write the rule": "Vị thế phẳng cho đến khi bạn viết quy tắc",
  "Fade the stretch of each symbol from its recent mean": "Đánh ngược đoạn lệch của mỗi mã khỏi mức trung bình gần đây",
  "Follow the EMA trend of each symbol, long or short": "Theo xu hướng EMA của mỗi mã, mua hoặc bán",
  "Long the strongest, short the weakest of every symbol": "Mua mã mạnh nhất, bán mã yếu nhất trong mọi mã",
  "Mean reversion": "Hồi quy về trung bình",
  "Blank": "Trống",
  "Trend": "Xu hướng",
  "Cross-section": "Cắt ngang",

  // The alpha page (UX-08h): Results, Setup and Optimize. The design's catalogs have the rest.
  "The backtest is running. Its numbers and curves show here when it ends.": "Backtest đang chạy. Các con số và đường cong của nó hiện ở đây khi chạy xong.",
  "A run is refused while a check stands above. A grid asks first above {n} trials and is refused above {n}. Every backtest checks for look-ahead before it runs.":
    "Lần chạy bị từ chối khi còn một kiểm tra ở trên chưa qua. Lưới hỏi trước khi vượt {1} lượt thử và bị từ chối khi vượt {2}. Mọi backtest đều kiểm tra look-ahead trước khi chạy.",
  "Each profile is a column of the run matrix: its fees differ, so every profile is read on its own. Funding is never counted as zero: a profile that does not model it says so.":
    "Mỗi profile là một cột của ma trận chạy: phí của chúng khác nhau nên mỗi profile được đọc riêng. Funding không bao giờ được tính là 0: profile nào không mô hình hóa nó sẽ nói rõ.",
  "Every run stores the resolved setup, the code version and the data it read.": "Mỗi lần chạy lưu cấu hình đã xác định, phiên bản mã và dữ liệu nó đã đọc.",
  "One run for each symbol under each profile. The params are shared by every run, and each result is read under its own symbol and profile.":
    "Một lần chạy cho mỗi mã dưới mỗi profile. Các tham số dùng chung cho mọi lần chạy, và mỗi kết quả được đọc theo mã và profile riêng của nó.",
  "The code declares the data it reads: the symbols, the bar and the days. Each value is stamped and read at the close of its bar.":
    "Mã khai báo dữ liệu nó đọc: các mã, khung nến và các ngày. Mỗi giá trị được đóng dấu và đọc lúc đóng nến của nó.",
  "The code declares what it trades, apart from the data it reads: the venue, the instrument and the symbol.":
    "Mã khai báo thứ nó giao dịch, tách khỏi dữ liệu nó đọc: sàn, công cụ và mã.",
  "{n} run of this alpha, newest first.": "{n} lượt chạy của alpha này, mới nhất trước.",
  "Best objective": "Mục tiêu tốt nhất",
  "What the alpha's code declares: its type, its default and the bounds it may move in": "Điều mã của alpha khai báo: kiểu, giá trị mặc định và giới hạn được di chuyển",
  "{}, default {}, {n} to {n} step {n}": "{}, mặc định {}, {} đến {} bước {}",
  "{}, default {}, {n} to {n}": "{}, mặc định {}, {} đến {}",
  "{}, default {}, no bounds": "{}, mặc định {}, không có giới hạn",
  "The backtest did not start": "Backtest chưa bắt đầu",
  "It runs on this computer. Stop ends it after the trial that is running.": "Chạy trên máy này. Dừng sẽ kết thúc sau lượt thử đang chạy.",
  "The grid makes {n} trials, above the cap of {n} that runs without asking.": "Lưới tạo ra {1} lượt thử, vượt mức {2} được chạy mà không hỏi.",
  "Narrow a range, or add a constraint, to try fewer. Every trial is stored, and the best five keep their curves.":
    "Thu hẹp một khoảng, hoặc thêm một ràng buộc, để thử ít hơn. Mọi lượt thử đều được lưu, và năm lượt tốt nhất giữ đường cong của chúng.",
  "{n} of {n} runs done.": "Đã xong {1} trên {2} lần chạy.",
  "The run is done: {n} backtest stored.": "Lần chạy đã xong: đã lưu {n} backtest.",
  "The run is done: {n} backtests stored.": "Lần chạy đã xong: đã lưu {n} backtest.",
  "This alpha cannot be optimized": "Alpha này không tối ưu được",
  "{} does not load, or it is not in the library. Open its code to fix it.": "{} không tải được, hoặc không có trong thư viện. Mở mã của nó để sửa.",
  "Every symbol": "Mọi mã",

  // The alpha page header (UX11-23): the Version menu, Duplicate, Archive; the Profiles in use card of the summary.
  "Show the code": "Xem mã",
  "Archive": "Lưu trữ",
  "Duplicate {}": "Nhân bản {}",
  "Archive {}?": "Lưu trữ {}?",
  "New name": "Tên mới",
  "Use lower-case letters, digits and underscores, starting with a letter.": "Dùng chữ thường, chữ số và dấu gạch dưới, bắt đầu bằng một chữ cái.",
  "A copy of the file of {} under a new name. The copy has no runs of its own.": "Một bản sao tệp của {} dưới tên mới. Bản sao chưa có lần chạy nào.",
  "The file moves to alphas/.archive/ and {} leaves every list. Its runs and stored versions stay. Bring it back with vth alphas unarchive {}.":
    "Tệp chuyển vào alphas/.archive/ và {1} rời khỏi mọi danh sách. Các lần chạy và phiên bản đã lưu vẫn giữ. Đưa lại bằng vth alphas unarchive {2}.",
  "Saved {}. This is a stored source, read only; the file on disk is another version.": "Đã lưu {}. Đây là mã nguồn đã lưu, chỉ đọc; tệp trên đĩa là một phiên bản khác.",
  "saved {}": "đã lưu {}",
  "saved {}, {}": "đã lưu {1}, {2}",
  "on disk": "trên đĩa",
  "Not stored": "Chưa lưu",
  "{n} run, {n} strategy": "{} lượt chạy, {} chiến lược",
  "{n} runs, {n} strategy": "{} lượt chạy, {} chiến lược",
  "{n} run, {n} strategies": "{} lượt chạy, {} chiến lược",
  "No profile is used yet. A backtest picks one.": "Chưa có profile nào được dùng. Một backtest sẽ chọn một profile.",
};
