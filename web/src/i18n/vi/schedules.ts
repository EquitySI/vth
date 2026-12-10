// Words of the schedules screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const schedules: Readonly<Record<string, string>> = {
  // The form shows a cron trigger by its words and offers no editor (D-133).
  "Set at the terminal. It stays as it is unless you pick another kind.": "Được đặt ở terminal. Giữ nguyên trừ khi bạn chọn loại khác.",
  // The runs board stops at 1,000 runs.
  "1,000 runs shown": "Hiển thị 1.000 lượt chạy",
  "No scheduled runs in the last 7 days.": "Không có lượt chạy theo lịch nào trong 7 ngày qua.",
  // The line above a chat a schedule opened.
  "Run of {}, {} UTC": "Lượt chạy của {}, {} UTC",
};
