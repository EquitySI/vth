import { datasetsUx11 } from "./datasets-ux11";

// Words of the datasets screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const datasets: Readonly<Record<string, string>> = {
  // the list
  "Sample data": "Dữ liệu mẫu",
  "{n} downloaded, {n} not downloaded, {} on disk": "{} đã tải, {} chưa tải, {} trên đĩa",
  "Search datasets": "Tìm dataset",
  "Kind": "Loại",
  "All": "Tất cả",
  "Downloading": "Đang tải",
  "One venue": "Một venue",
  "Import": "Nhập",
  "Export": "Xuất",
  "Size": "Dung lượng",
  "Action": "Thao tác",
  "List not made yet: it is made at the first download": "Chưa có danh sách: danh sách được tạo ở lần tải đầu tiên",
  "No datasets": "Chưa có dataset",
  "Download data or run `vth data sample`.": "Hãy tải dữ liệu hoặc chạy `vth data sample`.",
  "Unknown venue": "Chưa rõ venue",
  "Panel: {n} venues": "Panel: {} venue",
  "The sample was not generated: {}": "Chưa tạo được dữ liệu mẫu: {}",
  "{} is downloaded.": "{} đã được tải.",
  "{} is up to date.": "{} đã cập nhật.",
  "{} is up to date: {n} symbols.": "{} đã cập nhật: {} symbol.",
  "The refresh of {} was cancelled. Nothing was written.": "Đã hủy làm mới {}. Chưa ghi gì.",
  "The download of {} failed: {}": "Tải {} lỗi: {}",
  "The refresh of {} failed: {}": "Làm mới {} lỗi: {}",
  "{} was not refreshed: {}": "Chưa làm mới được {}: {}",
  "{} was not exported: {}": "Chưa xuất được {}: {}",
  "The data of {} was deleted.": "Đã xóa dữ liệu của {}.",
  "{} was imported.": "Đã nhập {}.",
  // Delete, Download and Import
  "Delete the data of {}?": "Xóa dữ liệu của {}?",
  "{} rows ({}) are removed from this PC.": "{} dòng ({}) bị xóa khỏi PC này.",
  "The dataset leaves the list. Its bars in the store stay.": "Dataset rời khỏi danh sách. Các bar trong kho vẫn giữ.",
  "Not deleted": "Chưa xóa",
  "Keep it": "Giữ lại",
  "Delete data": "Xóa dữ liệu",
  "The {n} symbols of the list are downloaded as a job, from this day to the latest closed bar.":
    "{} symbol trong danh sách được tải như một tác vụ, từ ngày này đến bar đã đóng gần nhất.",
  "The list of this market is made at the first download, from its broker's public market data. Then its symbols are downloaded as a job, from this day to the latest closed bar.":
    "Danh sách của thị trường này được tạo ở lần tải đầu tiên, từ dữ liệu thị trường công khai của broker. Sau đó các symbol được tải như một tác vụ, từ ngày này đến bar đã đóng gần nhất.",
  "Write the first day as YYYY-MM-DD.": "Hãy ghi ngày đầu tiên theo dạng YYYY-MM-DD.",
  "The start is in the future.": "Ngày bắt đầu nằm trong tương lai.",
  "Dataset id": "Mã dataset",
  // the dataset page: the venue and how the dataset was made
  "Not run: SQL is not available here": "Không chạy: SQL chưa dùng được ở đây",
  "Instruments": "Instrument",
  "Vendor symbol": "Symbol của nhà cung cấp",
  "Scale": "Hệ số",
  "No instrument is recorded for this dataset.": "Dataset này không ghi instrument nào.",
  "A panel of {n} venues: {}.": "Panel gồm {} venue: {}.",
  "Holds {n} symbols: {}.": "Có {} symbol: {}.",
  "Holds {n} symbol: {}.": "Có {} symbol: {}.",
  "How it was made": "Cách dataset được tạo",
  "Made by": "Tạo bởi",
  "Downloaded from a source": "Tải từ một nguồn",
  "Imported from a file": "Nhập từ một tệp",
  "Merged from other datasets": "Gộp từ các dataset khác",
  "Generated on this PC": "Tạo trên máy này",
  "Built from the bar store": "Dựng từ kho bar",
  "Period asked": "Khoảng thời gian đã yêu cầu",
  "Symbols asked": "Symbol đã yêu cầu",
  "Kept up to date": "Luôn được cập nhật",
  "Yes, by the live feed": "Có, nhờ nguồn trực tiếp",
  "Last updated": "Cập nhật lần cuối",
  "Sources and symbol names": "Nguồn và tên symbol",
  "Name in the dataset": "Tên trong dataset",
  "This file has no recipe: it was copied into the data folder or made before recipes were kept.":
    "Tệp này không có công thức: nó được chép vào thư mục dữ liệu hoặc tạo trước khi công thức được lưu.",
  // the download form
  "Progress of the download of {}": "Tiến độ tải {}",
  // a market's symbol list
  "Go back to the top 100?": "Quay về top 100?",
  "Reading the list. A market with no list is ranked first, which takes a few seconds.": "Đang đọc danh sách. Thị trường chưa có danh sách phải xếp hạng trước, mất vài giây.",
  "Taken off the default list": "Đã bỏ khỏi danh sách mặc định",
  "The default is ranked again from the broker's public market data.": "Danh sách mặc định được xếp hạng lại từ dữ liệu thị trường công khai của broker.",
  // The Storage panel of the list (`?panel=storage`)
  "{} drops {}, {}. Other processes keep theirs.": "{} bỏ {}, {}. Các tiến trình khác giữ phần của chúng.",
  "The data in memory could not be read again": "Không đọc lại được dữ liệu trong RAM",
  "The cache was not cleared": "Bộ nhớ đệm chưa được xóa",
  "The limits of the SQL box are saved.": "Đã lưu giới hạn của ô SQL.",
  "Installed from the plugin {}.": "Được cài từ plugin {}.",
  "Installed from a plugin.": "Được cài từ một plugin.",
  "Where this dataset comes from": "Dataset này đến từ đâu",
  ...datasetsUx11,

  // the list and the download form as the design has them (FINAL-22)
  "Added by plugin {}. Installing a dataset plugin adds its dataset here.":
    "Được plugin {} thêm vào. Cài một plugin dataset sẽ thêm dataset của nó vào đây.",
  "No dataset with a symbol list is known here. Install a dataset plugin to add one.":
    "Chưa có dataset nào có danh sách symbol ở đây. Hãy cài một plugin dataset để thêm.",
  "No plugin adds this dataset. Its bars come from a data source plugin.": "Không plugin nào thêm dataset này. Dữ liệu nến của nó đến từ một plugin nguồn dữ liệu.",
  "At most {n} rows": "Tối đa {} dòng",
  "At most {n} rows, about {}": "Tối đa {} dòng, khoảng {}",
};
