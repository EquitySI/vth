// The open chat: its transcript, the rows of a turn, what a reply is drawn with, and the follow-ups. The words of the
// person, of an agent and of a tool are data and are not here; those of the PC's harnesses stay as they are.

export const chat: Readonly<Record<string, string>> = {
  // the transcript
  "Messages with {}": "Tin nhắn với {}",
  "Jump to latest": "Về tin mới nhất",
  "Show {n} earlier": "Hiện thêm {} tin cũ hơn",
  "{} replied": "{} đã trả lời",
  "{} replied to {}": "{} đã trả lời {}",
  "Stopped by you": "Bạn đã dừng",
  "Use as the agent's default": "Dùng làm mặc định của agent",

  // the thoughts
  "Thinking": "Đang suy nghĩ",
  "Thought": "Đã suy nghĩ",
  "Thought for {n} s": "Đã suy nghĩ {} giây",
  "Show all": "Hiện tất cả",
  "Show less": "Thu gọn",
  "of the thoughts": "phần suy nghĩ",
  "of the output": "phần kết quả",

  // the tool calls: what the agent did, in words
  "Ran a command": "Đã chạy một lệnh",
  "Read a file": "Đã đọc một tệp",
  "Edited a file": "Đã sửa một tệp",
  "Searched": "Đã tìm kiếm",
  "Opened a web page": "Đã mở một trang web",
  "Used a tool": "Đã dùng một công cụ",
  "Asked a helper agent": "Đã nhờ một agent phụ",
  "{n} tool calls": "{} lần dùng công cụ",
  "No output yet": "Chưa có kết quả",
  "The full input and output are on the PC.": "Toàn bộ đầu vào và kết quả nằm trên PC.",
  "The tool call failed.": "Công cụ bị lỗi.",
  "The agent did not answer.": "Agent không trả lời.",
  "a file on the PC": "một tệp trên PC",
  "a command on the PC": "một lệnh trên PC",

  // a message between two agents
  "Replied": "Đã trả lời",
  "{} to {}, sent": "{} gửi {}, đã gửi",
  "{} to {}, read": "{} gửi {}, đã đọc",
  "{} to {}, replied": "{} gửi {}, đã trả lời",
  "{} to {}, failed": "{} gửi {}, lỗi",
  "Open {}'s chat": "Mở chat của {}",

  // a turn that failed
  "Connection lost. The reply may still finish on the PC.": "Mất kết nối. Câu trả lời có thể vẫn chạy xong trên PC.",
  "The computer did not confirm this message. It may have arrived.": "Máy tính chưa xác nhận tin nhắn này. Có thể tin đã đến nơi.",
  "Unknown error": "Lỗi không rõ",
  "The reply did not come.": "Câu trả lời không đến.",
  "Not paired with a PC.": "Chưa ghép nối với PC.",
  "The harness could not answer.": "Harness không trả lời được.",

  // what a reply is drawn with
  "of the reply": "của câu trả lời",
  "of the code": "của đoạn mã",
  "Copy code": "Sao chép mã",
  "Code, {}": "Mã, {}",
  "Open it on the PC": "Hãy mở trên PC",
  "Picture: {}": "Ảnh: {}",
  "Chart: {}": "Biểu đồ: {}",
  "Chart of {}": "Biểu đồ của {}",
  "Show the chart as": "Hiển thị biểu đồ dưới dạng",
  "Point": "Điểm",
  "Sorts by this column": "Sắp xếp theo cột này",
  "Sorted ascending": "Đang xếp tăng dần",
  "Sorted descending": "Đang xếp giảm dần",
  "First {n} of {n} rows": "{} dòng đầu trong {} dòng",
  "All {n} rows": "Cả {} dòng",
  "Show all {n} rows": "Hiện cả {} dòng",
  "Show {n} rows": "Hiện {} dòng",
  "Show first {n} rows": "Chỉ hiện {} dòng đầu",
  "+{n} more": "+{} nữa",
  "Show fewer": "Hiện ít hơn",

  // the follow-ups that wait
  "Queued follow-ups ({n})": "Tin nhắn tiếp theo đang chờ ({})",
  "Paused: Send now or Resume": "Đã tạm dừng: chọn Gửi ngay hoặc Tiếp tục",
  "Send now": "Gửi ngay",
  "Edit follow-up {n}": "Sửa tin nhắn đang chờ {}",
  "Save follow-up {n}": "Lưu tin nhắn đang chờ {}",
  "Cancel the edit of follow-up {n}": "Hủy sửa tin nhắn đang chờ {}",
  "Remove follow-up {n}": "Gỡ tin nhắn đang chờ {}",
  "Send now: follow-up {n}": "Gửi ngay: tin nhắn đang chờ {}",

  // the header of the open chat
  "Switch chat": "Đổi chat",
  "Agent off": "Agent đang tắt",
  "Renew Home": "Làm mới Chat chính",
  "Starts Home again. It is never renamed or deleted.": "Mở lại Chat chính từ đầu. Chat này không đổi tên và không xóa được.",
  "Older chats": "Chat cũ hơn",

  // what the chat does, above the message box
  "A reply is being written in \"{}\".": "Đang có câu trả lời trong \"{}\".",
  "The computer does not answer. Your message waits here.": "Máy tính không trả lời. Tin nhắn của bạn chờ ở đây.",
  "A yes in this chat does not approve it. Do it yourself on the computer, or write below how to go on.":
    "Trả lời đồng ý trong chat này không phải là phê duyệt. Hãy tự làm trên máy tính, hoặc viết bên dưới cách làm tiếp.",
  "An agent that is off cannot be chatted with. Turn it on in its settings; its earlier messages stay here.":
    "Không chat được với agent đang tắt. Hãy bật trong cài đặt của agent; các tin nhắn trước vẫn ở đây.",

  // the message box
  "Queue": "Xếp hàng",
  "Mention {}": "Nhắc đến {}",

  // the questions: Delete and Renew Home
  "This removes the chat from the computer. It cannot be undone.": "Chat sẽ bị xóa khỏi máy tính. Không thể hoàn tác.",
  "This removes the chat and its {} from the computer. It cannot be undone.": "Chat và {} của nó sẽ bị xóa khỏi máy tính. Không thể hoàn tác.",
  "Renew the Home session of {}?": "Làm mới Chat chính của {}?",
  "The old Home is kept as \"Home until …\". The new Home is empty, and {} starts it fresh.": "Chat chính cũ được giữ với tên \"Chat chính đến …\". Chat chính mới còn trống, và {} bắt đầu lại từ đầu.",
  "A Home session is never deleted or renamed, only renewed.": "Chat chính không bao giờ bị xóa hay đổi tên, chỉ được làm mới.",
  "Home was not renewed": "Chưa làm mới được Chat chính",
  "The computer did not confirm the new Home": "Máy tính chưa xác nhận Chat chính mới",
  "The new title is not confirmed": "Chưa xác nhận được tên mới",
  "The computer may have it. Look in Chats before you try again.": "Máy tính có thể đã đổi. Hãy xem trong Chat trước khi thử lại.",
  "The delete is not confirmed": "Chưa xác nhận được việc xóa",
  "The chat may be gone. Look in Chats before you try again.": "Chat có thể đã bị xóa. Hãy xem trong Chat trước khi thử lại.",
  "It may have started. Look in Chats before you try again.": "Có thể đã bắt đầu. Hãy xem trong Chat trước khi thử lại.",
  "Update vth on the computer to do this from here.": "Hãy cập nhật vth trên máy tính để làm việc này từ đây.",
};
