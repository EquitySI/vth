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
  // The starter groups (Spec 37 section 14).
  "Starter plugins": "Plugin khởi đầu",
  "Included": "Có sẵn",
  "Crypto": "Tiền mã hóa",
  "Global markets": "Thị trường toàn cầu",
  "Order execution": "Khớp lệnh",
  "Nothing to install in this group": "Nhóm này không còn gì để cài",
  "Its other plugins are not in the catalog yet.": "Các plugin còn lại của nhóm chưa có trong catalog.",
  "All its plugins are here.": "Mọi plugin của nhóm đã có ở đây.",
  "Install this group in a terminal on this PC": "Cài nhóm này trong terminal trên máy tính này",
  "The starter groups did not load": "Không tải được các nhóm khởi đầu",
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
  // The plugins page around its list (UX11-20): the repository line, git, a new version, a plugin that does not load.
  "Plugins come from the default repository, and a click changes one only after you review it.":
    "Plugin đến từ kho mặc định, và một cú nhấp chỉ thay đổi plugin sau khi bạn xem lại.",
  "Checked just now from": "Vừa kiểm tra từ",
  "Checked {n} min ago from": "Đã kiểm tra {} phút trước từ",
  "Checked {n} h ago from": "Đã kiểm tra {} giờ trước từ",
  "Checked {n} days ago from": "Đã kiểm tra {} ngày trước từ",
  "Checked {n} min ago": "Đã kiểm tra {} phút trước",
  "Checked {n} h ago": "Đã kiểm tra {} giờ trước",
  "Checked {n} days ago": "Đã kiểm tra {} ngày trước",
  "at commit": "tại commit",
  "Not checked for updates yet.": "Chưa kiểm tra bản cập nhật.",
  "Command that shows the git version": "Lệnh hiện phiên bản git",
  "Does not load": "Không tải được",
  "Cancelled: nothing was changed.": "Đã hủy: không có gì thay đổi.",
  "The change was cancelled: nothing was changed.": "Thay đổi đã bị hủy: không có gì thay đổi.",
  // The change modal on the install machine: the cancel, the restart, where it was added.
  "Cancel the change": "Hủy thay đổi",
  "Closing this window leaves it running: its row shows the step.": "Đóng cửa sổ này thì việc cài vẫn chạy: hàng của nó hiện bước đang làm.",
  "Nothing was changed: the change stopped before it installed.": "Không có gì thay đổi: thay đổi đã dừng trước khi cài.",
  "Restart needed": "Cần khởi động lại",
  "Added to Datasets: {} is in the list as a dataset.": "Đã thêm vào Datasets: {} có trong danh sách dưới dạng dataset.",
  "Added to Datasets: {} is in the list as a community dataset.": "Đã thêm vào Datasets: {} có trong danh sách dưới dạng dataset cộng đồng.",
  "Added to Profiles: {} is in the list as a profile.": "Đã thêm vào Profiles: {} có trong danh sách dưới dạng profile.",
  "Added to Profiles: {} is in the list as a community profile.": "Đã thêm vào Profiles: {} có trong danh sách dưới dạng profile cộng đồng.",
  "Open Profiles": "Mở Profiles",
  // The README of a plugin on its detail page (FINAL-5112).
  "README": "README",
  "Loading the README": "Đang tải README",
  "The README did not load": "README không tải được",
  "The author wrote no README.": "Tác giả không viết README.",
  "HTML in this README is not shown.": "HTML trong README này không được hiển thị.",
  "This PC has no copy of this README and cannot read it now.": "PC này chưa có bản README này và hiện không đọc được.",
  "This is the README of version {}, which this PC has.": "Đây là README của phiên bản {}, bản mà PC này có.",
  "Picture not shown": "Ảnh không được hiển thị",
};
