// catalogdetail (PLG-29, slice B): the detail page of a community entry and its install flows (a profile, a dataset).
// A title, a summary, a tag, an id, a path, a host and a command are the entry's own words or code: they stay as they are.

export const catalogdetail: Readonly<Record<string, string>> = {
  // the page
  "Back to the list": "Về danh sách",
  "Loading the entry": "Đang tải mục",
  "The entry did not load": "Không tải được mục",
  "The entry could not be read again": "Không đọc lại được mục",
  "Version {n} is not in the catalog": "Phiên bản {} không có trong danh mục",
  "Update available (to {n})": "Có bản mới (lên {})",
  "Version {n} is installed.": "Phiên bản {} đã được cài.",
  "This item is not in the catalog": "Mục này không có trong danh mục",
  "cannot read the entry: the repository index is locked by another vth process. Run vth plugins show in a terminal to see the same message.":
    "không đọc được mục: chỉ mục của kho đang bị một tiến trình vth khác khóa. Chạy vth plugins show trong terminal để thấy cùng thông báo này.",
  "Pictures of {}": "Ảnh của {}",
  "Pictures of {}: choose a picture": "Ảnh của {}: chọn một ảnh",
  "Cover": "Ảnh bìa",

  // install
  "Install this entry": "Cài mục này",
  "How to install": "Cách cài",
  "Python packages are changed with pip, by hand, on Windows. This page cannot do it.":
    "Trên Windows, package Python được thay đổi bằng pip, làm thủ công. Trang này không làm được.",
  "Page plugins need git {n} or newer; this PC has git {n}": "Plugin loại Trang cần git {} trở lên; PC này có git {}",
  "Unpin {}": "Bỏ ghim {}",
  "Use {n}": "Dùng {}",
  "Use {n} (withdrawn)": "Dùng {} (đã thu hồi)",

  // a profile's fields
  "The fields of its profile.yaml, as the profile file on this PC holds them. The changelog below lists what each version changed.":
    "Các trường trong profile.yaml của nó, theo file profile trên PC này. Nhật ký thay đổi bên dưới ghi những gì mỗi phiên bản thay đổi.",
  "This PC has no profile file of it.": "PC này không có file profile của nó.",
  "Its fields show here once it is installed. The review before the install names its market.":
    "Các trường hiện ở đây sau khi cài. Phần xem lại trước khi cài có ghi thị trường của nó.",
  "The profile file does not load": "Không tải được file profile",
  "Picture not shown: {}": "Không hiện ảnh: {}",

  // description, changelog, recipe
  "Plain text, a section for each version, up to {n} characters in all.": "Văn bản thuần, mỗi phiên bản một phần, tối đa {} ký tự.",
  "Show less": "Thu gọn",
  "Shown up to {n} characters; the rest is cut.": "Chỉ hiện tối đa {} ký tự; phần còn lại bị cắt.",
  "{n} of {n} characters": "{}/{} ký tự",
  "{n} more not shown": "{} phiên bản nữa không hiện",
  "Changelog of {}": "Lịch sử thay đổi của {}",
  "Released {}": "Phát hành {}",
  "Shown on this page": "Đang hiện trên trang này",
  "Show all {n} versions": "Xem cả {} phiên bản",
  "Show fewer versions": "Thu gọn danh sách phiên bản",
  "Recipe": "Công thức",
  "Recipe of {}": "Công thức của {}",
  "Symbols or group": "Mã hoặc nhóm",
  "The entry's own words, from its manifest": "Lời của chính mục này, lấy từ manifest",
  "The recipe's own words, from its entry": "Lời của chính công thức này, lấy từ mục của nó",
  "What it sends": "Gửi gì",
  "Credentials": "Thông tin xác thực",
  "Permissions": "Quyền",

  // facts
  "License": "Giấy phép",
  "Support": "Hỗ trợ",
  "Installed {n}": "Đã cài {}",

  // the profile review
  "No code runs": "Không có mã nào được chạy",
  "A profile is a settings file: it is read, never run.": "Hồ sơ là một tệp thiết lập: nó chỉ được đọc, không bao giờ được chạy.",
  "The owner is the author's GitHub login, checked when the entry was merged. It is not a signature.":
    "Chủ sở hữu là tên đăng nhập GitHub của tác giả, được kiểm tra khi mục được gộp vào. Đó không phải chữ ký.",
  "Market id": "Mã thị trường",
  "Profiles folder": "Thư mục hồ sơ",
  "It writes": "Nó ghi",
  "It deletes": "Nó xóa",
  "The file": "Tệp",
  "This is the only file that is written. Nothing else on this computer changes.": "Đây là tệp duy nhất được ghi. Không có gì khác trên máy này thay đổi.",
  "Remove deletes only this file. A file you made yourself, or one from another source, is never touched.":
    "Gỡ chỉ xóa tệp này. Tệp bạn tự tạo, hoặc tệp từ nguồn khác, không bao giờ bị động tới.",
  "Its first line says where it came from. The rest is the entry's own text, shown as it is.":
    "Dòng đầu cho biết nó đến từ đâu. Phần còn lại là văn bản của chính mục này, hiển thị nguyên trạng.",
  "This profile cannot be installed: its id is a built-in one": "Không cài được hồ sơ này: id của nó trùng với một hồ sơ có sẵn",
  "This profile cannot be installed: its id belongs to an official profile": "Không cài được hồ sơ này: id của nó thuộc về một hồ sơ chính thức",
  "This profile cannot be installed: a file with its id is there already": "Không cài được hồ sơ này: đã có một tệp mang id của nó",
  "That file is yours or comes from another source. Move it away or rename it first: vth never overwrites it.":
    "Tệp đó là của bạn hoặc đến từ nguồn khác. Hãy chuyển nó đi hoặc đổi tên trước: vth không bao giờ ghi đè lên nó.",

  // the dataset review and the job
  "The recipe": "Công thức",
  "A recipe makes at most {n} requests and {n} symbols.": "Một công thức gửi tối đa {} yêu cầu và {} mã.",
  "Live feeds are never started by a recipe. It downloads past bars once and stops.": "Công thức không bao giờ mở luồng dữ liệu trực tiếp. Nó tải các bar đã qua một lần rồi dừng.",
  "{n} download from {n} host. Live feeds are never started.": "{} lượt tải từ {} máy chủ. Luồng dữ liệu trực tiếp không bao giờ được mở.",
  "{n} downloads from {n} host. Live feeds are never started.": "{} lượt tải từ {} máy chủ. Luồng dữ liệu trực tiếp không bao giờ được mở.",
  "Past bars, once": "Bar đã qua, một lần",
  "Requests of {}": "Yêu cầu của {}",
  "Request {n} of {n}": "Yêu cầu {}/{}",
  "{n} of {n} requests": "{}/{} yêu cầu",
  "{n} of {n} symbols": "{}/{} mã",
  "{n} rows so far": "{} dòng cho tới nay",
  "{n} rows downloaded so far, now VN30": "Đã tải {} dòng, đang tải VN30",
  "{n} rows downloaded so far, now group vn30": "Đã tải {} dòng, đang tải nhóm vn30",
  "{n} rows downloaded for {n} symbols, in {n} files. They are in your datasets.": "Đã tải {} dòng cho {} mã, trong {} tệp. Chúng nằm trong dataset của bạn.",
  "{n} rows were kept. Try again to continue.": "Đã giữ lại {} dòng. Hãy thử lại để tiếp tục.",
  "Downloaded {} {n}": "Đã tải {} {}",
  "Installed {} {n}": "Đã cài {} {}",
  "Removed {}": "Đã gỡ {}",
  "Downloading {}: Request {n} of {n}": "Đang tải {}: yêu cầu {}/{}",
  "Download failed": "Tải không thành công",
  "Removing it deletes the recipe's record, not the bars it downloaded: those stay in your datasets.": "Gỡ chỉ xóa bản ghi công thức, không xóa các bar đã tải: chúng vẫn nằm trong dataset của bạn.",
  "Closing this window leaves it running: the entry's page shows the progress.": "Đóng cửa sổ này thì việc vẫn chạy tiếp: trang của mục hiển thị tiến độ.",
  "Reading the entry from the repository": "Đang đọc mục từ kho",

  // refusals
  "The entry changed since you reviewed it": "Mục đã thay đổi kể từ khi bạn xem xét",
  "This review expired": "Bản xem xét này đã hết hạn",
  "FORBIDDEN: this page cannot change anything": "FORBIDDEN: trang này không thể thay đổi gì",
  "No prebuilt wheel for this platform": "Chưa có wheel dựng sẵn cho nền tảng này",
  "cannot read the entry from the repository: the clone did not finish within {n} s. Check that this PC can reach the repository, then review again.":
    "không đọc được mục từ kho: bước clone không xong trong {} giây. Hãy kiểm tra PC này có tới được kho không, rồi xem xét lại.",
};
