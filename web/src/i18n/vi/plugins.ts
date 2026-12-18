// Words of the plugins screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const plugins: Readonly<Record<string, string>> = {
  // The JS plugins page and the marketplace as the real catalog reads them.
  "{n} installed": "{} đã cài",
  "{n} entries, {n} installed, {n} updates": "{} mục, {} đã cài, {} có bản mới",
  "Installed first": "Đã cài trước",
  "Sort: Installed first": "Sắp xếp: Đã cài trước",
  "Sort: Name": "Sắp xếp: Tên",
  "Refreshed: {} are installed": "Đã làm mới: {} đã được cài",
  "It was installed outside this page and has its own tab in the left bar.": "Plugin được cài ngoài trang này và có tab riêng ở thanh bên trái.",
  "They were installed outside this page and have their own tabs in the left bar.": "Các plugin được cài ngoài trang này và có tab riêng ở thanh bên trái.",
  // The tab of one JS plugin (/plugins/<owner>/<name>).
  "Its manifest or files are not valid.": "Manifest hoặc các tệp của plugin không hợp lệ.",
  "Its entry is neither a page (.html) nor a script (.js).": "Tệp vào của plugin không phải trang (.html) cũng không phải script (.js).",
  "No plugin of that id is installed on this PC. A plugin is installed from a terminal or the marketplace, never from its tab. This command checks it first and installs nothing.":
    "Máy tính này chưa cài plugin nào có id đó. Plugin được cài từ terminal hoặc marketplace, không bao giờ từ tab của nó. Lệnh này chỉ kiểm tra trước và không cài gì.",
  "This address names no plugin: an id is an owner and a name, in lower-case letters, digits and dashes.":
    "Địa chỉ này không chỉ tới plugin nào: id gồm chủ sở hữu và tên, bằng chữ thường, chữ số và dấu gạch ngang.",
  "Sandboxed plugin frame": "Khung plugin trong sandbox",
  "Sandboxed plugin frame: connects to the origins above only": "Khung plugin trong sandbox: chỉ kết nối tới các origin ở trên",
  "Sandboxed plugin frame: it connects nowhere, nothing leaves this computer": "Khung plugin trong sandbox: không kết nối đi đâu, không gì rời khỏi máy tính này",
  "Sandboxed worker: it has no page, the host draws what it sends": "Worker trong sandbox: không có trang, host vẽ những gì nó gửi",
  "The plugin says its connection is down; it tries again by itself. What it drew stays, in grey.":
    "Plugin báo kết nối của nó bị mất; nó tự thử lại. Những gì nó đã vẽ vẫn còn, màu xám.",
  "The plugin tried to reach a place its manifest does not list, and the sandbox stopped it. Nothing was sent.":
    "Plugin đã cố truy cập một nơi mà manifest của nó không liệt kê, và sandbox đã chặn lại. Không có gì được gửi đi.",
  "The plugin threw an error, sent a message the host dropped, or sent nothing for 30 seconds.":
    "Plugin đã báo lỗi, gửi một thông điệp mà host bỏ qua, hoặc không gửi gì trong 30 giây.",
  "This plugin does not load": "Plugin này không tải được",
};
