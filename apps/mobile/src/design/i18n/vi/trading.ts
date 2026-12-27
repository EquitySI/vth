// Accounts, account detail, order ticket, paper, book backtest and the live trading views. Order, refusal, halt
// and confirmation texts are money text: they say exactly what the English says.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Where an order's value came from, as the screens write it. */
const SOURCES = [
  ["limit price", "giá giới hạn"],
  ["best bid", "bid tốt nhất"],
  ["best ask", "ask tốt nhất"],
  ["reference price", "giá tham chiếu"],
] as const;

const words: Record<string, string> = {};

// A date with an English month inside a sentence: "8 Dec 07:00".
MONTHS.forEach((month, index) => {
  const number = String(index + 1).padStart(2, "0");
  words[`@{n} from {n} ${month} {}`] = `@{} từ {}/${number} {}`;
  words[`{}@{n} from {n} ${month} {}`] = `{}@{} từ {}/${number} {}`;
  words[`Unassigned from {n} ${month} {}`] = `Gỡ phiên bản từ {}/${number} {}`;
  words[`Runs since {n} ${month} {n}.`] = `Chạy từ {}/${number}/{}.`;
  words[`{n} ${month} {n} {} ICT / {} UTC`] = `{}/${number}/{} {} ICT / {} UTC`;
});

// A session's bars: "live:binance, 1d bars". Only a bar length, never a count of bars.
for (const unit of ["m", "h", "d"]) {
  words[`{}, {n}${unit} bars`] = `{}, bar {}${unit}`;
  words[`{} on {}, {n}${unit} bars`] = `{} trên {}, bar {}${unit}`;
  words[`Strategy {} on {}, {n}${unit} bars`] = `Chiến lược {} trên {}, bar {}${unit}`;
}

// The last order of an account: "Buy BTCUSDT, 3 min ago".
for (const [side, vi] of [["Buy", "Mua"], ["Sell", "Bán"]] as const) {
  words[`${side} {}, just now`] = `${vi} {}, vừa xong`;
  for (const [ago, said] of [["min ago", "phút trước"], ["h ago", "giờ trước"], ["days ago", "ngày trước"]] as const) {
    words[`${side} {}, {n} ${ago}`] = `${vi} {}, {} ${said}`;
  }
}

// The audit row of the order ticket and the valuation of its dry run.
for (const [source, vi] of SOURCES) {
  words[`the ${source}`] = vi;
  words[`{n} {}, at the ${source}`] = `{} {}, theo ${vi}`;
  words[`{n} {} from the ${source}`] = `{} {} theo ${vi}`;
  for (const [sent, said] of [["sent", "đã gửi"], ["nothing sent", "không gửi gì"]] as const) {
    words[`Submit, ${sent}, value {n} {} at the ${source}, {} UTC`] = `Gửi lệnh, ${said}, giá trị {} {} theo ${vi}, {} UTC`;
  }
}
for (const [action, viAction] of [["Submit", "Gửi lệnh"], ["Cancel", "Hủy"]] as const) {
  for (const [sent, said] of [["sent", "đã gửi"], ["nothing sent", "không gửi gì"]] as const) {
    words[`${action}, ${sent}, {} UTC`] = `${viAction}, ${said}, {} UTC`;
  }
}

// Halt: how many orders stay open, and on which money.
const MONEY = [
  ["This is a live account: real money.", "Đây là tài khoản Live: tiền thật."],
  ["This is a sandbox account: test money.", "Đây là tài khoản Sandbox: tiền thử."],
] as const;
for (const [money, viMoney] of MONEY) {
  words[money] = viMoney;
  words[`{n} open order stay on the book. Cancelling them at the PC still works. ${money}`] =
    `{} lệnh đang mở vẫn nằm trên sổ lệnh. Vẫn hủy được chúng tại PC. ${viMoney}`;
  words[`{n} open orders stay on the book. Cancelling them at the PC still works. ${money}`] =
    `{} lệnh đang mở vẫn nằm trên sổ lệnh. Vẫn hủy được chúng tại PC. ${viMoney}`;
  words[`Orders already open stay on the book. Cancelling them at the PC still works. ${money}`] =
    `Lệnh đang mở vẫn nằm trên sổ lệnh. Vẫn hủy được chúng tại PC. ${viMoney.replace("Live", "live").replace("Sandbox", "sandbox")}`;
  words[`${money} Limits: {}.`] = `${viMoney} Hạn mức: {}.`;
}

// The halt sheet of Live when the PC does not answer.
for (const [state, vi] of [["It may still be trading.", "Tài khoản có thể vẫn đang giao dịch."], ["It is not halted.", "Tài khoản chưa bị Halt."]] as const) {
  words[`The PC did not answer. Is vth running on the PC? Start it with vth serve, then try again. ${state} If it keeps failing, halt it at the PC.`] =
    `${state === "It may still be trading." ? "PC không phản hồi." : "PC không trả lời."} vth có đang chạy trên PC không? Khởi động bằng vth serve rồi thử lại. ${vi} Nếu vẫn lỗi, hãy Halt tại PC.`;
}

// Who sent a control of a paper session.
for (const [by, vi] of [["cli", "cli"], ["web", "web"], ["phone", "điện thoại"]] as const) {
  words[`by ${by}`] = `bởi ${vi}`;
  words[`flatten false, by ${by}`] = `không đóng vị thế, bởi ${vi}`;
  words[`flatten true, by ${by}`] = `đóng vị thế, bởi ${vi}`;
}

// with "the" or "a" never fills a hole.
const FAILED_FIRST = [
  ["the quantity must be a number above 0", "khối lượng phải là số lớn hơn 0", "order"],
  ["a limit order needs a limit price above 0", "lệnh giới hạn cần giá giới hạn lớn hơn 0", "order"],
  ["trading is not enabled: a real order is refused", "chưa bật giao dịch: lệnh thật bị từ chối", "limits"],
  ["the account has no caps currency, so it sends nothing real", "tài khoản chưa có tiền tệ cho hạn mức nên không gửi lệnh thật nào", "limits"],
  ["the order cannot be valued: fix the quantity and the price above", "không định giá được lệnh: hãy sửa khối lượng và giá ở trên", "limits"],
  ["the order cannot be valued without a symbol", "không định giá được lệnh khi chưa có symbol", "limits"],
  ["the account has no max_order_value, so it sends nothing real", "tài khoản chưa có max_order_value nên không gửi lệnh thật nào", "limits"],
] as const;
const CHANGE_ORDER = "Hãy sửa lệnh rồi chạy thử lại. Không có gì được gửi.";
const CHANGE_LIMITS = "Hãy sửa lệnh hoặc hạn mức của tài khoản tại PC, rồi chạy thử lại. Không có gì được gửi.";
for (const [reason, vi, kind] of FAILED_FIRST) {
  words[reason] = vi;
  const [en, said] =
    kind === "order"
      ? ["Change the order and run the dry run again. Nothing was sent.", CHANGE_ORDER]
      : ["Change the order or the account's limits at the PC, then run the dry run again. Nothing was sent.", CHANGE_LIMITS];
  words[`${reason}. ${en} (${reason})`] = `${vi.charAt(0).toUpperCase()}${vi.slice(1)}. ${said} (${vi})`;
}

export const trading: Readonly<Record<string, string>> = {
  ...words,

  // accounts: titles, groups, venues
  "Venue": "Sàn",
  "Connector": "Connector",
  "Vietnam": "Việt Nam",
  "United States": "Mỹ",
  "global": "toàn cầu",
  "many markets": "nhiều thị trường",
  "Loading stock brokers venue {n}": "Đang tải công ty chứng khoán {}",
  "Loading crypto exchanges venue {n}": "Đang tải sàn crypto {}",
  "{n} venue": "{} sàn",
  "{n} venues": "{} sàn",

  // accounts: state, mode, status
  "Connected": "Đã kết nối",
  "Trading enabled": "Đã bật giao dịch",
  "Halted": "Đã Halt",
  "Needs sign-in": "Cần đăng nhập",
  "{}, Live, real money": "{}, Live, tiền thật",
  "{}, Sandbox, test money": "{}, Sandbox, tiền thử",
  "sends orders": "được gửi lệnh",
  "send orders": "được gửi lệnh",
  "{} is now Halted": "{} hiện đã Halt",
  "{} is now Trading enabled": "{} hiện đã bật giao dịch",
  "{} is now Ready": "{} hiện đã sẵn sàng",
  "{} is now Needs sign-in": "{} hiện cần đăng nhập",

  // accounts: cards and loading
  "The accounts did not load": "Không tải được danh sách tài khoản",
  "The accounts could not be refreshed": "Không làm mới được danh sách tài khoản",
  "The PC did not answer in time.": "PC không trả lời kịp.",
  "The PC did not answer.": "PC không trả lời.",
  "Details": "Chi tiết",
  "Show {n} account": "Xem {} tài khoản",
  "Show {n} accounts": "Xem {} tài khoản",
  "Install the connector package at the PC's terminal": "Cài gói connector tại terminal của PC",

  // add account
  "{}. Fix the fields marked below and try again.": "{}. Sửa các ô được đánh dấu bên dưới rồi thử lại.",
  "connector not found": "không tìm thấy connector",
  "Letters, digits, - and _. The account's key is {}.": "Chữ cái, chữ số, - và _. Key của tài khoản là {}.",
  "Loading the fields of {}": "Đang tải các ô của {}",
  "About the secrets": "Về các secret",
  "Secrets are stored encrypted on the PC and are never shown again.": "Secret được mã hóa khi lưu trên PC và không bao giờ hiện lại.",
  "Choose a connector. Its group says whether the account uses test money or real money.": "Chọn một connector. Nhóm của nó cho biết tài khoản dùng tiền thử hay tiền thật.",
  "Use letters, digits, - and _, up to 64, starting with a letter or a digit.": "Dùng chữ cái, chữ số, - và _, tối đa 64 ký tự, bắt đầu bằng chữ cái hoặc chữ số.",
  "{} is required.": "Cần nhập {}.",
  "{} is required": "cần nhập {}",
  "{} is not valid.": "{} không hợp lệ.",
  "{} is not valid. {}": "{} không hợp lệ. {}",
  "{} does not match {}": "{} không khớp mẫu {}",
  "connector {} is not known; choose one from the list": "không biết connector {}; hãy chọn một cái trong danh sách",
  "account names use letters, digits, - and _, up to 64, and start with a letter or digit": "tên tài khoản dùng chữ cái, chữ số, - và _, tối đa 64 ký tự, bắt đầu bằng chữ cái hoặc chữ số",
  "{} was refused by the venue: the key is not valid for this environment": "sàn từ chối {}: key không hợp lệ cho môi trường này",
  "Client id": "Client id",
  "A number no other program uses on this gateway.": "Một số mà không chương trình nào khác dùng trên gateway này.",
  "vth never sees your IBKR user name, password or second factor: log in to the gateway on this PC, where it stays.": "vth không bao giờ thấy tên đăng nhập, mật khẩu hay mã xác thực lớp hai IBKR của bạn: hãy đăng nhập gateway trên PC này, thông tin ở lại đó.",
  "A demo key works only with the demo marker, which vth sends for you.": "Key demo chỉ dùng được kèm dấu demo, vth tự gửi giúp bạn.",

  // limits
  "No limits set": "Chưa đặt hạn mức",
  "Order {n} {}, Day {n} {}, {n} orders": "Mỗi lệnh {} {}, mỗi ngày {} {}, {} lệnh",
  "Order {n} {}, Day {n} {}, {n} order": "Mỗi lệnh {} {}, mỗi ngày {} {}, {} lệnh",
  "Order {n} {}, Day {n} {}": "Mỗi lệnh {} {}, mỗi ngày {} {}",
  "Order {n} {}, Day {n} orders": "Mỗi lệnh {} {}, mỗi ngày {} lệnh",
  "Order {n} {}, Day {n} order": "Mỗi lệnh {} {}, mỗi ngày {} lệnh",
  "Order {n} {}, No daily limit": "Mỗi lệnh {} {}, không có hạn mức ngày",
  "No order limit, Day {n} {}, {n} orders": "Không có hạn mức mỗi lệnh, mỗi ngày {} {}, {} lệnh",
  "No order limit, Day {n} {}, {n} order": "Không có hạn mức mỗi lệnh, mỗi ngày {} {}, {} lệnh",
  "No order limit, Day {n} {}": "Không có hạn mức mỗi lệnh, mỗi ngày {} {}",
  "No order limit, Day {n} orders": "Không có hạn mức mỗi lệnh, mỗi ngày {} lệnh",
  "No order limit, Day {n} order": "Không có hạn mức mỗi lệnh, mỗi ngày {} lệnh",
  // ... of an account whose limits name no currency
  "Order {n}, Day {n}, {n} orders": "Mỗi lệnh {}, mỗi ngày {}, {} lệnh",
  "Order {n}, Day {n}, {n} order": "Mỗi lệnh {}, mỗi ngày {}, {} lệnh",
  "Order {n}, Day {n}": "Mỗi lệnh {}, mỗi ngày {}",
  "Order {n}, Day {n} orders": "Mỗi lệnh {}, mỗi ngày {} lệnh",
  "Order {n}, Day {n} order": "Mỗi lệnh {}, mỗi ngày {} lệnh",
  "Order {n}, No daily limit": "Mỗi lệnh {}, không có hạn mức ngày",
  "No order limit, Day {n}, {n} orders": "Không có hạn mức mỗi lệnh, mỗi ngày {}, {} lệnh",
  "No order limit, Day {n}, {n} order": "Không có hạn mức mỗi lệnh, mỗi ngày {}, {} lệnh",
  "No order limit, Day {n}": "Không có hạn mức mỗi lệnh, mỗi ngày {}",

  // account detail
  "Mode": "Chế độ",
  "Signed in": "Đăng nhập lúc",
  "Status changed": "Đổi trạng thái lúc",
  "Strategy": "Chiến lược",
  "Balances and positions": "Số dư và vị thế",
  "Balances, orders and fills": "Số dư, lệnh và khớp lệnh",
  "Cash": "Tiền mặt",
  "Cash only": "Chỉ có tiền mặt",
  "Buying power": "Sức mua",
  "For new orders": "Cho lệnh mới",
  "{n} in {n} position": "{} trong {} vị thế",
  "{n} in {n} positions": "{} trong {} vị thế",
  "Positions": "Vị thế",
  "Positions ({n})": "Vị thế ({})",
  "{n} position": "{} vị thế",
  "{n} positions": "{} vị thế",
  "Average price": "Giá trung bình",
  "Market price": "Giá thị trường",
  "Value ({})": "Giá trị ({})",
  "Open orders": "Lệnh đang mở",
  "{n} open order": "{} lệnh đang mở",
  "{n} open orders": "{} lệnh đang mở",
  "Filled of quantity": "Đã khớp / khối lượng",
  "Limit": "Giới hạn",
  "Market": "Thị trường",
  "Limit price": "Giá giới hạn",
  "Partly filled": "Khớp một phần",
  "Cancelling": "Đang hủy",
  "Filled": "Đã khớp",
  "Canceled": "Đã hủy",
  "Client order id": "Client order id",
  "Time (UTC)": "Giờ (UTC)",
  "Buy": "Mua",
  "Sell": "Bán",
  "Newest {n} fill": "{} lệnh khớp mới nhất",
  "Newest {n} fills": "{} lệnh khớp mới nhất",
  "No open positions. The account holds cash only.": "Không có vị thế mở. Tài khoản chỉ giữ tiền mặt.",
  "No open orders. Nothing is waiting on the book.": "Không có lệnh đang mở. Không có gì đang chờ trên sổ lệnh.",
  "No fills yet. Orders that fill on the venue appear here.": "Chưa có khớp lệnh. Lệnh khớp trên sàn sẽ hiện ở đây.",
  "Sign in on the PC": "Đăng nhập trên PC",
  "{} has no session, so its balances, open orders and fills cannot be read. Sign in at the PC; the keys are typed there and never pass through this page.": "{} chưa có phiên đăng nhập nên không đọc được số dư, lệnh đang mở và khớp lệnh. Đăng nhập tại PC; key được gõ ở đó và không bao giờ đi qua trang này.",
  "Buy order on {} filled at {n}": "Lệnh mua {} đã khớp tại {}",
  "Sell order on {} filled at {n}": "Lệnh bán {} đã khớp tại {}",
  "{n} {} filled. The order left the open orders, and the balances and the drift were updated.": "Đã khớp {} {}. Lệnh đã rời danh sách lệnh đang mở; số dư và độ lệch đã được cập nhật.",
  "As of {} UTC": "Tính đến {} UTC",
  "Updated {} UTC": "Cập nhật lúc {} UTC",
  "Account read at {} UTC": "Đọc tài khoản lúc {} UTC",

  // account detail: blocks
  "Loading the account": "Đang tải tài khoản",
  "Loading the balances and positions": "Đang tải số dư và vị thế",
  "Loading the open orders": "Đang tải lệnh đang mở",
  "Loading the fills": "Đang tải khớp lệnh",
  "Loading the doctor's checks": "Đang tải các mục chẩn đoán",
  "Loading the drift": "Đang tải độ lệch",
  "Loading the version history": "Đang tải lịch sử phiên bản",
  "The balances and positions did not load": "Không tải được số dư và vị thế",
  "The open orders did not load": "Không tải được lệnh đang mở",
  "The fills did not load": "Không tải được khớp lệnh",
  "The doctor's checks did not load": "Không tải được các mục chẩn đoán",
  "The drift did not load": "Không tải được độ lệch",
  "The version history did not load": "Không tải được lịch sử phiên bản",
  "The balances and positions could not be refreshed": "Không làm mới được số dư và vị thế",
  "The open orders could not be refreshed": "Không làm mới được lệnh đang mở",
  "The fills could not be refreshed": "Không làm mới được khớp lệnh",
  "The doctor's checks could not be refreshed": "Không làm mới được các mục chẩn đoán",
  "The drift could not be refreshed": "Không làm mới được độ lệch",
  "The version history could not be refreshed": "Không làm mới được lịch sử phiên bản",
  "The account did not load": "Không tải được tài khoản",
  "The account did not answer.": "Tài khoản không trả lời.",
  "The account could not be refreshed": "Không làm mới được tài khoản",

  // doctor and drift
  "Doctor": "Chẩn đoán",
  "All passed": "Đạt hết",
  "Passed": "Đạt",
  "{n} failed": "{} lỗi",
  "Sign-in session": "Phiên đăng nhập",
  "Clock": "Đồng hồ",
  "Halt file": "File Halt",
  "Venue connection": "Kết nối với sàn",
  "offset {n} s from the venue": "lệch {} giây so với sàn",
  "order {n} {}, {n} orders and {n} {} a day": "mỗi lệnh {} {}, mỗi ngày {} lệnh và {} {}",
  "no halt file": "không có file Halt",
  "Drift": "Độ lệch",
  "Within range": "Trong ngưỡng",
  "Drifting": "Đang lệch",
  "Not computed": "Chưa tính",
  "Weighted drift": "Độ lệch theo tỷ trọng",
  "Fill rate": "Tỷ lệ khớp",
  "{n} of {n} orders sent": "Đã gửi {}/{} lệnh",
  "No drift report yet for this account. It appears once the account has sent orders.": "Tài khoản này chưa có báo cáo độ lệch. Báo cáo hiện ra khi tài khoản đã gửi lệnh.",
  "Shown as - because: {}": "Hiện là - vì: {}",

  // halt and resume
  "Halt account": "Halt tài khoản",
  "Halting...": "Đang Halt...",
  "Resume": "Tiếp tục",
  "Resume {}?": "Cho {} tiếp tục?",
  "{} was not halted": "Chưa Halt được {}",
  "{} cannot be halted: it is already halted": "không Halt được {}: nó đã bị Halt rồi",
  "New orders on this account are refused until someone resumes it on the PC.": "Lệnh mới của tài khoản này bị từ chối cho đến khi có người cho tiếp tục trên PC.",
  "New orders on it are refused until someone resumes it on the PC.": "Lệnh mới của tài khoản đó bị từ chối cho đến khi có người cho tiếp tục trên PC.",
  "Its version {} is stopped with it.": "Phiên bản {} của nó cũng dừng theo.",
  "Orders that were already open stay on the book. Cancelling them at the PC still works.": "Các lệnh đã mở từ trước vẫn nằm trên sổ lệnh. Vẫn hủy được chúng tại PC.",
  "To resume it, open Accounts at the PC, choose {} and press Resume.": "Để cho tiếp tục, mở Tài khoản tại PC, chọn {} và bấm Tiếp tục.",
  "Halt stops new orders from this live account, which trades real money, until someone resumes it on the PC.": "Halt dừng lệnh mới của tài khoản Live này, tài khoản giao dịch bằng tiền thật, cho đến khi có người cho tiếp tục trên PC.",
  "Halt stops new orders from this sandbox account, which trades test money, until someone resumes it on the PC.": "Halt dừng lệnh mới của tài khoản Sandbox này, tài khoản giao dịch bằng tiền thử, cho đến khi có người cho tiếp tục trên PC.",
  "Halt stops new orders from this live account, which trades real money, until someone resumes it on the PC. It stops its version {} too.": "Halt dừng lệnh mới của tài khoản Live này, tài khoản giao dịch bằng tiền thật, cho đến khi có người cho tiếp tục trên PC. Phiên bản {} của nó cũng bị dừng.",
  "Halt stops new orders from this sandbox account, which trades test money, until someone resumes it on the PC. It stops its version {} too.": "Halt dừng lệnh mới của tài khoản Sandbox này, tài khoản giao dịch bằng tiền thử, cho đến khi có người cho tiếp tục trên PC. Phiên bản {} của nó cũng bị dừng.",
  "It has no session, so it sends no orders now. A halt still holds after the next sign-in.": "Tài khoản chưa có phiên đăng nhập nên hiện không gửi lệnh nào. Halt vẫn còn hiệu lực sau lần đăng nhập tới.",
  "Resuming, enabling trading and changing the limits are done at the PC.": "Cho tiếp tục, bật giao dịch và đổi hạn mức đều làm tại PC.",
  "New orders stop until someone resumes it on the PC.": "Lệnh mới bị dừng cho đến khi có người tiếp tục tài khoản trên PC.",
  "Open {} in the PC app to switch, roll back or unassign its version. Halt works from here.": "Mở {} trong app PC để đổi, quay về hoặc gỡ phiên bản của nó. Halt vẫn làm được từ đây.",

  // the version an account runs
  "No strategy": "Chưa có chiến lược",
  "No version": "Không có phiên bản",
  "Refit due": "Đến hạn refit",
  "{}, Refit due": "{}, đến hạn refit",
  "{}, Refit due, {}": "{}, đến hạn refit, {}",
  "Unassigned": "Đã gỡ phiên bản",
  "open the strategy": "mở chiến lược",
  "Members and weights": "Thành viên và tỷ trọng",
  "The account runs no version. Take one with Switch version; a single alpha is a strategy of one member.": "Tài khoản không chạy phiên bản nào. Chọn một bản ở Đổi phiên bản; một alpha đơn là chiến lược một thành viên.",
  "The members did not load": "Không tải được thành viên",
  "Loading the members": "Đang tải thành viên",
  "The strategies did not load": "Không tải được chiến lược",
  "Sign in on the PC before a switch: its preview reads the account's positions and orders.": "Đăng nhập trên PC trước khi đổi: bản xem trước đọc vị thế và lệnh của tài khoản.",
  "Each shows its gates and orders first; nothing changes until you confirm.": "Mỗi thao tác hiện gate và lệnh trước; không có gì thay đổi cho đến khi bạn xác nhận.",
  "Roll back is off while a change waits for its bar. Each shows its gates and orders first; nothing changes until you confirm.": "Không quay về được khi còn một thay đổi đang chờ đến bar. Mỗi thao tác hiện gate và lệnh trước; không có gì thay đổi cho đến khi bạn xác nhận.",
  "Roll back returns to {}. Each shows its gates and orders first; nothing changes until you confirm.": "Quay về bản trước sẽ trở lại {}. Mỗi thao tác hiện gate và lệnh trước; không có gì thay đổi cho đến khi bạn xác nhận.",
  "No earlier version to roll back to. Each shows its gates and orders first; nothing changes until you confirm.": "Không có phiên bản trước để quay về. Mỗi thao tác hiện điều kiện và lệnh trước; chưa gì đổi cho đến khi bạn xác nhận.",
  "Halted: the version is stopped with the account.": "Đã Halt: phiên bản dừng cùng tài khoản.",
  "Version history": "Lịch sử phiên bản",
  "Version history, newest first": "Lịch sử phiên bản, mới nhất trước",
  "Change": "Thay đổi",
  "Confirmed (UTC)": "Xác nhận lúc (UTC)",

  // order ticket: form
  "Order ticket": "Phiếu lệnh",
  "Order ticket of": "Phiếu lệnh của",
  "Side": "Chiều",
  "Order type": "Loại lệnh",
  "{} against {}": "{} đổi {}",
  "Tick {n}. Smallest value {n} {}.": "Tick {}. Giá trị nhỏ nhất {} {}.",
  "A market order has no limit price. It is valued at the best ask to buy, the best bid to sell.": "Lệnh thị trường không có giá giới hạn. Lệnh mua được định giá theo ask tốt nhất, lệnh bán theo bid tốt nhất.",
  "Use digits and a point, like {n}": "Dùng chữ số và dấu chấm, ví dụ {}",
  "Loading the order ticket": "Đang tải phiếu lệnh",

  // order ticket: why Submit is off
  "The account has no session, so Submit is off. Sign in at the PC first.": "Tài khoản chưa có phiên đăng nhập nên nút Gửi lệnh bị tắt. Trước hết hãy đăng nhập tại PC.",
  "The dry run is running.": "Đang chạy thử.",
  "The dry run did not pass, so nothing would be sent. Fix what is marked Failed, then run it again.": "Chạy thử không đạt nên sẽ không gửi gì. Sửa mục được đánh dấu Lỗi rồi chạy thử lại.",

  // order ticket: dry run
  "Problems with the order": "Vấn đề của lệnh",
  "It did not pass, so nothing would be sent. Fix what is marked Failed, then run it again.": "Không đạt nên sẽ không gửi gì. Sửa mục được đánh dấu Lỗi rồi chạy thử lại.",
  "Not run yet. A dry run sends nothing. It checks the order against the instrument's limits and the account's caps, and values it at the venue's price. Submit stays off until it passes.": "Chưa chạy. Chạy thử không gửi gì. Nó kiểm tra lệnh theo giới hạn của mã và hạn mức của tài khoản, và định giá theo giá của sàn. Nút Gửi lệnh vẫn tắt cho đến khi đạt.",
  "The account has no session, so there is nothing to check: it takes no order. Sign in at the PC first.": "Tài khoản chưa có phiên đăng nhập nên không có gì để kiểm tra: nó không nhận lệnh nào. Trước hết hãy đăng nhập tại PC.",
  "Audit: a dry run row was written to {}, with sent: no.": "Audit: đã ghi một dòng chạy thử vào {}, với sent: no.",
  "Order value": "Giá trị lệnh",
  "Orders today": "Số lệnh hôm nay",

  // order ticket: notices
  "Orders sent from this ticket are real orders on {}. Submit asks you to confirm before anything is sent.": "Lệnh gửi từ phiếu này là lệnh thật trên {}. Bấm Gửi lệnh sẽ hỏi bạn xác nhận trước khi gửi bất cứ gì.",
  "Orders sent from this ticket go to the test environment of {}. No real money moves. Submit asks you to confirm before anything is sent.": "Lệnh gửi từ phiếu này đi vào môi trường thử của {}. Không có tiền thật nào di chuyển. Bấm Gửi lệnh sẽ hỏi bạn xác nhận trước khi gửi bất cứ gì.",
  "{} has no session: this ticket sends nothing": "{} chưa có phiên đăng nhập: phiếu này không gửi gì",
  "New orders are refused until someone resumes it at the PC (Accounts, {}, Resume). The form is off, and so is the dry run. You can still cancel an open order below.": "Lệnh mới bị từ chối cho đến khi có người cho tiếp tục tại PC (Tài khoản, {}, Tiếp tục). Biểu mẫu và chạy thử đều bị tắt. Bạn vẫn hủy được lệnh đang mở ở bên dưới.",
  "It was halted from another device while the ticket was open. New orders are refused until someone resumes it at the PC (Accounts, {}, Resume). The form is off, and so is the dry run. You can still cancel an open order below.": "Tài khoản đã bị Halt từ thiết bị khác trong lúc phiếu đang mở. Lệnh mới bị từ chối cho đến khi có người cho tiếp tục tại PC (Tài khoản, {}, Tiếp tục). Biểu mẫu và chạy thử đều bị tắt. Bạn vẫn hủy được lệnh đang mở ở bên dưới.",
  "Sign in at the PC with vth connectors auth {}. The keys are typed there and never pass through this page. Until then the form and the dry run are off.": "Đăng nhập tại PC bằng vth connectors auth {}. Key được gõ ở đó và không bao giờ đi qua trang này. Trước đó biểu mẫu và chạy thử đều bị tắt.",
  "You can run the dry run, but a real order is refused until trading is enabled at the PC with its limits: vth connectors enable {} --live --max-order-value N --caps-currency {}.": "Bạn chạy thử được, nhưng lệnh thật bị từ chối cho đến khi bật giao dịch tại PC kèm hạn mức: vth connectors enable {} --live --max-order-value N --caps-currency {}.",
  "The account did not load, so the ticket is off": "Không tải được tài khoản nên phiếu bị tắt",
  "{} Nothing was sent.": "{} Không có gì được gửi.",
  "The account has no session, so its open orders cannot be read. Sign in at the PC first.": "Tài khoản chưa có phiên đăng nhập nên không đọc được lệnh đang mở. Trước hết hãy đăng nhập tại PC.",
  "Orders are entered at the PC, where the account's keys and limits are. The app shows an account's orders and fills and can halt it, but it sends and cancels nothing.": "Lệnh được nhập tại PC, nơi giữ key và hạn mức của tài khoản. App hiện lệnh và khớp lệnh của tài khoản và Halt được nó, nhưng không gửi và không hủy lệnh nào.",

  // order ticket: confirm, send and result
  "This sends the order to the venue now and it trades real money. An open order can be cancelled; a filled order cannot be undone. The service checks every limit again before it sends.": "Lệnh được gửi lên sàn ngay và giao dịch bằng tiền thật. Lệnh đang mở thì hủy được; lệnh đã khớp thì không hoàn tác được. Dịch vụ kiểm tra lại mọi hạn mức trước khi gửi.",
  "The service checks every limit again, writes its audit row and then sends. Do not send it twice: the same id never sends two orders.": "Dịch vụ kiểm tra lại mọi hạn mức, ghi dòng audit rồi mới gửi. Đừng gửi hai lần: cùng một id không bao giờ gửi hai lệnh.",
  "The venue already has this order under the same id, so the service answered from its audit and sent nothing again. There is one order, not two.": "Sàn đã có lệnh này với cùng id, nên dịch vụ trả lời từ audit của nó và không gửi lại gì. Chỉ có một lệnh, không phải hai.",
  "Venue order id": "Id lệnh trên sàn",
  "Order cancelled": "Đã hủy lệnh",
  "Buy {n} {} at {n} {}": "Mua {} {} tại {} {}",
  "Sell {n} {} at {n} {}": "Bán {} {} tại {} {}",

  // refusals
  "the halt file is present": "có file Halt",
  "{} has no session. Sign in at the PC with vth connectors auth {}, then send the order again. Nothing was sent.": "{} chưa có phiên đăng nhập. Đăng nhập tại PC bằng vth connectors auth {}, rồi gửi lại lệnh. Không có gì được gửi.",
  "{} has no session. Sign in at the PC with vth connectors auth {}. Nothing was sent.": "{} chưa có phiên đăng nhập. Đăng nhập tại PC bằng vth connectors auth {}. Không có gì được gửi.",
  "{}. Change the order and run the dry run again. Nothing was sent.": "{}. Hãy sửa lệnh rồi chạy thử lại. Không có gì được gửi.",
  "{}. Change the order and run the dry run again. Nothing was sent. ({})": "{}. Hãy sửa lệnh rồi chạy thử lại. Không có gì được gửi. ({})",
  "{}. Change the order or the account's limits at the PC, then run the dry run again. Nothing was sent.": "{}. Hãy sửa lệnh hoặc hạn mức của tài khoản tại PC, rồi chạy thử lại. Không có gì được gửi.",
  "{}. Change the order or the account's limits at the PC, then run the dry run again. Nothing was sent. ({})": "{}. Hãy sửa lệnh hoặc hạn mức của tài khoản tại PC, rồi chạy thử lại. Không có gì được gửi. ({})",
  "Order value {n} {} would take today's total to {n} {}, above {} {n} {}: another process sent {n} {} since the dry run. Nothing was sent.": "Giá trị lệnh {} {} sẽ đưa tổng hôm nay lên {} {}, vượt {} {} {}: tiến trình khác đã gửi {} {} kể từ lần chạy thử. Không có gì được gửi.",
  "Order value {n} {} would take today's total to {n} {}, above {} {n} {}: another process sent {n} {} since the dry run. Nothing was sent. ({})": "Giá trị lệnh {} {} sẽ đưa tổng hôm nay lên {} {}, vượt {} {} {}: tiến trình khác đã gửi {} {} kể từ lần chạy thử. Không có gì được gửi. ({})",
  "Order value {n} {} is above {} {n} {}. Nothing was sent.": "Giá trị lệnh {} {} vượt {} {} {}. Không có gì được gửi.",
  "The id {} was used for a different order. Nothing was sent. The ticket makes a new id for the next order. (the same id with different content)": "Id {} đã được dùng cho một lệnh khác. Không có gì được gửi. Phiếu sẽ tạo id mới cho lệnh tiếp theo. (cùng id nhưng nội dung khác)",
  "The venue does not know {} as an open order: it may have filled or been cancelled already. Check Open orders and Fills of {}, then try again. Nothing was cancelled.": "Sàn không thấy {} là lệnh đang mở: có thể nó đã khớp hoặc đã bị hủy. Kiểm tra Lệnh đang mở và Lệnh khớp của {}, rồi thử lại. Không có gì bị hủy.",

  // paper
  "Paused": "Đã tạm dừng",
  "Stopped": "Đã dừng",
  "Stop and flatten": "Dừng và đóng vị thế",
  "Session": "Phiên",
  "Loading the paper session": "Đang tải phiên paper",
  "Loading the equity chart": "Đang tải biểu đồ vốn",
  "Loading the positions": "Đang tải vị thế",
  "Loading the decisions": "Đang tải quyết định",
  "Start one from Alpha Studio or with vth paper start. Its equity, positions and fills appear here.": "Bắt đầu một phiên từ Alpha Studio hoặc bằng vth paper start. Vốn, vị thế và khớp lệnh của phiên hiện ở đây.",
  "Start one at the PC with vth paper start. Watching and stopping it works from here.": "Bắt đầu một phiên tại PC bằng vth paper start. Từ đây vẫn theo dõi và dừng được.",
  "Stop and flatten paper session {} ({})?": "Dừng và đóng vị thế phiên paper {} ({})?",
  "It places no orders from its next bar. Its positions stay open and are marked on each bar. You can resume it at any time.": "Từ bar kế tiếp phiên không đặt lệnh nào. Vị thế vẫn mở và được định giá ở mỗi bar. Bạn có thể cho tiếp tục bất cứ lúc nào.",
  "It starts placing orders again from its next bar.": "Từ bar kế tiếp phiên đặt lệnh trở lại.",
  "The loop on the PC stops on its next bar. Its {n} open position stay open and are not sold. A stopped session cannot be started again.": "Vòng lặp trên PC dừng ở bar kế tiếp. {} vị thế đang mở được giữ nguyên, không bán. Phiên đã dừng không khởi động lại được.",
  "The loop on the PC stops on its next bar. Its {n} open positions stay open and are not sold. A stopped session cannot be started again.": "Vòng lặp trên PC dừng ở bar kế tiếp. {} vị thế đang mở được giữ nguyên, không bán. Phiên đã dừng không khởi động lại được.",
  "It sells all {n} open position at market on its next bar, then stops. This cannot be undone, and a stopped session cannot be started again.": "Ở bar kế tiếp, phiên bán toàn bộ {} vị thế đang mở theo giá thị trường rồi dừng. Không hoàn tác được, và phiên đã dừng không khởi động lại được.",
  "It sells all {n} open positions at market on its next bar, then stops. This cannot be undone, and a stopped session cannot be started again.": "Ở bar kế tiếp, phiên bán toàn bộ {} vị thế đang mở theo giá thị trường rồi dừng. Không hoàn tác được, và phiên đã dừng không khởi động lại được.",
  "It holds no positions, so nothing is sold. It stops on its next bar. This cannot be undone, and a stopped session cannot be started again.": "Phiên không giữ vị thế nào nên không bán gì. Phiên dừng ở bar kế tiếp. Không hoàn tác được, và phiên đã dừng không khởi động lại được.",
  "The status could not be refreshed": "Không làm mới được trạng thái",
  "{} Showing the status from {} UTC.": "{} Đang hiện trạng thái lúc {} UTC.",
  "earlier": "trước đó",
  "The loop on the PC sells the positions at market on its next bar, then stops. All controls wait until the status changes.": "Vòng lặp trên PC bán các vị thế theo giá thị trường ở bar kế tiếp rồi dừng. Mọi nút điều khiển chờ đến khi trạng thái đổi.",
  "Positions stay open and are marked on each bar. Resume to place orders again.": "Vị thế vẫn mở và được định giá ở mỗi bar. Bấm Tiếp tục để đặt lệnh trở lại.",
  "Its positions were closed at market. Start a new one from Alpha Studio on the PC or with vth paper start.": "Các vị thế đã được đóng theo giá thị trường. Bắt đầu phiên mới từ Alpha Studio trên PC hoặc bằng vth paper start.",
  "Its positions were left open. Start a new one from Alpha Studio on the PC or with vth paper start.": "Các vị thế được để mở. Bắt đầu phiên mới từ Alpha Studio trên PC hoặc bằng vth paper start.",
  "Its positions were closed at market. Stopped at {} UTC. Start a new one from Alpha Studio on the PC or with vth paper start.": "Các vị thế đã được đóng theo giá thị trường. Dừng lúc {} UTC. Bắt đầu phiên mới từ Alpha Studio trên PC hoặc bằng vth paper start.",
  "Its positions were left open. Stopped at {} UTC. Start a new one from Alpha Studio on the PC or with vth paper start.": "Các vị thế được để mở. Dừng lúc {} UTC. Bắt đầu phiên mới từ Alpha Studio trên PC hoặc bằng vth paper start.",
  "Last bar {d} UTC": "Bar cuối {} UTC",
  "Bars": "Bar",
  "Table": "Bảng",
  "Showing {n} of {n} fills, newest first.": "Đang hiện {}/{} lệnh khớp, mới nhất trước.",
  "Showing {n} of {n} decisions, newest first.": "Đang hiện {}/{} quyết định, mới nhất trước.",
  "Events": "Sự kiện",
  "{d} UTC. {}": "{} UTC. {}",
  "limit {n}, symbol {}": "hạn mức {}, symbol {}",
  "Order": "Lệnh",
  "Time": "Thời gian",
  "Reason": "Lý do",
  "Rule": "Quy tắc",
  "Members": "Thành viên",
  "Contribution": "Đóng góp",
  "Netting, costs and limits": "Bù trừ, chi phí và hạn mức",
  "Total return": "Tổng lợi nhuận",
  "Over the session so far. Contributions are before costs; with the netting line they add up to the total return.": "Tính từ đầu phiên đến nay. Đóng góp tính trước chi phí; cộng thêm dòng bù trừ thì bằng tổng lợi nhuận.",
  "Open {}": "Mở {}",
  "Equity over the last {n} bars: from {n} to {n}, highest {n}, lowest {n}.": "Vốn qua {} bar gần nhất: từ {} đến {}, cao nhất {}, thấp nhất {}.",
  "The equity curve appears after the first bars.": "Đường vốn hiện sau vài bar đầu.",
  "Alpha and profile": "Alpha và profile",
  "Strategy version and profile": "Phiên bản chiến lược và profile",
  "Feed": "Nguồn dữ liệu",
  "Started": "Bắt đầu lúc",
  "The paper status did not load": "Không tải được trạng thái paper",
  "Win rate": "Tỷ lệ thắng",
  "Return": "Lợi nhuận",

  // book backtest
  "One base currency, one or two legs, each on its own profile and data": "Một đồng tiền gốc, một hoặc hai leg, mỗi leg có profile và dữ liệu riêng",
  "Book": "Book",
  "Check and start": "Kiểm tra và bắt đầu",
  "Check": "Kiểm tra",
  "Start": "Bắt đầu",
  "End": "Kết thúc",
  "Leg {n}": "Leg {}",
  "Legs": "Số leg",
  "Currency": "Tiền tệ",
  "Next open": "Giá mở kế tiếp",
  "Next close": "Giá đóng kế tiếp",
  "Interval": "Khung thời gian",
  "int": "int",
  "stocks": "cổ phiếu",
  "has problems": "có vấn đề",
  "{n} symbols, {}, {d} to {d}": "{} symbol, {}, {} đến {}",
  "Lowercase letters, digits and underscores": "Chữ thường, chữ số và dấu gạch dưới",
  "A leg trades the symbols of a dataset, and there is none yet. Download one, then come back: your book stays as you typed it.": "Leg giao dịch các symbol của một dataset, mà hiện chưa có dataset nào. Tải một dataset rồi quay lại: book giữ nguyên như bạn đã nhập.",
  "The book stops when it falls this far from its peak.": "Book dừng khi giảm đến mức này so với đỉnh.",
  "Loading the profiles, datasets and alphas": "Đang tải profile, dataset và alpha",
  "Loading the leg": "Đang tải leg",
  "Loading the limits": "Đang tải hạn mức",
  "Loading the check": "Đang tải phần kiểm tra",
  "The profiles, datasets and alphas did not load": "Không tải được profile, dataset và alpha",
  "Cannot reach the PC.": "Không kết nối được PC.",
  "{n} problem listed at the top has no field of its own.": "{} vấn đề nêu ở đầu trang không gắn với ô nào.",
  "{n} problems listed at the top has no field of its own.": "{} vấn đề nêu ở đầu trang không gắn với ô nào.",
  "Check computes nothing; it only validates. Start runs the book as a job and opens its run.": "Kiểm tra không tính toán gì, chỉ xác thực. Bắt đầu sẽ chạy book thành một tác vụ và mở lượt chạy của nó.",
  "Choose a profile and a dataset for every leg, then check.": "Chọn profile và dataset cho mọi leg rồi kiểm tra.",
  "{}. Each one is marked under its field. Fix them and check again; Start stays off until the check passes.": "{}. Mỗi vấn đề được đánh dấu dưới ô tương ứng. Sửa rồi kiểm tra lại; nút Bắt đầu vẫn tắt cho đến khi kiểm tra đạt.",
  "Use lowercase letters, digits and underscores, up to {n} characters.": "Dùng chữ thường, chữ số và dấu gạch dưới, tối đa {} ký tự.",
  "A book has one or two legs in this version.": "Ở phiên bản này, một book có một hoặc hai leg.",
  "Unknown profile '{}'.": "Không có profile '{}'.",
  "Profile '{}' has problems. Fix it in Profiles, then check again.": "Profile '{}' có vấn đề. Sửa ở Profiles rồi kiểm tra lại.",
  "Leg '{}' trades in {}; this book is in {}. Every leg uses the book currency in this version.": "Leg '{}' giao dịch bằng {}; book này dùng {}. Ở phiên bản này mọi leg dùng tiền tệ của book.",
  "Unknown dataset '{}'.": "Không có dataset '{}'.",
  "Dataset '{}' starts on {d}, after the book's start {d}.": "Dataset '{}' bắt đầu ngày {}, sau ngày bắt đầu {} của book.",
  "Dataset '{}' ends on {d}, before the book's end {d}.": "Dataset '{}' kết thúc ngày {}, trước ngày kết thúc {} của book.",
  "Dataset '{}' stores prices multiplied by its scale {n}; a futures leg reads prices in points and applies the profile's contract_multiplier. Download it again with scale {n}.": "Dataset '{}' lưu giá đã nhân với scale {}; leg futures đọc giá theo điểm và áp dụng contract_multiplier của profile. Tải lại dataset với scale {}.",
  "Books take daily bars ({}) in this version.": "Ở phiên bản này book chỉ nhận bar ngày ({}).",
  "Leg '{}' hedges '{}', which is not an alpha leg of this book.": "Leg '{}' hedge cho '{}', không phải leg alpha của book này.",
  "Symbol '{}' is not in dataset '{}'.": "Symbol '{}' không có trong dataset '{}'.",
  "Leg weights add up to {n}; they must add up to {n}.": "Tỷ trọng các leg cộng lại là {}; phải bằng {}.",

  // live trading views
  "Loading live": "Đang tải Live",
  "Loading orders": "Đang tải lệnh",
  "Loading positions": "Đang tải vị thế",
  "Loading logs": "Đang tải log",
  "Live did not load": "Không tải được Live",
  "Orders did not load": "Không tải được lệnh",
  "Positions did not load": "Không tải được vị thế",
  "Logs did not load": "Không tải được log",
  "Could not refresh. These are old numbers.": "Không làm mới được. Đây là số liệu cũ.",
  "No account yet": "Chưa có tài khoản",
  "Open Accounts": "Mở Tài khoản",
  "Open account": "Mở tài khoản",
  "Totals of all accounts": "Tổng của mọi tài khoản",
  "Trading": "Đang giao dịch",
  "Real money": "Tiền thật",
  "of {n}": "trên {}",
  "Today": "Hôm nay",
  "open orders": "lệnh đang mở",
  "Last order": "Lệnh gần nhất",
  "Action": "Thao tác",
  "{}, then @{n}": "{}, rồi @{}",
  "{} is halted": "{} đã Halt",
  "New orders on it are refused. Its open orders stay on the book. Resume in the account, on the PC.": "Lệnh mới của tài khoản này bị từ chối. Các lệnh đang mở vẫn nằm trên sổ lệnh. Cho tiếp tục trong tài khoản, trên PC.",
  "Resume in the account, on the PC": "Cho tiếp tục trong tài khoản, trên PC",
  "All": "Tất cả",
  "Updated (UTC)": "Cập nhật (UTC)",
  "{n} order, {n} open": "{} lệnh, {} đang mở",
  "{n} orders, {n} open": "{} lệnh, {} đang mở",
  "Kind": "Loại",
  "{n} line": "{} dòng",
  "{n} lines": "{} dòng",
  "Nothing has happened yet.": "Chưa có gì xảy ra.",
  "Order sent": "Đã gửi lệnh",
  "Refused": "Bị từ chối",
  "Version switch": "Đổi phiên bản",
  "Buy {n} {} at {n}": "Mua {} {} tại {}",
  "Sell {n} {} at {n}": "Bán {} {} tại {}",
  "Buy {n} {}": "Mua {} {}",
  "Sell {n} {}": "Bán {} {}",
  "Cancelled {} order": "Đã hủy lệnh {}",
  "No version from now on": "Từ nay không chạy phiên bản nào",
  "{}@{n} from {d}": "{}@{} từ {}",
};
