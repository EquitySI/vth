// plugintab (COM-07): the tab a JS plugin runs in, /plugins/<owner>/<name>.

export const plugintab: Readonly<Record<string, string>> = {
  // the title bar and the frame
  "May connect to": "Được kết nối tới",
  "No network": "Không có mạng",
  "Reading the manifest": "Đang đọc manifest",
  "Plugin frame": "Khung plugin",
  "Sandboxed plugin frame: reads market data only, connects to the origins above": "Khung plugin chạy trong sandbox: chỉ đọc dữ liệu thị trường, chỉ kết nối tới các origin ở trên",
  "Starting the plugin": "Đang khởi động plugin",
  "Blocked host": "Host bị chặn",
  Broken: "Hỏng",
  Crashed: "Bị treo",
  Disconnected: "Mất kết nối",
  "Retry now": "Thử lại ngay",
  "Not live": "Không trực tiếp",
  // what the host says about the frame
  "The plugin crashed": "Plugin đã bị treo",
  "The frame stopped. Nothing is drawn until it is reloaded.": "Khung đã dừng. Không có gì được vẽ cho đến khi tải lại.",
  "The plugin's connection to {} is down. Retrying in {n} s, try {n}. The chart stays, in grey, with the last price it had.":
    "Kết nối của plugin tới {} đã mất. Thử lại sau {} giây, lần {}. Biểu đồ vẫn còn, màu xám, với giá cuối cùng nó có.",
  "The plugin tried to reach {}, which its manifest does not list. The sandbox stopped it. Nothing was sent. The history from vth still shows.":
    "Plugin đã thử kết nối tới {}, nơi manifest của nó không liệt kê. Sandbox đã chặn lại. Không có gì được gửi đi. Lịch sử từ vth vẫn hiển thị.",
  "To remove it, copy this command and run it in a terminal. This page never removes a plugin.":
    "Để gỡ plugin, sao chép lệnh này và chạy trong terminal. Trang này không bao giờ gỡ plugin.",
  "Remove command": "Lệnh gỡ",
  // the plugin does not open
  "The plugin did not open": "Không mở được plugin",
  "cannot read the plugin equitysi/yahoo-chart: the frame did not answer hello within {n} s. Run vth plugins js-list in a terminal to see the same message.":
    "không đọc được plugin equitysi/yahoo-chart: khung không trả lời hello trong {} giây. Chạy vth plugins js-list trong terminal để thấy cùng thông báo.",
  "{} is not installed": "{} chưa được cài",
  "No plugin of that name is installed on this PC. A plugin is installed from a terminal, never from this page. Check a folder first: this command installs nothing.":
    "Không có plugin nào tên này được cài trên PC. Plugin được cài từ terminal, không bao giờ từ trang này. Hãy kiểm tra thư mục trước: lệnh này không cài gì cả.",
  "Install check command": "Lệnh kiểm tra trước khi cài",
  "Run it in a terminal, then open JS plugins to read the manifest and the checks.":
    "Chạy lệnh trong terminal, rồi mở JS plugin để đọc manifest và kết quả kiểm tra.",
  "Open JS plugins": "Mở JS plugin",
  "JS plugins": "JS plugin",
  "Installed, and its files cannot be read": "Đã cài, nhưng không đọc được các tệp của nó",
  "The frame was not started.": "Khung chưa được khởi động.",
  "The manifest or a file is gone or unreadable.": "Manifest hoặc một tệp đã mất hoặc không đọc được.",
  // what the plugin draws
  "Symbols": "Mã",
  Add: "Thêm",
  Range: "Khoảng",
  "Live": "Trực tiếp",
  New: "Mới",
  "Last price {n} at {}, not live": "Giá cuối {} lúc {}, không trực tiếp",
  "Data: history from vth": "Dữ liệu: lịch sử từ vth",
  "Data: history from vth, live ticks from Yahoo": "Dữ liệu: lịch sử từ vth, tick trực tiếp từ Yahoo",
  "{} price and volume over {}: opens at {}, closes at {}.": "{} giá và khối lượng trong {}: mở cửa {}, đóng cửa {}.",
  "Values of {} bars": "Giá trị của các thanh {}",
  "Change the symbol or the range below to write them into the address.": "Đổi mã hoặc khoảng bên dưới để ghi chúng vào địa chỉ.",
  "Showing {n} for {}: the address had a range the plugin does not have": "Đang hiển thị {} cho {}: địa chỉ có một khoảng mà plugin không có",
  "Showing {n} for {}: the address had a symbol the plugin cannot read": "Đang hiển thị {} cho {}: địa chỉ có một mã mà plugin không đọc được",
  "Showing {n} for {}: the address had a symbol the plugin cannot read and a range it does not have":
    "Đang hiển thị {} cho {}: địa chỉ có một mã mà plugin không đọc được và một khoảng mà nó không có",
  "No bars for {} in any dataset": "Không có thanh giá nào của {} trong bất kỳ dataset nào",
  "The host has no history for this symbol. Check the symbol, pick another chip, or download a dataset that has it.":
    "Host không có lịch sử của mã này. Hãy kiểm tra mã, chọn mã khác, hoặc tải dataset có mã này.",
  "Open Datasets": "Mở Dataset",
  "A symbol is 1 to 10 letters, digits, . or -": "Mã gồm 1 đến 10 chữ cái, chữ số, . hoặc -",
};
