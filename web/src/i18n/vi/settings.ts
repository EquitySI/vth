// Words of the settings screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const settings: Readonly<Record<string, string>> = {
  // The design's catalog has these only for a release published days ago.
  "Published just now. It replaces {n}": "Vừa phát hành. Thay cho bản {}",
  "Published just now. This vth is the desktop app's bundled build; the app replaces it, not this page.": "Vừa phát hành. vth này đi kèm app máy tính; app sẽ tự thay, không phải trang này.",
  "Published just now. This vth runs from a source checkout, so update it with git in its folder.": "Vừa phát hành. vth này chạy từ mã nguồn, hãy cập nhật bằng git trong thư mục của nó.",
  "Published {n} min ago. It replaces {n}": "Phát hành {} phút trước. Thay cho bản {}",
  "Published {n} min ago. This vth is the desktop app's bundled build; the app replaces it, not this page.": "Phát hành {} phút trước. vth này đi kèm app máy tính; app sẽ tự thay, không phải trang này.",
  "Published {n} min ago. This vth runs from a source checkout, so update it with git in its folder.": "Phát hành {} phút trước. vth này chạy từ mã nguồn, hãy cập nhật bằng git trong thư mục của nó.",
  "Published {n} h ago. It replaces {n}": "Phát hành {} giờ trước. Thay cho bản {}",
  "Published {n} h ago. This vth is the desktop app's bundled build; the app replaces it, not this page.": "Phát hành {} giờ trước. vth này đi kèm app máy tính; app sẽ tự thay, không phải trang này.",
  "Published {n} h ago. This vth runs from a source checkout, so update it with git in its folder.": "Phát hành {} giờ trước. vth này chạy từ mã nguồn, hãy cập nhật bằng git trong thư mục của nó.",
  "It replaces {n}": "Thay cho bản {}",
  // The desktop app's own update, which the design does not have in this card.
  "Nothing is installed unless the checks pass. Restart the app to run the new version.": "Chỉ cài khi mọi kiểm tra đều đạt. Khởi động lại app để chạy bản mới.",
  "Restart the app": "Khởi động lại app",
  "The app downloads {n} checks its signature and installs it over {n}": "App tải bản {}, kiểm tra chữ ký rồi cài đè lên {}",
  "The app updated to {n} Restart the app to run the new version.": "App đã cập nhật lên {} Khởi động lại app để chạy bản mới.",
  "The desktop app": "App máy tính",
  "The budget is 0, so the cache is off: every run reads from disk.": "Ngân sách bằng 0 nên bộ nhớ đệm đã tắt: mỗi lần chạy đều đọc từ đĩa.",
  // Plugins: what the old page said and the design's does not, kept (Spec 37 sections 4 and 5).
  "Installing a package runs its code with your rights, and that code places orders (connectors) or chooses child orders (execution). Install only a source you reviewed, pinned to a commit you reviewed. A host can serve a commit that is on no branch or tag of the repository, so the URL does not prove that a typed commit belongs to it.":
    "Cài một gói là chạy mã của nó với quyền của bạn, và mã đó đặt lệnh (connector) hoặc chia lệnh con (execution). Chỉ cài từ nguồn bạn đã xem, ghim vào một commit bạn đã xem. Một host có thể trả về commit không nằm trên nhánh hay tag nào của repository, nên URL không chứng minh một commit đã gõ thuộc về nó.",
  "Plugin kinds": "Loại plugin",
  "Python packages": "Gói Python",
  "JS plugins": "Plugin JS",
  "The vth of your PATH": "vth trong PATH của bạn",
  "No vth was found next to the Python of this vth, so the commands start with vth from your PATH. Check that it is the same environment.":
    "Không thấy vth cạnh Python của vth này, nên các lệnh bắt đầu bằng vth trong PATH của bạn. Hãy kiểm tra đó là cùng một môi trường.",
  "No command can be copied here": "Không có lệnh nào để sao chép ở đây",
  "The path of vth here cannot go into a command safely. Type the command by hand as docs/cli/14_plugins.md shows.":
    "Đường dẫn của vth ở đây không thể đưa vào lệnh một cách an toàn. Hãy gõ lệnh bằng tay như docs/cli/14_plugins.md chỉ.",
  // Connections: the form's problems, the key dialog and the header count in the forms the design's catalog lacks.
  "Give the key a name.": "Hãy đặt tên cho key.",
  "Use 1 to 64 letters, digits, spaces, dots, dashes or underscores, starting with a letter or digit.":
    "Dùng 1 đến 64 chữ cái, chữ số, khoảng trắng, dấu chấm, gạch ngang hoặc gạch dưới, bắt đầu bằng chữ cái hoặc chữ số.",
  "\"null\" is never allowed": "\"null\" không bao giờ được phép",
  "{}: a wildcard is not allowed": "{}: không cho dùng ký tự đại diện",
  "{}: the scheme is http or https": "{}: scheme là http hoặc https",
  "{}: no path, query or login, only scheme://host:port": "{}: không có path, query hay đăng nhập, chỉ scheme://host:port",
  "{}: the host or the port is not valid": "{}: host hoặc port không hợp lệ",
  "Every later view of this key shows only its last four characters, {}": "Những lần xem sau chỉ hiện bốn ký tự cuối của key, {}",
  "{n} active key, {n} acting grants": "{} key đang dùng, {} quyền đặt lệnh",
  "{n} active keys, {n} acting grant": "{} key đang dùng, {} quyền đặt lệnh",
  "{n} active key, {n} acting grant": "{} key đang dùng, {} quyền đặt lệnh",
  "The send may have reached the venue.": "Lệnh có thể đã tới sàn.",
  "{n} proposal already being confirmed is not stopped: {}": "{} đề xuất đang được xác nhận chưa bị dừng: {}",
  "{n} proposals already being confirmed are not stopped: {}": "{} đề xuất đang được xác nhận chưa bị dừng: {}",
  "No grant was revoked. It may have ended already.": "Không có quyền nào bị thu hồi. Có thể nó đã hết hạn.",
  // Setup: the buttons that open the system dialogs and the words of the program field.
  "Browse": "Chọn",
  "Type the path of the vth program. Run which vth in a terminal to find it.": "Hãy nhập đường dẫn của chương trình vth. Chạy which vth trong terminal để tìm.",
};
