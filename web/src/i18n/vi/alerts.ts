// Words of the alerts screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const alerts: Readonly<Record<string, string>> = {
  // the facts of a live session's alerts: why it waited, why it ended
  "The venue did not answer": "Venue không trả lời",
  "An order was not settled": "Một lệnh chưa rõ kết quả",
  "No new bar came": "Không có bar mới",
  "The account needed a sign-in": "Tài khoản cần đăng nhập",
  "The process of the session was gone": "Tiến trình của phiên đã mất",
  "The account is halted ({})": "Tài khoản đang bị halt ({})",
  "Its process was ended, or its request cannot be read ({})": "Tiến trình của phiên bị kết thúc, hoặc không đọc được yêu cầu của phiên ({})",
  "The account is not proved to be a demo account ({})": "Chưa chứng minh được đây là tài khoản demo ({})",
  "The clock of the PC does not fit the bars ({})": "Đồng hồ của PC không khớp với các bar ({})",
  "The result of an order is not known ({})": "Chưa biết kết quả của một lệnh ({})",
  "It crashed five times within an hour ({})": "Phiên bị crash năm lần trong một giờ ({})",
  "Bars failed in a row, or the venue gave no good answer ({})": "Nhiều bar liên tiếp bị lỗi, hoặc venue không trả lời đúng ({})",
  "An error the session does not go on after ({})": "Một lỗi khiến phiên không chạy tiếp ({})",
};
