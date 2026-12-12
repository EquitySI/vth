// Words of the bots screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const bots: Readonly<Record<string, string>> = {
  // Enable and Disable (Spec 31 section 7.3): the PC turns a bot on or off from its page
  "Enable": "Bật",
  "Disable": "Tắt",
  "{} was not changed": "Chưa đổi được {}",
  "A bot that is off cannot be chatted with, and its schedules do not fire. Turn it on with Enable.": "Bot đang tắt thì không chat được và lịch chạy của nó không được kích hoạt. Bật lại bằng nút Bật.",
  // the Delete bot dialog: what it says follows the "Delete for good" box (QA-05 N-05)
  "The bot directory moves to bots/.trash. Its chats stay.": "Thư mục của bot được chuyển vào bots/.trash. Các chat của nó vẫn còn.",
  "The bot directory is removed from the disk. Its chats stay.": "Thư mục của bot bị xóa khỏi ổ đĩa. Các chat của nó vẫn còn.",
  "The directory is removed from the disk and cannot be brought back. The chats still stay.": "Thư mục bị xóa khỏi ổ đĩa và không thể khôi phục. Các chat vẫn còn.",
  "Delete {}?": "Xóa {}?",
  "Delete bot": "Xóa bot",
  "Delete for good": "Xóa hẳn",
  "The bot was not deleted": "Chưa xóa được bot",
  // what `bots edit` cannot do
  "A bot's own harness cannot be cleared here. Pick another harness.": "Không thể bỏ harness riêng của bot ở đây. Hãy chọn harness khác.",
};
