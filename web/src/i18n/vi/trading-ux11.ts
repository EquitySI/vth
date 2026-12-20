// Words of the accounts, the venues, the account page and the export keys that UX11-33 adds, English text as the key, Vietnamese as the
// value. Spread into the trading area.
export const tradingUx11: Readonly<Record<string, string>> = {
  "Session expired {} ago": "Phiên đã hết hạn {} trước",
  "Session has no end": "Phiên không có hạn",
  // the Target step of the Run slot's change flow
  "The symbols of {} are not known here: the dataset its version pins is not on this PC.":
    "Chưa biết các symbol của {} ở đây: bộ dữ liệu mà phiên bản của nó ghim không có trên máy này.",
  "It trades the symbols of that dataset. Download it to see them here.": "Nó giao dịch các symbol của bộ dữ liệu đó. Hãy tải về để xem chúng ở đây.",
  // the export keys on the list pattern
  "{n} active, {n} revoked, {n} expired": "{} đang dùng, {} đã thu hồi, {} hết hạn",
  "A key is read-only unless you also give it a grant.": "Key chỉ đọc trừ khi bạn cấp thêm quyền.",
  "The last four characters of the key. The key itself is shown once, when it is made.": "Bốn ký tự cuối của key. Bản thân key chỉ hiện một lần, khi được tạo.",
};
