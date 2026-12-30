// Words of the bots screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const bots: Readonly<Record<string, string>> = {
  // Enable and Disable (Spec 31 section 7.3): the PC turns a bot on or off from its page
  "Enable": "Bật",
  "Disable": "Tắt",
  "{} was not changed": "Chưa đổi được {}",
  "A bot that is off cannot be chatted with, and its schedules do not fire. Turn it on with Enable.": "Bot đang tắt thì không chat được và lịch chạy của nó không được kích hoạt. Bật lại bằng nút Bật.",
  // the Delete bot dialog: what it says follows the "Delete for good" box (QA-05 N-05)
  "Delete {}?": "Xóa {}?",
  // what `bots edit` cannot do
  "A bot's own harness cannot be cleared here. Pick another harness.": "Không thể bỏ harness riêng của bot ở đây. Hãy chọn harness khác.",
  // deleting an agent, and the departments
  "{}, with its memory and files, moves to the trash of this computer. Its chats are kept. Its schedules stop.": "{}, cùng bộ nhớ và tệp của nó, được chuyển vào thùng rác của máy này. Các chat của nó được giữ lại. Lịch của nó dừng.",
  "The agent was not deleted": "Chưa xóa được agent",
  "A department with no agents has no head to pick.": "Phòng ban chưa có agent thì chưa chọn được trưởng.",
  "Actions for {}": "Thao tác với {}",
  "Create department": "Tạo phòng ban",
  "Delete department": "Xóa phòng ban",
  "Leave them without a department": "Để chúng không thuộc phòng ban nào",
  "Loading the department": "Đang tải phòng ban",
  "Loading the departments": "Đang tải các phòng ban",
  "Lowercase letters, digits and hyphens. It cannot be changed later.": "Chữ thường, chữ số và dấu gạch nối. Sau này không đổi được.",
  "Move the agents to {}": "Chuyển các agent sang {}",
  "New department": "Phòng ban mới",
  "No head": "Không có trưởng",
  "The department has no agents. Deleting it removes the department only.": "Phòng ban không có agent nào. Xóa chỉ bỏ phòng ban.",
  "The department was not created": "Chưa tạo được phòng ban",
  "The department was not deleted": "Chưa xóa được phòng ban",
  "The department was not saved": "Chưa lưu được phòng ban",
  "What happens to its agents": "Các agent của nó sẽ ra sao",
  "What it is for": "Dùng để làm gì",
  "{n} bots": "{} bot",
  "{n} bot": "{} bot",
  "{} has {n} agents. The agents are not deleted.": "{1} có {2} agent. Các agent không bị xóa.",
  "{} has {n} agent. The agents are not deleted.": "{1} có {2} agent. Các agent không bị xóa.",
};
