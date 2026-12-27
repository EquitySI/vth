// Datasets, a dataset's page, the symbol list and the download form.

// A filter chip reads "<column> <condition> <value>". One key per column, so a pattern never takes a sentence.
const COLUMNS = ["symbol", "open", "high", "low", "close", "volume"];
const CONDITIONS: readonly (readonly [string, string])[] = [
  ["equal to", "bằng"],
  ["not equal to", "khác"],
  ["above", "trên"],
  ["at least", "từ"],
  ["below", "dưới"],
  ["at most", "tối đa"],
  ["is one of", "thuộc"],
  ["is not one of", "không thuộc"],
  ["between", "trong khoảng"],
  ["contains", "chứa"],
  ["starts with", "bắt đầu bằng"],
];
const EMPTINESS: readonly (readonly [string, string])[] = [
  ["is empty", "trống"],
  ["is not empty", "không trống"],
];
const chips = Object.fromEntries(
  COLUMNS.flatMap((column) => [
    ...CONDITIONS.map(([en, to]) => [`${column} ${en} {}`, `${column} ${to} {}`]),
    ...EMPTINESS.map(([en, to]) => [`${column} ${en}`, `${column} ${to}`]),
  ]),
);

// What a phone says under a symbol: what each bar size holds of it.
const HELD: readonly (readonly [string, string])[] = [
  ["Held", "đang có"],
  ["Missing", "thiếu"],
  ["-", "-"],
];
const heldPerBar = Object.fromEntries(
  HELD.flatMap(([minute, minuteTo]) => HELD.map(([day, dayTo]) => [`1m ${minute} · 1d ${day}`, `1m ${minuteTo} · 1d ${dayTo}`])),
);

export const data: Readonly<Record<string, string>> = {
  ...chips,
  ...heldPerBar,

  // the datasets list
  "Datasets": "Dataset",
  "Stocks": "Cổ phiếu",
  "Generated sample": "Mẫu tự sinh",
  "All {n}": "Tất cả {}",
  "Top {n}": "Top {}",
  "All {n}, {n} added": "Tất cả {}, thêm {}",
  "Action": "Thao tác",
  "Bar": "Bar",
  "Range": "Khoảng",
  "Download {}": "Tải xuống {}",
  "{n} missing": "thiếu {}",
  "Update {}": "Cập nhật {}",
  "Loading datasets": "Đang tải danh sách dataset",
  "The datasets did not load": "Không tải được dataset",
  "The list could not be refreshed": "Không làm mới được danh sách",
  "{} The list below is from the last time it loaded.": "{} Danh sách dưới đây là của lần tải gần nhất.",
  "{}: the download failed": "{}: tải xuống lỗi",
  "The download of {} failed: {}": "Tải {} lỗi: {}",
  "The download of {} failed: {} answered {n} (too many requests) after {n} tries. Nothing was written. Try again in a few minutes.":
    "Tải {} lỗi: {} trả về {} (quá nhiều yêu cầu) sau {} lần thử. Chưa ghi gì. Thử lại sau vài phút.",
  "{} answered {n} (too many requests) after {n} tries. Nothing was written. Try again in a few minutes.":
    "{} trả về {} (quá nhiều yêu cầu) sau {} lần thử. Chưa ghi gì. Thử lại sau vài phút.",

  // one dataset
  "Loading the dataset": "Đang tải dataset",
  "Loading the rows": "Đang tải các dòng",
  "Loading the rows...": "Đang tải các dòng...",
  "The dataset did not load": "Không tải được dataset",
  "This dataset no longer exists": "Dataset này không còn nữa",
  "dataset {} not found": "không tìm thấy dataset {}",
  "{} is being downloaded by job {}. Wait for it to finish or cancel it, then delete.": "Tác vụ {2} đang tải {1}. Chờ xong hoặc hủy tác vụ rồi hãy xóa.",
  "{} is written by the live feed that runs now. Stop the live feed, then delete its data.": "Live feed đang chạy và đang ghi vào {}. Dừng live feed rồi hãy xóa dữ liệu.",
  "Invalid": "Không hợp lệ",
  "Facts": "Thông tin",
  "About this dataset": "Về dataset này",
  "The dataset could not be refreshed": "Không làm mới được dataset",
  "{} What you see is from the last time it loaded.": "{} Bạn đang xem dữ liệu của lần tải gần nhất.",
  "page": "trang",
  "Next page": "Trang sau",
  "The update of {} failed: {}": "Cập nhật {} lỗi: {}",
  "How to look at the rows": "Cách xem dữ liệu",
  "Table": "Bảng",
  "Chart": "Biểu đồ",

  // not downloaded, delete
  "The download failed": "Tải xuống lỗi",
  "Delete the data of {}?": "Xóa dữ liệu của {}?",
  "{n} row ({}) are removed from this PC.": "{} dòng ({}) sẽ bị xóa khỏi PC này.",
  "{n} rows ({}) are removed from this PC.": "{} dòng ({}) sẽ bị xóa khỏi PC này.",

  // facts and statistics
  "When a backtest loads it: rows x (8 x (1 + numeric columns) + 64) bytes.": "Khi một backtest nạp: số dòng x (8 x (1 + số cột kiểu số) + 64) byte.",
  "When a backtest loads it: rows x (8 x (1 + numeric columns) + 64) bytes. The data cache holds it now.":
    "Khi một backtest nạp: số dòng x (8 x (1 + số cột kiểu số) + 64) byte. Cache dữ liệu đang giữ nó.",
  "{} and {n} more": "{} và {} nữa",
  "No longer on the list: {}. The bars stay and are not updated.": "Không còn trong danh sách: {}. Các bar vẫn giữ và không được cập nhật.",
  "Open the symbol list": "Mở danh sách symbol",
  "The statistics did not load": "Không tải được thống kê",
  "Computed from every row, which takes up to 30 seconds on a large dataset.": "Tính trên mọi dòng, dataset lớn có thể mất tới 30 giây.",
  "{n} to {n}": "{} đến {}",
  "Total return": "Tổng lợi nhuận",
  "Avg value traded": "Giá trị giao dịch TB",
  "Zero-volume bars": "Bar không có khối lượng",
  "Column": "Cột",
  "Columns": "Cột",
  "Nulls": "Null",
  "Max": "Max",
  "Broker": "Broker",
  "File": "File",
  "Fingerprint": "Fingerprint",

  // the table view
  "above": "trên",
  "at least": "từ",
  "below": "dưới",
  "at most": "tối đa",
  "is one of": "thuộc",
  "is not one of": "không thuộc",
  "between": "trong khoảng",
  "contains": "chứa",
  "is empty": "trống",
  "Give two values with a comma between them.": "Nhập hai giá trị, cách nhau bằng dấu phẩy.",
  "from {d}": "từ {}",
  "The rows did not load": "Không tải được các dòng",
  "Every filter has to hold at once. Remove one, or clear them all to see every row.": "Các bộ lọc phải đúng cùng lúc. Gỡ bớt một cái, hoặc bỏ hết để xem mọi dòng.",
  "Page {n} of {n}": "Trang {}/{}",

  // the SQL view
  "Read-only. One SELECT over the table data, this dataset only. Up to {n} s and {n} MB.":
    "Chỉ đọc. Một câu SELECT trên bảng data, chỉ dataset này. Tối đa {} s và {} MB.",
  "The last {n} bars of {}": "{} bar gần nhất của {}",
  "Bars and price range per symbol": "Số bar và biên độ giá theo symbol",
  "The busiest bars": "Các bar giao dịch nhiều nhất",
  "Running...": "Đang chạy...",
  "Cancelled. The query was not finished.": "Đã hủy. Query chưa chạy xong.",
  "Change the query and run it again, or start from one of these.": "Sửa query rồi chạy lại, hoặc bắt đầu từ một mẫu dưới đây.",
  "Run it again, or start from one of these.": "Chạy lại, hoặc bắt đầu từ một mẫu dưới đây.",
  "Run the query to see rows, or start from one of these.": "Chạy query để xem kết quả, hoặc bắt đầu từ một mẫu dưới đây.",
  "No rows": "Không có dòng nào",
  "{n} rows in {n} ms. {n} long value cut short.": "{} dòng trong {} ms. {} giá trị dài bị cắt bớt.",
  "The query failed": "Query lỗi",
  "Only one SELECT statement can run here.": "Ở đây chỉ chạy được một câu SELECT.",
  "This query reaches outside the dataset. Only the table data can be read.": "Query này đọc ra ngoài dataset. Chỉ đọc được bảng data.",
  "The query ran longer than {n} s. Narrow it, or raise the limit in the data settings.": "Query chạy quá {} s. Thu hẹp query, hoặc nâng hạn mức trong cài đặt dữ liệu.",
  "The query needed more than {n} MB. Narrow it, or raise the limit in the data settings.": "Query cần hơn {} MB. Thu hẹp query, hoặc nâng hạn mức trong cài đặt dữ liệu.",
  "The query is longer than {n} characters.": "Query dài hơn {} ký tự.",

  // the chart view
  "It has no {} column. The Table view shows its rows.": "Không có cột {}. Xem các dòng ở mục Bảng.",
  "It has no {} columns. The Table view shows its rows.": "Không có các cột {}. Xem các dòng ở mục Bảng.",
  "All bars": "Mọi bar",
  "The bars did not load": "Không tải được các bar",
  "Loading the bars": "Đang tải các bar",
  "No bars of {}": "Không có bar của {}",
  "Show all bars": "Xem mọi bar",
  "{} price and volume from {d} to {d}: opens at {}, closes at {}, between {} and {}.":
    "Giá và khối lượng của {} từ {} đến {}: mở cửa {}, đóng cửa {}, dao động từ {} đến {}.",
  "{n} bars of {} drawn as {n} candles: each is the first open, highest high, lowest low, last close and summed volume of its bars.":
    "{} bar {} vẽ thành {} nến: mỗi nến lấy open đầu, high cao nhất, low thấp nhất, close cuối và tổng volume của các bar trong đó.",
  "{n} bar of {}.": "{} bar {}.",
  "{n} bars of {}.": "{} bar {}.",
  "{} to {} UTC": "{} đến {} UTC",
  "{} to {} ICT, {} to {} UTC, {n} bars": "{} đến {} ICT, {} đến {} UTC, {} bar",
  "{} to {} ICT, {} to {} UTC, {n} bars. {}": "{} đến {} ICT, {} đến {} UTC, {} bar. {}",

  // the symbol list
  "Loading the symbol list": "Đang tải danh sách symbol",
  "The symbol list did not load": "Không tải được danh sách symbol",
  "The list was not changed": "Chưa đổi được danh sách",
  "Off the list: {}. Their bars stay and are no longer updated.": "Đã ra khỏi danh sách: {}. Các bar vẫn giữ và không còn được cập nhật.",
  "Rank": "Hạng",
  "Added": "Mới thêm",
  "Category": "Nhóm",
  "Held": "Đang có",
  "Missing": "Thiếu",
  "Select {}": "Chọn {}",
  "Search the list": "Tìm trong danh sách",
  "Search the symbols of {}": "Tìm symbol của {}",

  // the download form and its job
  "Loading the markets": "Đang tải danh sách thị trường",
  "The markets did not load": "Không tải được danh sách thị trường",
  // dates here have non-breaking hyphens, which {d} does not take
  "No": "Không",
  "Latest closed bar": "Bar đóng gần nhất",
  "Check and start": "Kiểm tra và bắt đầu",
  "Check": "Kiểm tra",
  "Start": "Bắt đầu",
  "{} keeps 1m bars from {}: the download starts there.": "{} chỉ lưu bar 1m từ {}: lượt tải bắt đầu từ đó.",
  "Rows and size": "Số dòng và dung lượng",
  "{n} row, about {}": "{} dòng, khoảng {}",
  "{n} rows, about {}": "{} dòng, khoảng {}",
  "Requests": "Lượt gọi",
  "{n} request": "{} lượt gọi",
  "{n} requests": "{} lượt gọi",
  "Cancelled": "Đã hủy",
  "Starting": "Đang bắt đầu",
  "Started": "Bắt đầu lúc",
  "{} is ready": "{} đã sẵn sàng",
  "Open dataset": "Mở dataset",
  "{} had no data and was skipped.": "{} không có dữ liệu nên đã bỏ qua.",
  "The broker answered {n} (too many requests) on {} after {n} tries.": "Broker trả về {} (quá nhiều yêu cầu) ở {} sau {} lần thử.",
  "download {} not found": "không tìm thấy lượt tải {}",
  "A download is started on the PC, which keeps the data. Start it there and follow the job under Jobs there.":
    "Việc tải được bắt đầu trên PC, nơi lưu dữ liệu. Hãy bắt đầu ở đó và theo dõi trong mục tác vụ.",
  "A download is started on the PC, which keeps the data. Start it there and follow the job in the Jobs panel.":
    "Việc tải được bắt đầu trên PC, nơi lưu dữ liệu. Hãy bắt đầu ở đó và theo dõi trong mục tác vụ.",
};
