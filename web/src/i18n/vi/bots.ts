// Words of the bots screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const bots: Readonly<Record<string, string>> = {
  // Enable and Disable (Spec 31 section 7.3): the PC turns a bot on or off from its page
  "Enable": "Bật",
  "Disable": "Tắt",
  "{} was not changed": "Chưa đổi được {}",
  "A bot that is off cannot be chatted with, and its schedules do not fire. Turn it on with Enable.": "Bot đang tắt thì không chat được và lịch chạy của nó không được kích hoạt. Bật lại bằng nút Bật.",
  // what `bots edit` cannot do
  "A bot's own harness cannot be cleared here. Pick another harness.": "Không thể bỏ harness riêng của bot ở đây. Hãy chọn harness khác.",
};
