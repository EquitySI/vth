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
  "Switch harness": "Đổi harness",
  "Use as the agent's default": "Dùng làm mặc định của agent",
  "How did paper do overnight?": "Đêm qua paper chạy thế nào?",
  "Explain the drawdown of my last run": "Giải thích drawdown của lần chạy gần nhất",
  "What should I look at first today?": "Hôm nay tôi nên xem gì trước?",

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
  "Connection lost. The reply may still finish on the PC; pull to refresh.": "Mất kết nối. Câu trả lời có thể vẫn chạy xong trên PC; kéo xuống để làm mới.",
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
};
