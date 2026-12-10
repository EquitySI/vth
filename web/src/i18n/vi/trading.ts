// Words of the trading screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const trading: Readonly<Record<string, string>> = {
  // sign-in, the venue's own steps
  "Sign in {}": "Đăng nhập {}",
  "Signing in": "Đang đăng nhập",
  "Signing in...": "Đang đăng nhập...",
  "Verify": "Xác minh",
  "The sign-in was not completed": "Chưa đăng nhập xong",
  "{} Try again.": "{} Hãy thử lại.",
  "{} is signed in": "{} đã đăng nhập",
  "Its balances, open orders and fills can be read now.": "Giờ đã đọc được số dư, lệnh đang mở và các lần khớp của tài khoản.",
  "{} has no session, so its balances, open orders and fills cannot be read. Sign in at the PC with the venue's own steps.":
    "{} chưa có phiên đăng nhập nên chưa đọc được số dư, lệnh đang mở và các lần khớp. Hãy đăng nhập tại PC theo các bước của chính venue.",
  // the account center
  "Connector {}": "Connector: {}",
  "Live connector {}: Not installed. Install the connector package at the PC's terminal.": "Connector live {}: chưa cài. Cài gói connector tại terminal của PC.",
  "Test connectors": "Connector thử nghiệm",
  "No network, no money": "Không mạng, không tiền",
  "Test (no network, no money)": "Thử nghiệm (không mạng, không tiền)",
  "Test connector: {}": "Connector thử nghiệm: {}",
  "{}, test connector": "{}, connector thử nghiệm",
  "Test money, and no network. The connector decides it.": "Tiền thử và không dùng mạng. Do connector quyết định.",
  // Live, Orders and Positions (per-account reads), and the halt buttons that name their account
  "Halt {}": "Halt tài khoản {}",
  "Reading...": "Đang đọc...",
  "Reading {}...": "Đang đọc {}...",
  "Sign in on the PC": "Đăng nhập trên PC",
  "Retry": "Thử lại",
  "Client order id": "Mã lệnh của client",
  "Limit at {}": "Giới hạn tại {}",
  "Retry {}": "Thử lại {}",
  "{} could not be read": "Không đọc được {}",
  "The read failed.": "Lần đọc thất bại.",
  "Equity {}": "Vốn {}",
  "No open positions.": "Không có vị thế đang mở.",
  "Not read, needs sign-in: {}": "Chưa đọc, cần đăng nhập: {}",
};
