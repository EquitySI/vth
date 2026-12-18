// communitylist (PLG-29, slice A): the community catalog's list on the Plugins page, its covers, kind chips, filters
// and the sentences of the install lines. A title, a summary, an id, a tag, a host and a command are the entry's own
// words or code: they stay as they are.

export const communitylist: Readonly<Record<string, string>> = {
  // the cover
  "Image unavailable": "Không có ảnh",
  "{}. Image unavailable": "{}. Không có ảnh",

  // the tabs and the page
  "Packages": "Gói",
  "Loading the packages": "Đang tải các gói",
  "Loading the datasets": "Đang tải các dataset",
  "The repository lists no entries": "Kho không liệt kê mục nào",
  "The repository lists no plugins": "Kho không liệt kê plugin nào",
  "The repository lists no packages": "Kho không liệt kê gói nào",
  "The repository lists no profiles": "Kho không liệt kê hồ sơ nào",
  "The repository lists no datasets": "Kho không liệt kê dataset nào",
  "Press Check for updates to read the repository again.": "Nhấn Kiểm tra cập nhật để đọc lại kho.",
  "Its own tab": "Tab riêng của plugin",

  // the filters of the All tab
  "All owners": "Mọi chủ sở hữu",
  "Installed only": "Chỉ đã cài",
  "Search the catalog": "Tìm trong danh mục",
  "Update available (to {})": "Có bản cập nhật (lên {})",
  "{n} entries": "{} mục",
  "Kind: {}": "Loại: {}",
  "Owner: {}": "Chủ sở hữu: {}",
  "Search: {}": "Tìm: {}",
  "No entry matches these filters": "Không có mục nào khớp các bộ lọc này",
  "The filters that are on:": "Các bộ lọc đang bật:",

  // the entries the large state adds, and one package
  "Fast order book": "Sổ lệnh nhanh",
  "A compiled (Rust) reader of order book snapshots: a day of ticks into bars in one pass.":
    "Bộ đọc ảnh chụp sổ lệnh đã biên dịch (Rust): một ngày tick thành thanh nến trong một lượt.",
  "Sample profile {n}": "Hồ sơ mẫu {}",
  "Sample dataset {n}": "Dataset mẫu {}",
  "Sample profile with a long name that has to wrap inside its row without pushing the buttons away {n}":
    "Hồ sơ mẫu có tên dài phải xuống dòng trong hàng mà không đẩy các nút đi {}",
  "Sample dataset with a long name that has to wrap inside its row without pushing the buttons away {n}":
    "Dataset mẫu có tên dài phải xuống dòng trong hàng mà không đẩy các nút đi {}",
  "Cover of {}: a mock picture for the large state": "Ảnh bìa của {}: ảnh giả cho trạng thái lớn",

  // the install lines (built from the id, the kind, the version and the commit)
  "Part of vth. Nothing to install.": "Có sẵn trong vth. Không có gì để cài.",
  "Copy {} of the community repository at commit {} to {} and run vth plugins list":
    "Sao chép {} của kho cộng đồng, tại commit {}, vào {} rồi chạy vth plugins list",
  "Copy profile.yaml to your profiles folder as {}, then run {}": "Sao chép profile.yaml vào thư mục hồ sơ của bạn với tên {}, rồi chạy {}",
  "Download the wheel for your platform from {} of the community repository, then run":
    "Tải wheel cho nền tảng của bạn từ {} của kho cộng đồng, rồi chạy",
  "No wheel is built for {}. The developer path builds it on this computer with your own toolchain:":
    "Chưa có wheel dựng sẵn cho {}. Đường dành cho nhà phát triển dựng nó trên máy này bằng bộ công cụ của bạn:",
  "No prebuilt wheel for {}. Wheels are built for {}.": "Chưa có wheel dựng sẵn cho {}. Wheel được dựng cho {}.",
};
