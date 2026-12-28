// Words of the devices screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const devices: Readonly<Record<string, string>> = {
  "It is signed out on its next request, and anything it is running stops within 2 s. This cannot be undone.":
    "Thiết bị bị đăng xuất ở yêu cầu kế tiếp, và mọi thứ nó đang chạy dừng trong vòng 2 giây. Không thể hoàn tác.",
  "Link copied": "Đã sao chép link",
  "That did not work": "Không thực hiện được",
  "The link is on the clipboard. The code is never copied: read it out or type it.":
    "Link đã nằm trong clipboard. Mã không bao giờ được sao chép: hãy đọc to hoặc gõ mã.",
  "To use the phone again, pair it with a new code.": "Để dùng lại điện thoại, hãy ghép lại bằng mã mới.",
  "VPN": "VPN",
  "A code works once and for 5 minutes.": "Mỗi mã dùng được một lần và trong 5 phút.",
  "A laptop uses this workspace in its browser through the remote server. Run backtests, optimizations and data downloads, control paper trading and schedules, halt an account, and read what a phone reads. It never runs live trading, sees account keys or manages devices.": "Laptop dùng không gian làm việc này trong trình duyệt qua máy chủ từ xa. Chạy backtest, tối ưu hóa và tải dữ liệu, điều khiển paper trading và lịch chạy, dừng một tài khoản, và xem những gì điện thoại xem được. Nó không bao giờ chạy live trading, xem khóa tài khoản hay quản lý thiết bị.",
  "Certificate fingerprint": "Dấu vân tay chứng chỉ",
  "Code, typed in the laptop's browser":
    "Mã, nhập trong trình duyệt của laptop",
  "On the laptop, open the address in a browser. It shows a sign-in page: type the code there.": "Trên laptop, mở địa chỉ trong trình duyệt. Trang đăng nhập hiện ra: nhập mã ở đó.",
  "Laptop": "Laptop",
  "Pair a laptop": "Ghép laptop",
  "Paired: {}": "Đã ghép: {}",
  "Run backtests, optimizations and data downloads, control paper trading and schedules, halt an account, and read what a phone reads. It never runs live trading, sees account keys or manages devices.": "Chạy backtest, tối ưu hóa và tải dữ liệu, điều khiển paper trading và lịch chạy, dừng một tài khoản, và xem những gì điện thoại xem được. Nó không bao giờ chạy live trading, xem khóa tài khoản hay quản lý thiết bị.",
  "The laptop's browser shows the workspace now. It never runs live trading, sees account keys or manages devices.":
    "Trình duyệt của laptop đã hiện không gian làm việc. Nó không bao giờ chạy live trading, xem khóa tài khoản hay quản lý thiết bị.",
  "The certificate is self-signed, so the browser warns once. Before you go on, check that the fingerprint in the browser's certificate details is the one above.":
    "Chứng chỉ tự ký nên trình duyệt cảnh báo một lần. Trước khi tiếp tục, hãy kiểm tra dấu vân tay trong chi tiết chứng chỉ của trình duyệt trùng với dấu vân tay ở trên.",
  "Time left for this laptop code": "Thời gian còn lại của mã laptop này",
  "Waiting for the laptop": "Đang chờ laptop",
  "Waiting for the laptop.": "Đang chờ laptop.",
  "Worker": "Worker",

  // the design's devices of UX-10: kinds of device, scopes, and a remote's read-only view
  // Devices: the list
  "Pair a new device": "Ghép thiết bị mới",
  "No devices paired": "Chưa ghép thiết bị nào",
  "Pair a laptop to run research from it, a phone to watch runs and paper trading, or the desktop app on another PC. This main shows a code; the new device types it.":
    "Ghép laptop để chạy nghiên cứu từ đó, điện thoại để theo dõi các lượt chạy và paper trading, hoặc app máy tính trên PC khác. Máy chính này hiện một mã; thiết bị mới nhập mã đó.",
  "{} No laptop, phone or desktop app is paired with {} yet.": "{} Chưa có laptop, điện thoại hay app máy tính nào được ghép với {}.",
  "Revoked devices": "Thiết bị đã thu hồi",
  "A revoked device keeps nothing: to use it again, pair it with a new code.":
    "Thiết bị đã thu hồi không giữ lại gì: muốn dùng lại, hãy ghép bằng mã mới.",
  "Idle limit": "Giới hạn không dùng",
  "Revoked after {n} days without a request": "Bị thu hồi sau {} ngày không có yêu cầu",
  "expires in {n} days": "hết hạn sau {} ngày",
  "expires in {n} day": "hết hạn sau {} ngày",
  "expires now": "hết hạn ngay",
  "{n} device": "{} thiết bị",
  "operator": "operator",
  "mobile": "mobile",

  // the remote
  "Seen from {}: this list is read only. Pairing, renaming and revoking devices is done in the main's web UI on {} itself, never from a remote.":
    "Xem từ {}: danh sách này chỉ để đọc. Ghép, đổi tên và thu hồi thiết bị được làm trong giao diện web của máy chính trên chính {}, không bao giờ từ máy từ xa.",
  "Revoke: {}": "Thu hồi: {}",

  // a row
  "Label": "Nhãn",
  "revoked in {n} days if it stays idle": "bị thu hồi sau {} ngày nếu vẫn không dùng",
  "revoked in {n} day if it stays idle": "bị thu hồi sau {} ngày nếu vẫn không dùng",
  "May": "Được phép",
  "Revoking ends its streams and the links it made.": "Thu hồi sẽ đóng các luồng của nó và các liên kết nó đã tạo.",
  "To use the {} again, pair it with a new code.": "Muốn dùng lại {}, hãy ghép bằng mã mới.",
  "It is signed out on its next request, and anything it is running stops within {n} s. This cannot be undone.":
    "Thiết bị bị đăng xuất ở yêu cầu kế tiếp, và mọi thứ nó đang chạy dừng trong vòng {} giây. Không thể hoàn tác.",

  // pairing: the kind
  "What will you pair?": "Bạn sẽ ghép thiết bị gì?",
  "Kind of device": "Loại thiết bị",
  "The kind decides what the device may do. It cannot be widened later.": "Loại thiết bị quyết định thiết bị được làm gì. Không thể mở rộng sau này.",
  "Laptop, scope operator": "Laptop, phạm vi quyền operator",
  "Phone, scope mobile": "Điện thoại, phạm vi quyền mobile",
  "Desktop app, scope operator": "App máy tính, phạm vi quyền operator",
  "Opens this main's web address in its browser and types the code there.": "Mở địa chỉ web của máy chính này trong trình duyệt và nhập mã ở đó.",
  "Opens the link or the app, then types the code.": "Mở link hoặc app, rồi nhập mã.",
  "The desktop app on another PC becomes a remote of this main: type the address and the code in it.":
    "App máy tính trên PC khác trở thành máy từ xa của máy chính này: nhập địa chỉ và mã trong app đó.",
  "Scope it gets": "Phạm vi quyền được cấp",
  "A {} may": "Một {} được phép",
  "This {} may": "{} này được phép",
  "Make a code": "Tạo mã",
  "Too many tries: wait {n} s": "Thử quá nhiều lần: chờ {} giây",
  "Wrong codes were typed on a device, or codes were made too often. The main takes no new code until the wait is over; then make a new code.":
    "Đã nhập sai mã trên một thiết bị, hoặc tạo mã quá dày. Máy chính không nhận mã mới cho đến khi hết thời gian chờ; sau đó hãy tạo mã mới.",

  // the scopes
  "Research and paper; never live, keys or devices": "Nghiên cứu và paper; không bao giờ live, khóa hay thiết bị",
  "Watch and halt; starts nothing": "Theo dõi và halt; không khởi chạy gì",
  "Run backtests and optimizations": "Chạy backtest và tối ưu",
  "Start and stop paper trading": "Bật và tắt paper trading",
  "Make and change schedules": "Tạo và sửa lịch chạy",
  "Halt an account (connectors halt)": "Halt một tài khoản (connectors halt)",
  "Run live trading": "Chạy giao dịch live",
  "See or change accounts and keys": "Xem hay sửa tài khoản và khóa",
  "Pair, revoke or manage devices and workers": "Ghép, thu hồi hay quản lý thiết bị và worker",
  "Watch runs, paper trading and alerts": "Theo dõi các lượt chạy, paper trading và cảnh báo",
  "Backtest, optimize or download data": "Backtest, tối ưu hay tải dữ liệu",
  "Start paper or run live": "Bật paper hay chạy live",
  "Plugins, devices or workers": "Plugin, thiết bị hay worker",

  // pairing: the code
  "Pair a {}": "Ghép {}",
  "Address to open on the laptop": "Địa chỉ cần mở trên laptop",
  "Address to type in the desktop app": "Địa chỉ cần nhập trong app máy tính",
  "On the laptop, open this address in its browser. {} shows its pairing page there: compare the fingerprint, then type the code.":
    "Trên laptop, mở địa chỉ này trong trình duyệt. {} hiện trang ghép nối ở đó: so khớp fingerprint, rồi nhập mã.",
  "In the desktop app on the other PC, choose Pair with a main, type this address, compare the fingerprint, then type the code.":
    "Trong app máy tính trên PC kia, chọn Ghép với máy chính, nhập địa chỉ này, so khớp fingerprint, rồi nhập mã.",
  "Copy the address": "Sao chép địa chỉ",
  "The address is on the clipboard. The code is never copied: read it out or type it.":
    "Địa chỉ đã ở trong clipboard. Mã không bao giờ được sao chép: hãy đọc to hoặc nhập tay.",
  "Change kind": "Đổi loại",
  "Code, typed on the {}": "Mã, nhập trên {}",
  "Less than a minute left": "Còn chưa đến một phút",
  "Make a new code": "Tạo mã mới",
  "A code works once and for {n} minutes. The {} stays the same; make a new code and type that one.":
    "Mỗi mã dùng một lần và trong {} phút. {} vẫn giữ nguyên; hãy tạo mã mới và nhập mã đó.",
  "Fingerprint of {}'s certificate": "Fingerprint chứng chỉ của {}",
  "Compare this on the new device: its pairing screen shows the fingerprint it reached. Pair only if every group is the same.":
    "So khớp trên thiết bị mới: màn hình ghép nối của nó hiện fingerprint nó đã kết nối tới. Chỉ ghép khi mọi nhóm đều giống nhau.",
  "No certificate fingerprint to compare: this address is plain HTTP. Use a VPN address.":
    "Không có fingerprint chứng chỉ để so khớp: địa chỉ này là HTTP thường. Hãy dùng địa chỉ VPN.",
  "Waiting for the {}": "Đang chờ {}",
  "Waiting for the {}. The list below refreshes every {n} s.": "Đang chờ {}. Danh sách bên dưới làm mới mỗi {} giây.",
  "Pair another device": "Ghép thiết bị khác",
  "The code is used. The {} works as a remote of {} now, with the scope operator. If this was not you, revoke it here: it stops working at once.":
    "Mã đã được dùng. {} giờ là máy từ xa của {}, với phạm vi quyền operator. Nếu không phải bạn, hãy thu hồi ở đây: nó ngừng hoạt động ngay.",
  "laptop": "laptop",
  "phone": "điện thoại",
  "desktop app": "app máy tính",
  "Phone": "Điện thoại",

  // the laptop's pairing page
  "Pair this laptop": "Ghép laptop này",
  "Pair this laptop with {}": "Ghép laptop này với {}",
  "This browser has no token for the main yet. Pair it once; then it opens the main as a remote.":
    "Trình duyệt này chưa có token của máy chính. Ghép một lần; sau đó nó mở máy chính như một máy từ xa.",
  "Asking the main who it is": "Đang hỏi máy chính là máy nào",
  "Loading the pairing form": "Đang tải biểu mẫu ghép nối",
  "The main does not answer": "Máy chính không trả lời",
  "No answer.": "Không có trả lời.",
  "Check that vth serve --remote runs on the main and that this laptop is on the same network or VPN.":
    "Kiểm tra vth serve --remote có đang chạy trên máy chính và laptop này có cùng mạng hoặc VPN.",
  "On {} itself, open Devices and press Pair a new device, Laptop. It shows its certificate's fingerprint. Compare it, row by row, with the one this browser reached. Go on only if every group is the same.":
    "Trên chính {}, mở Thiết bị và bấm Ghép thiết bị mới, Laptop. Máy hiện fingerprint chứng chỉ của nó. So từng dòng với fingerprint trình duyệt này đã kết nối tới. Chỉ tiếp tục khi mọi nhóm đều giống nhau.",
  "Fingerprint this browser reached at {}": "Fingerprint trình duyệt này kết nối tới tại {}",
  "No fingerprint to compare": "Không có fingerprint để so khớp",
  "This address is plain HTTP, so nothing proves which machine answers. Use the main's VPN address.":
    "Địa chỉ này là HTTP thường, nên không gì chứng minh máy nào đang trả lời. Hãy dùng địa chỉ VPN của máy chính.",
  "You compared it with {}'s own console.": "Bạn đã so khớp với console của chính {}.",
  "Compare again": "So khớp lại",
  "Stop: do not pair": "Dừng lại: đừng ghép",
  "The fingerprint this browser reached at {} is not the one at {}'s own console. Something else may be answering at this address. Nothing was sent and no token was kept. Close this page, check the address and the network at {}, then open the address again.":
    "Fingerprint trình duyệt này kết nối tới tại {} không phải fingerprint trên console của {}. Có thể một máy khác đang trả lời ở địa chỉ này. Chưa gửi gì và không giữ token nào. Đóng trang này, kiểm tra địa chỉ và mạng tại {}, rồi mở lại địa chỉ.",
  "The fingerprint this browser reached (do not trust it)": "Fingerprint trình duyệt này kết nối tới (đừng tin nó)",
  "{n}. Type the code": "{}. Nhập mã",
  "Compare the fingerprint first: the code is typed only into a main you have checked.":
    "So khớp fingerprint trước: chỉ nhập mã vào máy chính bạn đã kiểm tra.",
  "On {}'s Devices page the code is shown in large type, ABCD-EFGH. It works once and for {n} minutes.":
    "Trên trang Thiết bị của {}, mã hiện chữ lớn, ABCD-EFGH. Mã dùng một lần và trong {} phút.",
  "{n} characters; the dash is added for you.": "{} ký tự; dấu gạch được thêm tự động.",
  "Name of this laptop": "Tên của laptop này",
  "How {} lists it under Devices.": "Tên {} dùng để liệt kê nó trong Thiết bị.",
  "Type the 8-character code shown on the main.": "Nhập mã 8 ký tự hiện trên máy chính.",
  "The code has {n} characters; this one has {n}.": "Mã có {} ký tự; mã này có {}.",
  "Pair is off for {n} s.": "Tạm khóa Ghép trong {} giây.",
  "Reload the page": "Tải lại trang",
  "{n} tries left before {} stops taking codes for a minute. Read the code again on {}'s Devices page.":
    "Còn {} lần thử trước khi {} ngừng nhận mã trong một phút. Đọc lại mã trên trang Thiết bị của {}.",
  "{n} try left before {} stops taking codes for a minute. Read the code again on {}'s Devices page.":
    "Còn {} lần thử trước khi {} ngừng nhận mã trong một phút. Đọc lại mã trên trang Thiết bị của {}.",
  "A code works once and for {n} minutes. On {}, press Make a new code and type the new one here.":
    "Mỗi mã dùng một lần và trong {} phút. Trên {}, bấm Tạo mã mới và nhập mã mới ở đây.",
  "{} takes no code until the wait is over. Then make a new code on {} and type it here.":
    "{} không nhận mã cho đến khi hết thời gian chờ. Sau đó tạo mã mới trên {} và nhập ở đây.",
  "You can try again now": "Bạn có thể thử lại",
  "Make a new code on {} and type it here.": "Tạo mã mới trên {} và nhập ở đây.",
  "Update this side: this page": "Cập nhật phía này: trang này",
  "Update this side: {}": "Cập nhật phía này: {}",
  "This page is version {n} and {} runs {n}: the tab was opened before {} was updated. Reload the page to get {}'s version, then pair. Nothing was paired.":
    "Trang này là phiên bản {} còn {} chạy {}: tab được mở trước khi {} cập nhật. Tải lại trang để có phiên bản của {}, rồi ghép. Chưa ghép gì.",
  "{} runs {n}, older than this page ({n}). Update vth on {}, then open this address again.":
    "{} chạy {}, cũ hơn trang này ({}). Cập nhật vth trên {}, rồi mở lại địa chỉ này.",
  "{} does not answer": "{} không trả lời",
  "Nothing was paired. Check that vth serve --remote still runs on {} and that this laptop is on the same network or VPN, then try again.":
    "Chưa ghép gì. Kiểm tra vth serve --remote vẫn chạy trên {} và laptop này cùng mạng hoặc VPN, rồi thử lại.",
  "This laptop is paired with {}": "Laptop này đã được ghép với {}",
  "{} lists it under Devices as {}. The token is kept in this browser for {} only and is never shown. The top bar reads Remote of {}.":
    "{} liệt kê nó trong Thiết bị với tên {}. Token được giữ trong trình duyệt này chỉ cho {} và không bao giờ hiện ra. Thanh trên cùng ghi Máy từ xa của {}.",
  "What this laptop may do": "Laptop này được làm gì",
  "It may": "Được phép",
  "Live trading, accounts and keys stay on {}. {} Pairing and revoking are done there.":
    "Giao dịch live, tài khoản và khóa ở lại trên {}. {} Ghép và thu hồi được làm ở đó.",
  "This page pairs a laptop's browser with the main. A phone pairs from the app: open the link the main shows.":
    "Trang này ghép trình duyệt của laptop với máy chính. Điện thoại ghép từ app: mở link máy chính hiện ra.",
  "A device is paired from the main it will trust, and revoked there. Open Devices on the PC.":
    "Thiết bị được ghép từ máy chính nó sẽ tin tưởng, và thu hồi ở đó. Mở Thiết bị trên PC.",

  // the desktop app as a remote of a main (DIST-07)
  "This app as a remote": "Ứng dụng này là máy từ xa",
  "Every command of this app runs on {}, as a device of the scope operator. Live trading, accounts, keys and devices stay at {}'s own console.":
    "Mọi lệnh của ứng dụng này chạy trên {}, như một thiết bị có scope operator. Giao dịch live, tài khoản, khóa và thiết bị vẫn ở màn hình của chính {}.",
  "Pinned fingerprint of {}'s certificate": "Dấu vân tay đã ghim của chứng chỉ {}",
  "This app is a remote of {}": "Ứng dụng này là máy từ xa của {}",
  "Devices are managed at the main's own console":
    "Thiết bị được quản lý tại màn hình của chính máy chính",
  "Pairing and revoking laptops, phones and desktop apps is done at {} itself, never from a remote.":
    "Ghép và thu hồi laptop, điện thoại và ứng dụng desktop được làm ngay tại {}, không bao giờ từ máy từ xa.",
  "Pair with a main": "Ghép với máy chính",
  "This app runs vth on this computer. Paired with a main, it runs every command there instead, as a remote. At the main's own console, open Devices, choose Pair a new device and then Desktop app: it shows the address, the fingerprint and a code.":
    "Ứng dụng này chạy vth trên máy này. Khi đã ghép với máy chính, nó chạy mọi lệnh ở đó, như một máy từ xa. Tại màn hình của chính máy chính, mở Thiết bị, chọn Ghép thiết bị mới rồi Ứng dụng desktop: màn hình hiện địa chỉ, dấu vân tay và một mã.",
  "Main's address": "Địa chỉ máy chính",
  "Fingerprint of the main's certificate": "Dấu vân tay chứng chỉ của máy chính",
  "Not needed for a main on this computer over http":
    "Không cần cho máy chính trên chính máy này qua http",
  "64 hex digits, as the main shows them; colons may stay":
    "64 chữ số hex, như máy chính hiện; có thể giữ dấu hai chấm",
  "Name of this computer": "Tên của máy này",
  "The main lists this computer by it": "Máy chính liệt kê máy này theo tên đó",
  "ABCD-EFGH, single use": "ABCD-EFGH, dùng một lần",
  "The app trusts only a main whose certificate has this fingerprint, and keeps the main's token in its own settings folder: no page ever sees it.":
    "Ứng dụng chỉ tin máy chính có chứng chỉ mang dấu vân tay này, và giữ token của máy chính trong thư mục cài đặt riêng: không trang nào thấy được nó.",
  "Not paired": "Chưa ghép",
  "Unpair": "Hủy ghép",
  "Unpaired": "Đã hủy ghép",
  "Unpair did not work": "Hủy ghép không thành công",
  "The main did not answer: this app forgot its token anyway. Revoke the device at the main's console too.":
    "Máy chính không trả lời: ứng dụng vẫn đã quên token. Hãy thu hồi thiết bị tại màn hình của máy chính nữa.",
  "Write the main's address as its console shows it: https://HOST:PORT.":
    "Nhập địa chỉ máy chính như màn hình của nó hiện: https://HOST:PORT.",
  "https://HOST:PORT, like https://100.101.102.103:8765.":
    "https://HOST:PORT, ví dụ https://100.101.102.103:8765.",
  "Write a name: the main lists this computer by it.": "Nhập tên: máy chính liệt kê máy này theo tên đó.",
  "At most 64 characters.": "Tối đa 64 ký tự.",
  "Main": "Máy chính",
  "Pairing, renaming and revoking devices is done in the main's web UI on the main itself, never from a remote. The main does not send its list of devices to a remote either.":
    "Việc ghép, đổi tên và thu hồi thiết bị làm trong giao diện web ngay trên máy chính, không bao giờ từ thiết bị từ xa. Máy chính cũng không gửi danh sách thiết bị cho thiết bị từ xa.",
};
