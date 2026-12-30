// Words of the plugins screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
/** What a review counts as new, in every form: "1 host", "2 permissions and 1 host", "1 permission, 2 hosts and 1 credential". */
function addedWords(): Record<string, string> {
  const words = [["permission", "quyền"], ["host", "host"], ["credential", "thông tin đăng nhập"]] as const;
  const forms = words.map(([en, vi]) => [["", ""], [`{n} ${en}`, `{} ${vi}`], [`{n} ${en}s`, `{} ${vi}`]] as const);
  const join = (parts: readonly string[], and: string) => [parts.slice(0, -1).join(", "), parts.at(-1)].filter(Boolean).join(and);
  const found: Record<string, string> = {};
  for (const a of forms[0]!) for (const b of forms[1]!) for (const c of forms[2]!) {
    const some = [a, b, c].filter(([en]) => en !== "");
    if (some.length > 0) found[join(some.map(([en]) => en), " and ")] = join(some.map(([, vi]) => vi), " và ");
  }
  return found;
}

export const plugins: Readonly<Record<string, string>> = {
  ...addedWords(),
  // The JS plugins page and the marketplace as the real catalog reads them.
  "{n} installed": "{} đã cài",
  "{n} entries, {n} installed, {n} updates": "{} mục, {} đã cài, {} có bản mới",
  "Installed first": "Đã cài trước",
  "Sort: Installed first": "Sắp xếp: Đã cài trước",
  "Sort: Name": "Sắp xếp: Tên",
  "Newest": "Mới nhất",
  "Sort: Newest": "Sắp xếp: Mới nhất",
  "Released {d}": "Phát hành {}",
  "Refreshed: {} are installed": "Đã làm mới: {} đã được cài",
  "It was installed outside this page and has its own tab in the left bar.": "Plugin được cài ngoài trang này và có tab riêng ở thanh bên trái.",
  "They were installed outside this page and have their own tabs in the left bar.": "Các plugin được cài ngoài trang này và có tab riêng ở thanh bên trái.",
  // The starter groups (Spec 37 section 16).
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
  "Sandboxed plugin frame: reads market data and the account through vth, read only, nothing leaves this computer":
    "Khung plugin trong sandbox: đọc dữ liệu thị trường và tài khoản qua vth, chỉ đọc, không gì rời khỏi máy tính này",
  "The plugin's connection to {} is down; it tries again by itself. What it drew stays, in grey.":
    "Kết nối của plugin tới {} bị mất; nó tự thử lại. Những gì nó đã vẽ vẫn còn, màu xám.",
  "No plugin of that name is installed on this PC. The marketplace lists the ones you can install.":
    "Máy tính này chưa cài plugin nào có tên đó. Marketplace liệt kê các plugin bạn có thể cài.",
  "The script is over 1 MB.": "Script lớn hơn 1 MB.",
  "The plugin could not be read.": "Không đọc được plugin.",
  // Why the host did not draw a worker plugin's view: the rules of the view, then the place.
  "at most {n} views per second": "nhiều nhất {} giao diện mỗi giây",
  "`{}`: no key carries a URL, a style or a class": "`{}`: không khóa nào được mang URL, kiểu hay class",
  "`{}`: no identifier names a URL, a style or a class": "`{}`: không định danh nào được gọi tên URL, kiểu hay class",
  "`{}` is required": "thiếu `{}`",
  "`{}` is not a field here": "`{}` không phải là trường ở đây",
  "`{}` is none of the names it must be": "`{}` không phải là một trong các tên cho phép",
  "`{}` repeats": "`{}` bị lặp",
  "two controls have the key `{}`": "hai điều khiển có cùng khóa `{}`",
  "more than {n} nodes": "nhiều hơn {} nút",
  "deeper than {n} nodes": "sâu hơn {} nút",
  "must be one of {}": "phải là một trong: {}",
  "must be {}": "phải là {}",
  "at most {n} characters": "nhiều nhất {} ký tự",
  "at most {n} items": "nhiều nhất {} mục",
  "at least {n} items": "ít nhất {} mục",
  "has {n} items and must have {n}": "có {} mục và phải có {}",
  "does not have the form this field takes": "không đúng dạng của trường này",
  "is not a calendar date": "không phải là ngày có thật",
  "is out of range": "nằm ngoài khoảng cho phép",
  "the text is not well-formed Unicode": "văn bản không phải là Unicode hợp lệ",
  "the key is not well-formed Unicode": "khóa không phải là Unicode hợp lệ",
  "lists and objects nest deeper than {n}": "danh sách và đối tượng lồng sâu hơn {}",
  "the tree is not plain JSON": "cây giao diện không phải là JSON thuần",
  "{n} bytes; a view is at most {n}": "{} byte; một giao diện nhiều nhất {}",
  // Install in place: the offline copy, the desktop app, and the examples of Optimize.
  "As of {}, offline": "Tính đến {}, ngoại tuyến",
  "Restart the desktop app to load it.": "Hãy khởi động lại ứng dụng desktop để nạp nó.",
  "Bayesian search": "Tìm kiếm Bayes",
  "Fewer trials: picks the next values from the earlier ones": "Ít lượt thử hơn: chọn giá trị tiếp theo từ các giá trị trước",
  "Genetic search": "Tìm kiếm di truyền",
  "Breeds parameter sets over generations": "Lai các bộ tham số qua nhiều thế hệ",
  "There is no optimizer plugin kind yet: this row is an example of what the catalog will offer.":
    "Chưa có loại plugin tối ưu hóa: dòng này là ví dụ về những gì danh mục sẽ có.",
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
  // What the version on the page needs, from its own manifest (FINAL-6703).
  "It names no host. The list is the author's statement; vth does not enforce it.":
    "Không nêu máy chủ nào. Danh sách này là lời khai của tác giả; vth không bắt buộc gói tuân theo.",
  "It names no host.": "Không nêu máy chủ nào.",
  "Nothing: it is a file of settings.": "Không có: đây là một tệp cài đặt.",
  "The author names nothing.": "Tác giả không nêu gì.",
  "The list is the author's statement; vth does not enforce it.": "Danh sách này là lời khai của tác giả; vth không bắt buộc gói tuân theo.",
  // The list of what is installed, what a review calls new, and a withdrawn version (FINAL-7402).
  "No plugin is installed": "Chưa cài plugin nào",
  "Plugins that are not installed are in the Marketplace.": "Các plugin chưa cài nằm trong Marketplace.",
  "Open the Marketplace": "Mở Marketplace",
  "Some installed plugins could not be read": "Không đọc được một số plugin đã cài",
  "The catalog does not list it, so it changes only on a terminal.": "Danh mục không có plugin này, nên chỉ đổi được nó trong terminal.",
  "Update available": "Có bản cập nhật",
  "Search id, name or owner": "Tìm theo id, tên hoặc chủ sở hữu",
  "Clear search the marketplace": "Xóa tìm trong chợ plugin",
  "Install a withdrawn version": "Cài một phiên bản đã rút",
  "Install a withdrawn version {}": "Cài một phiên bản đã rút của {}",
  "Roll back {} {n} to {n}": "Quay {} từ {} về {}",
  "Roll back {} to {n}": "Quay {} về {}",
  "Roll back {} to {n} ({})": "Quay {} về {} ({})",
  "vth cannot compare with the installed version": "vth không so sánh được với phiên bản đã cài",
  "The manifest of {n} cannot be read on this PC. This is all that {n} asks for:": "Không đọc được manifest của {} trên PC này. Đây là tất cả những gì {} xin:",
  "I accept all that this version asks for": "Tôi chấp nhận mọi thứ phiên bản này xin",
  "I accept the added permissions, hosts and credentials": "Tôi chấp nhận các quyền, host và thông tin đăng nhập được thêm",
  // The recipe of a dataset, and its downloads by hand (FINAL-6704).
  "{n} download from {n} hosts. Live feeds are never started.": "{} lượt tải từ {} máy chủ. Luồng dữ liệu trực tiếp không bao giờ được mở.",
  "{n} downloads from {n} hosts. Live feeds are never started.": "{} lượt tải từ {} máy chủ. Luồng dữ liệu trực tiếp không bao giờ được mở.",
  "group {}": "nhóm {}",
  "The group {} is read from {} when the recipe runs: use the command above.": "Nhóm {} được đọc từ {} khi công thức chạy: hãy dùng lệnh ở trên.",
  // the detail of the marketplace, and what an install adds (FINAL-25)
  "{} has its own tab in the left bar.": "{} có tab riêng trong thanh bên trái.",
  "Adds its own tab to the left bar: {}.": "Thêm một tab riêng vào thanh bên trái: {}.",
  "Its own tab in the left bar": "Tab riêng trong thanh bên trái",
  "An item in Datasets": "Một mục trong Dataset",
  "An item in Datasets: {}": "Một mục trong Dataset: {}",
  "An item in Profiles": "Một mục trong Hồ sơ",
  "An item in Profiles: {}": "Một mục trong Hồ sơ: {}",
  Adds: "Thêm",
  "Open its tab {}": "Mở tab của {}",
  "Versions of {}": "Các phiên bản của {}",
  "Community, by {}": "Cộng đồng, bởi {}",
  "A profile: the trading rules of a market. It is added to Profiles.": "Một hồ sơ: quy tắc giao dịch của một thị trường. Nó được thêm vào Hồ sơ.",
  "A dataset: bars you can use in a backtest. It is added to Datasets.": "Một dataset: các thanh giá dùng được trong backtest. Nó được thêm vào Dataset.",
  "An execution algorithm: a way to place a parent order, offered on an order and on a strategy.": "Một thuật toán khớp lệnh: một cách đặt lệnh mẹ, chọn được trên một lệnh và trên một chiến lược.",
  "A connector: the code that reaches one venue, offered where a connection is added.": "Một connector: phần code kết nối tới một sàn, chọn được ở nơi thêm kết nối.",
  "A page: a plugin with a page of its own.": "Một trang: plugin có trang riêng.",
  "Plugins come from the default repository": "Plugin lấy từ kho mặc định",
  "The package did not say what it sends, or to whom.": "Gói không nói nó gửi gì, hay gửi cho ai.",
  "The package's own words, from its manifest": "Lời của chính gói, trích từ manifest của nó",
  // The review of a profile and of a dataset (FINAL-6705).
  "The file": "Tệp",
  "Its first line says where it came from.": "Dòng đầu cho biết tệp đến từ đâu.",
  "The group {} is counted when it runs, {n} symbols at most": "Nhóm {} được đếm khi công thức chạy, nhiều nhất {} mã",
  "Past bars, once: a recipe never starts a live feed.": "Bar đã qua, một lần: công thức không bao giờ mở luồng trực tiếp.",
  // The download of a dataset while it runs, and what it made (FINAL-6706).
  "{n} row so far": "{} dòng cho tới nay",
  "{n} rows for {n} symbols. They are in your datasets.": "{} dòng cho {} mã. Chúng có trong Dataset của bạn.",
  "{n} rows for {n} symbol. They are in your datasets.": "{} dòng cho {} mã. Chúng có trong Dataset của bạn.",
  "{n} row for {n} symbol. It is in your datasets.": "{} dòng cho {} mã. Nó có trong Dataset của bạn.",
  "{n} symbols had no data for this period.": "{} mã không có dữ liệu trong khoảng thời gian này.",
  "{n} symbol had no data for this period.": "{} mã không có dữ liệu trong khoảng thời gian này.",
  // What stops working after a removal, by name (FINAL-6707).
  "Its tab {} in the left bar": "Tab {} của nó trong thanh bên trái",
  "The connector {}": "Connector {}",
  "The data source {}": "Nguồn dữ liệu {}",
  "The execution algorithm {}": "Thuật toán khớp lệnh {}",
  "The market profile {}: a backtest that names it no longer runs": "Hồ sơ thị trường {}: backtest nêu tên nó sẽ không chạy được nữa",
  "The dataset {} and its bars: a backtest that reads it no longer runs": "Dataset {} và các bar của nó: backtest đọc nó sẽ không chạy được nữa",
  "The account {}: it becomes unavailable": "Tài khoản {}: sẽ không dùng được nữa",
  "The market profile {}, which extends it": "Hồ sơ thị trường {}, vốn mở rộng từ nó",
  "New bars of the dataset {}, which was downloaded from it": "Bar mới của dataset {}, vốn được tải từ nó",
  "The updates of the followed dataset {}": "Việc cập nhật dataset đang theo dõi {}",
  "The alpha {}, which names it": "Alpha {}, có nêu tên nó",
  "The saved strategy {}, which names it": "Chiến lược đã lưu {}, có nêu tên nó",
  "The bot command {}, which uses it": "Lệnh của bot {}, có dùng nó",
  "The schedule {}, which uses it": "Lịch chạy {}, có dùng nó",
  "Could not be checked: {}": "Không kiểm tra được: {}",
  "in your profiles folder": "trong thư mục hồ sơ của bạn",
  "This page cannot be changed": "Không đổi được trang này",
  "This profile cannot be changed": "Không đổi được hồ sơ này",
  "This dataset cannot be changed": "Không đổi được dataset này",
  "This package cannot be changed": "Không đổi được gói này",
  "Downloading {n} step {n} of {n}": "Đang tải {} bước {} trên {}",
};
