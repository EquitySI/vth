// The workspace (sidebar, top bar, jobs, halt, toasts), the system menu, the app shell and the Bot Dock.
export const shell: Readonly<Record<string, string>> = {
  // loading
  "Updating": "Đang cập nhật",
  // sidebar and views
  "Accounts": "Tài khoản",
  "Positions": "Vị thế",
  "Loading bots": "Đang tải bot",
  "Bots did not load": "Không tải được bot",
  "Show {n} more bots": "Xem thêm {} bot",
  "Schedule": "Lịch chạy",
  "Schedule:": "Lịch chạy:",
  "Paused": "Đã tạm dừng",
  "due": "đến hạn",
  "now": "bây giờ",
  "in {n}m": "sau {}m",
  "in {n}h": "sau {}h",
  "in {n}d": "sau {}d",

  // top bar
  "Cannot reach the server.": "Không kết nối được server.",
  "What you see is from before it stopped. Check that vth is running on the PC.": "Bạn đang xem dữ liệu từ trước khi nó ngừng. Kiểm tra xem vth có đang chạy trên PC không.",
  "connectors accounts: timed out": "connectors accounts: quá giờ",
  "running": "đang chạy",
  "paused": "đã tạm dừng",
  "stopped": "đã dừng",

  // counts of alerts and accounts
  "Info": "Thông tin",
  "Critical": "Nghiêm trọng",
  "critical": "nghiêm trọng",
  "warning": "cảnh báo",
  "info": "thông tin",
  "unread": "chưa đọc",

  // jobs
  "Loading jobs": "Đang tải tác vụ",
  "Jobs did not load": "Không tải được tác vụ",
  "No jobs.": "Không có tác vụ.",
  "Queued": "Đang chờ",
  "Cancelled": "Đã hủy",
  "Cancel {}": "Hủy {}",
  "Open {}": "Mở {}",
  "Open {} on {}": "Mở {} trên {}",
  "{} progress": "Tiến độ {}",
  "· {}": "· {}",
  "dataset {} has no bars after {d}": "dataset {} không có bar sau {}",

  // halt
  "Halt an account": "Halt một tài khoản",
  "{n} halted": "{} đã Halt",
  "Halted: {}": "Đã Halt: {}",
  "Halt {}?": "Halt {}?",
  "Halting...": "Đang Halt...",
  "{} was not halted": "Chưa Halt được {}",
  "The halt of {} is not confirmed": "Chưa xác nhận được Halt của {}",
  "The connection to the PC was lost.": "Mất kết nối tới PC.",
  "The connection to the PC was lost. The PC did not confirm the halt, so it may still be trading. If it keeps failing, halt it at the PC.": "Mất kết nối tới PC. PC chưa xác nhận Halt nên có thể vẫn đang giao dịch. Nếu vẫn lỗi, hãy Halt ngay trên PC.",
  "New orders stop until someone resumes it on the PC.": "Lệnh mới bị dừng cho đến khi có người tiếp tục tài khoản trên PC.",
  "Orders already open stay on the book. Cancelling them at the PC still works. This is a live account: real money.": "Lệnh đang mở vẫn nằm trên sổ lệnh. Vẫn hủy được chúng tại PC. Đây là tài khoản live: tiền thật.",
  "Orders already open stay on the book. Cancelling them at the PC still works. This is a sandbox account: test money.": "Lệnh đang mở vẫn nằm trên sổ lệnh. Vẫn hủy được chúng tại PC. Đây là tài khoản sandbox: tiền thử.",
  "The PC did not answer. Is vth running on the PC? Start it with vth serve, then try again. It may still be trading. If it keeps failing, halt it at the PC.": "PC không phản hồi. vth có đang chạy trên PC không? Khởi động bằng vth serve rồi thử lại. Tài khoản có thể vẫn đang giao dịch. Nếu vẫn lỗi, hãy Halt tại PC.",

  // toasts and the alert beside the list (the alerts' own words are in home.ts)
  "and {n} more": "và {} nữa",
  "Warning: {}": "Cảnh báo: {}",
  "Critical: {}": "Nghiêm trọng: {}",
  "Time": "Thời gian",
  "halted from work phone": "Halt từ điện thoại công việc",
  "{} ({n} min ago)": "{} ({} phút trước)",

  // app shell
  "See all": "Xem tất cả",
  "runs": "lượt chạy",
  "Checking": "Đang kiểm tra",
  "Reconnecting": "Đang kết nối lại",
  "Unreachable": "Không kết nối được",
  "Reconnecting to {}...": "Đang kết nối lại {}...",
  "Cannot reach {} at {}": "Không kết nối được {} tại {}",
  "Loading Home": "Đang tải Trang chủ",

  // Bot Dock
  "Session": "Phiên",
  "Open in Chat": "Mở trong Chat",
  "Ask {}": "Hỏi {}",
  "One page goes with each message": "Mỗi tin nhắn kèm một trang",
  "Harness and model": "Harness và model",
  "Loading messages": "Đang tải tin nhắn",
  "The dock did not load": "Không tải được dock",
  "Ready to chat with {}": "Sẵn sàng chat với {}",
  "{}, now": "{}, bây giờ",
  "Today": "Hôm nay",
  "Yesterday": "Hôm qua",
  "You, {}": "Bạn, {}",
  "Sent with this message:": "Gửi kèm tin nhắn này:",
  "{n} bytes to {} · nothing redacted": "{} byte gửi tới {} · không che gì",
};
