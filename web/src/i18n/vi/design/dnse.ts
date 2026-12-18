// dnse (PLG-25): the three DNSE plugins' tabs (data, account, dashboard) and the order-intent sketch.
// LIVE, SANDBOX, symbols, contract names, `broker.read`, `broker.order` and PERMISSION stay as the host writes them.

export const dnse: Readonly<Record<string, string>> = {
  // dnse-data: the explorer and the chart
  "Data: OHLCV bars of the dnse source through vth, in Vietnam time (UTC+7). Order book: the touch only (best bid and ask, with sizes). Depth is not available.":
    "Dữ liệu: thanh giá OHLCV của nguồn dnse qua vth, theo giờ Việt Nam (UTC+7). Sổ lệnh: chỉ có giá tốt nhất (bid và ask tốt nhất, kèm khối lượng). Không có độ sâu sổ lệnh.",
  "Sandboxed plugin frame: reads DNSE market data through vth, nothing leaves this computer":
    "Khung plugin chạy trong sandbox: đọc dữ liệu thị trường DNSE qua vth, không có gì rời khỏi máy này",
  "Chart {}": "Biểu đồ {}",
  Charted: "Đang vẽ",
  Closed: "Đã đóng cửa",
  "Closed, last bar {}": "Đã đóng cửa, thanh cuối {}",
  Indices: "Chỉ số",
  Polled: "Cập nhật định kỳ",
  "{n} datasets": "{} dataset",
  "Last bar {}": "Thanh cuối {}",
  "Last candle {}, forming": "Nến cuối {}, đang hình thành",
  "Not live {}": "Không trực tiếp {}",
  "No DNSE dataset yet": "Chưa có dataset DNSE",
  "The explorer lists the datasets of the DNSE source. Download one with a command and it appears here.":
    "Trình khám phá liệt kê các dataset của nguồn DNSE. Tải một dataset bằng lệnh và nó sẽ hiện ở đây.",
  "The DNSE feed is down": "Nguồn DNSE đã mất",
  "The bars keep what they had, in grey, and are not live until the feed is back. The last bar is at {}.":
    "Các thanh giữ nguyên những gì đã có, màu xám, và không trực tiếp cho đến khi nguồn trở lại. Thanh cuối lúc {}.",
  "The chart draws what the source has. A longer range needs a download of more history.":
    "Biểu đồ vẽ những gì nguồn có. Muốn khoảng dài hơn cần tải thêm lịch sử.",
  "{}: Updated {n} s ago": "{}: Cập nhật {} giây trước",
  "{}: Updated {n} min ago": "{}: Cập nhật {} phút trước",
  "{}: Updated {n} h ago": "{}: Cập nhật {} giờ trước",
  "Polled datasets update at their feed rate; the live ones are current.":
    "Dataset cập nhật định kỳ được làm mới theo nhịp của nguồn; dataset trực tiếp luôn là mới nhất.",
  "History of {} starts at {}: {n} 1-minute bars": "Lịch sử của {} bắt đầu lúc {}: {} thanh 1 phút",
  "{} {} candles with volume: {n} bars from {} to {}": "{1} nến {2} kèm khối lượng: {3} thanh từ {4} đến {5}",
  "{} {} candles with volume: {n} bars": "{1} nến {2} kèm khối lượng: {3} thanh",

  // dnse-account: the account and what the host says about it
  "LIVE account, read only": "Tài khoản LIVE, chỉ đọc",
  "This is a real account. The plugin only reads it: no order can be placed, changed or cancelled from here.":
    "Đây là tài khoản thật. Plugin chỉ đọc nó: không thể đặt, sửa hay hủy lệnh từ đây.",
  "{}, connector {}": "{}, connector {}",
  "Connect a DNSE account in Connections, as a sandbox or a live one. This plugin reads it through vth, read only, and sends nothing anywhere.":
    "Hãy kết nối tài khoản DNSE trong Kết nối, loại sandbox hoặc loại live. Plugin đọc nó qua vth, chỉ đọc, và không gửi gì đi đâu cả.",
  "No DNSE account connected": "Chưa kết nối tài khoản DNSE",
  "Sandboxed plugin frame: reads the account through vth, read only, nothing leaves this computer":
    "Khung plugin chạy trong sandbox: đọc tài khoản qua vth, chỉ đọc, không có gì rời khỏi máy này",
  "As of": "Tại thời điểm",
  "every {n} s": "mỗi {} giây",
  "Order id": "Mã lệnh",
  Pending: "Chờ khớp",
  "Showing the newest {n}": "Đang hiện {} mục mới nhất",
  "No open position.": "Không có vị thế mở.",
  "No open order.": "Không có lệnh mở.",
  "No fill yet.": "Chưa có lệnh khớp.",
  "Nothing on this account yet": "Chưa có gì trên tài khoản này",
  "No position, no open order and no fill. The cash is all there is. A new order or fill shows here within a few seconds.":
    "Không có vị thế, lệnh mở hay lệnh khớp. Chỉ có tiền mặt. Lệnh hay khớp mới sẽ hiện ở đây trong vài giây.",
  "Bid size": "Khối lượng bid",
  Touch: "Giá tốt nhất",
  "Touch bid / ask": "Bid / ask tốt nhất",
  "Touch only: depth is not available": "Chỉ có giá tốt nhất: không có độ sâu sổ lệnh",
  "Touch only: depth is not available.": "Chỉ có giá tốt nhất: không có độ sâu sổ lệnh.",
  "No quote": "Chưa có giá",
  "No quote: this connector cannot prove a touch. A missing quote is not a zero.":
    "Chưa có giá: connector này không chứng minh được giá tốt nhất. Thiếu giá không phải là số không.",
  "No quote: this connector cannot prove a touch.": "Chưa có giá: connector này không chứng minh được giá tốt nhất.",
  "Read only: this plugin cannot place, change or cancel an order, and nothing on this page acts. There is no profit and loss, because the snapshot has no mark price.":
    "Chỉ đọc: plugin này không thể đặt, sửa hay hủy lệnh, và không có gì trên trang này thực hiện hành động. Không có lãi lỗ vì ảnh chụp không có giá mark.",
  "The DNSE connector is not answering": "Connector DNSE không trả lời",
  "Updated {n} s ago, retrying in {n} s. The last snapshot stays, in grey. The DNSE connector does not answer.":
    "Cập nhật {} giây trước, thử lại sau {} giây. Ảnh chụp cuối vẫn còn, màu xám. Connector DNSE không trả lời.",
  "The host sends nothing while a tab is hidden. The numbers are the last ones, and come back when the tab is shown.":
    "Host không gửi gì khi tab bị ẩn. Các con số là con số cuối cùng, và sẽ cập nhật lại khi tab được hiện.",
  "The host refused: PERMISSION": "Host từ chối: PERMISSION",
  "This plugin's manifest does not list broker.read, so vth sends it no account data. Nothing was read. The plugin has to declare the permission, and the person has to accept it, before an account is read.":
    "Manifest của plugin này không liệt kê broker.read, nên vth không gửi dữ liệu tài khoản cho nó. Không có gì được đọc. Plugin phải khai báo quyền và người dùng phải chấp nhận, thì tài khoản mới được đọc.",
  "dnse-sandbox": "dnse-sandbox",
  "dnse-main": "dnse-main",

  // dnse-dashboard
  "Data: OHLCV bars of the dnse source through vth, in Vietnam time (UTC+7); the account and the touch are read through vth, read only. Nothing leaves this computer.":
    "Dữ liệu: thanh giá OHLCV của nguồn dnse qua vth, theo giờ Việt Nam (UTC+7); tài khoản và giá tốt nhất được đọc qua vth, chỉ đọc. Không có gì rời khỏi máy này.",
  "Sandboxed plugin frame: reads DNSE market data and the account through vth, read only, nothing leaves this computer":
    "Khung plugin chạy trong sandbox: đọc dữ liệu thị trường DNSE và tài khoản qua vth, chỉ đọc, không có gì rời khỏi máy này",
  "As of {}. Read only: nothing here places or changes an order.": "Tại thời điểm {}. Chỉ đọc: không có gì ở đây đặt hay sửa lệnh.",
  "Not live, last bar {}": "Không trực tiếp, thanh cuối {}",
  "The charts keep what they had, in grey, and are not live until the feed is back. The account side is read apart from the feed.":
    "Các biểu đồ giữ nguyên những gì đã có, màu xám, và không trực tiếp cho đến khi nguồn trở lại. Phần tài khoản được đọc riêng, không qua nguồn.",
  "The dashboard draws the front contract, the basis against VN30 and the calendar spread. Download the datasets with these commands and it fills in.":
    "Bảng điều khiển vẽ hợp đồng gần nhất, basis so với VN30 và calendar spread. Tải các dataset bằng những lệnh này là nó sẽ có dữ liệu.",
  "VN30F1M candles": "Nến VN30F1M",
  Average: "Trung bình",
  Basis: "Basis",
  "Basis and premium": "Basis và premium",
  "Basis: VN30F1M close minus VN30 close, in index points, over {n} bars":
    "Basis: giá đóng cửa VN30F1M trừ giá đóng cửa VN30, tính bằng điểm chỉ số, trên {} thanh",
  "Basis uses {n} of {n} bars: it is drawn only where both series have a bar":
    "Basis dùng {} trên {} thanh: chỉ được vẽ ở nơi cả hai chuỗi đều có thanh",
  "Calendar spread": "Calendar spread",
  "Calendar spread: VN30F2M close minus VN30F1M close, in index points, over {n} bars":
    "Calendar spread: giá đóng cửa VN30F2M trừ giá đóng cửa VN30F1M, tính bằng điểm chỉ số, trên {} thanh",
  "VN30F2M minus VN30F1M, latest {n} points": "VN30F2M trừ VN30F1M, {} điểm gần nhất",
  "Values of the basis": "Giá trị của basis",
  "Values of the calendar spread": "Giá trị của calendar spread",
  "VN30 is not downloaded": "VN30 chưa được tải",
  "VN30F2M is not downloaded": "VN30F2M chưa được tải",
  "The basis needs the VN30 dataset. The other charts still draw. Download it, then reload.":
    "Basis cần dataset VN30. Các biểu đồ khác vẫn được vẽ. Hãy tải nó rồi tải lại trang.",
  "The calendar spread needs the VN30F2M dataset. The other charts still draw. Download it, then reload.":
    "Calendar spread cần dataset VN30F2M. Các biểu đồ khác vẫn được vẽ. Hãy tải nó rồi tải lại trang.",
  "No DNSE account is connected, so there are no positions or orders to show.":
    "Chưa kết nối tài khoản DNSE, nên không có vị thế hay lệnh để hiển thị.",
  "No account": "Chưa có tài khoản",
  "Buy ↑": "Mua ↑",
  "Sell ↓": "Bán ↓",

  // dnse-order-intent: the sketch of the held card
  "Design sketch for a decision. Not built, on hold. Nothing is sent.": "Bản phác thảo để ra quyết định. Chưa xây, đang tạm dừng. Không có gì được gửi đi.",
  "Send an order to SANDBOX": "Gửi lệnh tới SANDBOX",
  "Send an order to LIVE": "Gửi lệnh tới LIVE",
  "Send to SANDBOX": "Gửi tới SANDBOX",
  "Send to LIVE": "Gửi tới LIVE",
  "Sent to SANDBOX": "Đã gửi tới SANDBOX",
  "The core accepted the order and wrote it to its journal: {}. The fill will show in the account tab.":
    "Lõi đã chấp nhận lệnh và ghi vào nhật ký: {}. Lệnh khớp sẽ hiện ở tab tài khoản.",
  "LIVE account: this order is real": "Tài khoản LIVE: lệnh này là lệnh thật",
  "LIVE and the symbol, with a space between": "LIVE và mã, cách nhau một dấu cách",
  "Type {} to confirm": "Gõ {} để xác nhận",
  "Type {} to turn the button on": "Gõ {} để bật nút",
  "vth shows this window, not the plugin. The order goes only after you press the button.":
    "vth hiện cửa sổ này, không phải plugin. Lệnh chỉ được gửi sau khi bạn bấm nút.",
  "vth shows this window, not the plugin. The order goes only after you type the confirmation and press the button.":
    "vth hiện cửa sổ này, không phải plugin. Lệnh chỉ được gửi sau khi bạn gõ xác nhận và bấm nút.",
  "Checked by the core": "Được lõi kiểm tra",
  "Within limits": "Trong giới hạn",
  "Refused: above {n} contracts per order": "Bị từ chối: vượt {} hợp đồng mỗi lệnh",
  "The order is above a limit of the core, so it cannot be sent": "Lệnh vượt giới hạn của lõi, nên không thể gửi",
  "Risk limits": "Giới hạn rủi ro",
  Rate: "Tốc độ",
  "{n} of {n} orders this minute": "{} trên {} lệnh trong phút này",
  "{n} of {n} orders this minute: the next can go in {n} s": "{} trên {} lệnh trong phút này: lệnh kế tiếp gửi được sau {} giây",
  "Kill switch": "Công tắc dừng khẩn cấp",
  "On: no order goes out": "Bật: không có lệnh nào được gửi đi",
  "Order not shown": "Lệnh không được hiện",
  "{} posted an order intent, but its manifest has no broker.order permission. The host shows nothing and sends nothing. The person never saw this order.":
    "{} đã gửi một ý định đặt lệnh, nhưng manifest của nó không có quyền broker.order. Host không hiện gì và không gửi gì. Người dùng không hề thấy lệnh này.",
};
