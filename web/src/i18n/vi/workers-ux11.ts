// The Vietnamese of the worker, job and device pages added for UX11-31: the probe step and its answers, the name
// field, rename, facts and spool as of the last check, reconnecting, versions in words, a job's starts, log and
// hash, and a device's refusal.
export const workersUx11: Readonly<Record<string, string>> = {
  // Adding a worker: the probe, the name and the refusals with their next step.
  "Type the address, the code and the fingerprint the worker printed. Check dials only that address, trusts only a certificate with that fingerprint and reads who answers. Nothing is stored yet.":
    "Nhập địa chỉ, mã và fingerprint mà worker đã in ra. Kiểm tra chỉ gọi đúng địa chỉ đó, chỉ tin chứng chỉ có fingerprint đó và đọc xem ai trả lời. Chưa có gì được lưu.",
  "Check needs all three: an address, the 8-character code and the fingerprint.": "Kiểm tra cần đủ cả ba: địa chỉ, mã 8 ký tự và fingerprint.",
  "Scope and name": "Phạm vi và tên",
  "4. Scope and name": "4. Phạm vi và tên",
  "Host name": "Tên máy",
  "Node id": "Mã nút",
  "valid for {}": "còn hiệu lực {}",
  "Stop: do not continue": "Dừng lại: đừng tiếp tục",
  "From its host name, {}. It names the worker in lists, placement lines and vth nodes.":
    "Lấy từ tên máy, {}. Tên này gọi worker trong danh sách, dòng đặt tác vụ và vth nodes.",
  "The worker at {} answered with this fingerprint. Compare it, row by row, with the one on the worker's console. Go on only if every group is the same.":
    "Worker tại {} đã trả lời bằng fingerprint này. So sánh từng dòng với fingerprint trên console của worker. Chỉ tiếp tục khi mọi nhóm đều giống nhau.",
  "The computer at {} answered with another certificate than the fingerprint you typed. Read the fingerprint again on the worker's console. If it is the one typed, something else may be answering there. Nothing was stored. Check the address and the network, then start again.":
    "Máy tại {} đã trả lời bằng một chứng chỉ khác với fingerprint bạn nhập. Đọc lại fingerprint trên console của worker. Nếu đúng là fingerprint đã nhập, có thể một máy khác đang trả lời ở đó. Không có gì được lưu. Kiểm tra địa chỉ và mạng, rồi bắt đầu lại.",
  "The main stored its token and pinned its fingerprint. It reads what {} has ready (datasets and plugins) at its next check, within 30 s.":
    "Máy chính đã lưu token và ghim fingerprint của nó. Máy chính đọc những gì {} có sẵn (bộ dữ liệu và plugin) ở lần kiểm tra kế tiếp, trong vòng 30 giây.",
  "The code is wrong": "Mã sai",
  "The code was used already": "Mã đã được dùng rồi",
  "A code works once. Make a new one at the worker's console with vth nodes pair-code, then type it here.":
    "Mỗi mã chỉ dùng được một lần. Tạo mã mới trên console của worker bằng vth nodes pair-code, rồi nhập vào đây.",
  "Too many wrong codes: wait {}": "Quá nhiều mã sai: chờ {}",
  "The worker stops taking codes for a while after wrong ones, so a code cannot be guessed. Check is off until the wait ends.":
    "Worker ngừng nhận mã một lúc sau các mã sai, để không ai đoán được mã. Kiểm tra bị tắt cho đến khi hết thời gian chờ.",
  "The worker takes a code again in {n} s. The limit keeps a code from being guessed.":
    "Worker nhận mã lại sau {} giây. Giới hạn này giữ cho mã không bị đoán ra.",
  "You may check a code again": "Bạn có thể kiểm tra mã lại",
  "That name is taken": "Tên đó đã có người dùng",
  "Two workers of this main never share a name: it names the worker in lists, placement lines and vth nodes. Type another name.":
    "Hai worker của máy chính này không bao giờ trùng tên: tên gọi worker trong danh sách, dòng đặt tác vụ và vth nodes. Hãy nhập tên khác.",
  "Its node id is the same as this main's: it looks like a cloned machine. Give it a new node identity at its own console, then make a new code there and start again.":
    "Mã nút của nó trùng với mã nút của máy chính này: có vẻ là máy được sao chép. Cấp cho nó một danh tính nút mới tại console của chính nó, rồi tạo mã mới ở đó và bắt đầu lại.",
  "Its node id is the same as {}'s: it looks like a cloned machine. Give it a new node identity at its own console, then make a new code there and start again.":
    "Mã nút của nó trùng với mã nút của {}: có vẻ là máy được sao chép. Cấp cho nó một danh tính nút mới tại console của chính nó, rồi tạo mã mới ở đó và bắt đầu lại.",
  "Next step command": "Lệnh cho bước tiếp theo",
  "Next: {}": "Tiếp theo: {}",
  "at this worker's own console": "tại console của chính worker này",
  "at {}'s own console, the main": "tại console của chính {}, máy chính",
  "Update this side: {}.": "Cập nhật phía này: {}.",
  "{}, the main": "{}, máy chính",
  // A worker as of its last check: reconnecting, facts, spool and versions in words.
  "try {n} of {n}": "lần thử {} trên {}",
  "no answer: try {n} of {n}": "không trả lời: lần thử {} trên {}",
  "as of {}": "tính đến {}",
  "{}, as of {}": "{}, tính đến {}",
  "As of {}, unverifiable now: version {}, {}, {}": "Tính đến {}, hiện không xác minh được: phiên bản {}, {}, {}",
  "Result spool": "Spool kết quả",
  "Spool of {}": "Spool của {}",
  "{} of {}": "{} trên {}",
  "{} waiting ({} spool)": "{} đang chờ (spool {})",
  "{} waiting ({} spool), as of {}": "{} đang chờ (spool {}), tính đến {}",
  "{} keeps the results of jobs it finished while the main was away in a bounded spool. They are sent when the main reaches it again: the main checks each hash and imports them into its runs.":
    "{} giữ kết quả của các tác vụ đã chạy xong khi máy chính vắng mặt trong một spool có giới hạn. Chúng được gửi khi máy chính kết nối lại: máy chính kiểm tra từng hash và nhập chúng vào các lượt chạy.",
  "{} finished jobs while the main was away and its spool is full. It takes jobs again once the main has imported them and there is room.":
    "{} đã chạy xong các tác vụ khi máy chính vắng mặt và spool của nó đã đầy. Nó nhận tác vụ lại khi máy chính đã nhập chúng và còn chỗ trống.",
  "speaks protocol {n}": "dùng giao thức {}",
  "speaks protocols {n} to {n}": "dùng giao thức {} đến {}",
  "protocol {n}": "giao thức {}",
  "protocols {n} to {n}": "giao thức {} đến {}",
  "that speak protocol {n}": "dùng giao thức {}",
  "that speak protocols {n} to {n}": "dùng giao thức {} đến {}",
  "vth {}, which speaks {}": "vth {}, dùng {}",
  "{}, the same as the main": "{}, giống máy chính",
  "{}, older than the main's {}": "{}, cũ hơn bản {} của máy chính",
  "{}, newer than the main's {}": "{}, mới hơn bản {} của máy chính",
  "{} runs {}; {} runs vth {} and takes {}. No job is placed on it until they overlap.":
    "{} chạy {}; {} chạy vth {} và nhận {}. Không tác vụ nào được đặt lên nó cho đến khi hai bên khớp nhau.",
  "Adding, renaming and revoking workers is done in the main's web UI on the main itself, never from a remote.":
    "Thêm, đổi tên và thu hồi worker được làm trong giao diện web của máy chính, ngay trên máy chính, không bao giờ từ máy từ xa.",
  // A job: its starts, its log and the hash of its result.
  "{n} of {n} ({n} failed)": "{} trên {} ({} lần lỗi)",
  "Started {n} times and failed: stopped": "Đã khởi chạy {} lần và đều lỗi: đã dừng",
  "{} did not take it {n} times in a row: {}. No more start is tried. Fix the cause there, then retry.":
    "{} không nhận nó {} lần liên tiếp: {}. Không thử khởi chạy thêm. Sửa nguyên nhân ở đó, rồi chạy lại.",
  "checked: it matches what the worker sent": "đã kiểm tra: khớp với những gì worker đã gửi",
  "SHA-256": "SHA-256",
  // A device: its name, and one that dialed in and was refused.
  "Rename device": "Đổi tên thiết bị",
  "Device name": "Tên thiết bị",
  "1 to {n} characters. This is how the device is listed here and in the audit log.":
    "Từ 1 đến {} ký tự. Đây là tên thiết bị trong danh sách này và trong nhật ký kiểm toán.",
  "{n} active device, {n} revoked device": "{} thiết bị đang dùng, {} đã thu hồi",
  "{n} active device, {n} revoked devices": "{} thiết bị đang dùng, {} đã thu hồi",
  "This device was revoked on {}. Pair it again with a new code.": "Thiết bị này đã bị thu hồi ngày {}. Hãy ghép nối lại bằng mã mới.",
  Refused: "Bị từ chối",
  "Refused {}": "Bị từ chối {}",
  "It dialed in and was told: {}": "Nó đã gọi vào và được trả lời: {}",
  "It was told: {} Nothing it sends is taken.": "Nó được trả lời: {} Không nhận gì nó gửi.",
  "{} dialed in {} and was refused": "{} đã gọi vào {} và bị từ chối",
  "{}, when it dialed in with its old token": "{}, khi nó gọi vào bằng token cũ",
  "{}; dialed in {} and was refused": "{}; đã gọi vào {} và bị từ chối",
};
