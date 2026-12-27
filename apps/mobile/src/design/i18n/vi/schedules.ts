// Schedules: the list, the runs, one schedule, the form, and how a trigger reads.

/** "Every Monday, Wednesday and Friday at 09:00": one pattern for each set of days, Monday first. */
const DAYS = [
  ["Monday", "thứ Hai"],
  ["Tuesday", "thứ Ba"],
  ["Wednesday", "thứ Tư"],
  ["Thursday", "thứ Năm"],
  ["Friday", "thứ Sáu"],
  ["Saturday", "thứ Bảy"],
  ["Sunday", "Chủ nhật"],
] as const;

const joined = (names: readonly string[], and: string): string =>
  names.length > 1 ? `${names.slice(0, -1).join(", ")} ${and} ${names.at(-1)}` : (names[0] ?? "");

const capital = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

const weekly = Array.from({ length: 2 ** DAYS.length - 1 }, (_, at): [string, string] => {
  const days = DAYS.filter((_, day) => ((at + 1) >> day) & 1);
  const english = joined(days.map(([name]) => name), "and");
  const vietnamese = joined(days.map(([, name]) => name), "và");
  return [`Every ${english} at {}`, `${capital(vietnamese)} hằng tuần lúc {}`];
});

/** When a schedule fires, as the server words it. */
const triggers: [string, string][] = [
  ["Every minute", "Mỗi phút"],
  ["Every hour", "Mỗi giờ"],
  ["Every day", "Mỗi ngày"],
  ["Every {n} minutes", "Mỗi {} phút"],
  ["Every {n} hours", "Mỗi {} giờ"],
  ["Every {n} days", "Mỗi {} ngày"],
  ["Every day at {}", "Hằng ngày lúc {}"],
  ["Every weekday at {}", "Mỗi ngày làm việc lúc {}"],
  ["Every month on day {n} at {}", "Ngày {} hằng tháng lúc {}"],
  ["Once on {d} at {}", "Một lần vào {} lúc {}"],
  ...weekly,
];

/** A trigger, alone and after the bot's name (a subtitle). */
const named = triggers.flatMap(([english, vietnamese]): [string, string][] => [
  [english, vietnamese],
  [`{} · ${english}`, `{} · ${vietnamese}`],
]);

/** The marks of a timeline's row, counted ("2 OK, 1 Failed") and listed ("OK, Failed"). */
const MARKS = [
  ["OK", "OK", "OK"],
  ["Running", "đang chạy", "Đang chạy"],
  ["Failed", "lỗi", "Lỗi"],
  ["Timed out", "quá giờ", "Quá giờ"],
  ["Skipped", "bỏ qua", "Bỏ qua"],
  ["Upcoming", "sắp tới", "Sắp tới"],
] as const;

const marks = MARKS.flatMap(([english, counted, word]): [string, string][] => [
  [`{n} ${english}`, `{} ${counted}`],
  [`{}, {n} ${english}`, `{}, {} ${counted}`],
  [`{}, ${english}`, `{}, ${word}`],
  [`${english}, {d}`, `${word}, {}`],
]);

export const schedules: Readonly<Record<string, string>> = {
  ...Object.fromEntries(named),
  ...Object.fromEntries(marks),

  // the page
  "Schedule": "Lịch chạy",
  "{n} schedule · {n} active": "{} lịch chạy · {} đang dùng",
  "{n} schedules · {n} active": "{} lịch chạy · {} đang dùng",
  "New schedule": "Lịch mới",
  "Resume": "Tiếp tục",
  "Resume all": "Tiếp tục hết",
  "Run now": "Chạy ngay",
  "Run now {}": "Chạy ngay {}",
  "Edit {}": "Sửa {}",
  "{} is on": "{} đang bật",
  "Agent disabled": "Agent đang tắt",
  "All paused": "Tạm dừng hết",
  "Paused": "Đã tạm dừng",
  "Timed out": "Quá giờ",
  "Upcoming": "Sắp tới",
  "Schedules and runs": "Lịch chạy và lượt chạy",
  "Next run": "Lượt tới",
  "Next runs": "Các lượt tới",
  "Last run": "Lượt gần nhất",
  "Latest runs": "Lượt gần đây",
  ". Latest runs, oldest first: {}": ". Lượt gần đây, cũ nhất trước: {}",
  "Never run": "Chưa chạy lần nào",
  "Not scheduled": "Chưa có lượt tới",
  "Next:": "Lượt tới:",
  "Show more schedules ({n} of {n})": "Xem thêm lịch chạy ({}/{})",
  "Showing {n} of {n} schedules": "Đang hiện {}/{} lịch chạy",
  "Loading the schedules": "Đang tải lịch chạy",
  "The schedules did not load": "Không tải được lịch chạy",
  "The schedules could not be refreshed": "Không làm mới được lịch chạy",
  "No schedules yet": "Chưa có lịch chạy nào",
  "Create one with New schedule, or ask the chief of staff in chat.": "Tạo bằng nút Lịch mới, hoặc nhờ Chief of staff trong chat.",
  "Add, edit and delete schedules on the PC.": "Thêm, sửa và xóa lịch chạy trên PC.",
  "All schedules are paused.": "Mọi lịch chạy đang tạm dừng.",
  "Nothing fires until you resume.": "Không lịch nào chạy cho đến khi bạn tiếp tục.",
  "No scheduler is running, so schedules do not fire.": "Trình lập lịch không chạy, nên lịch chạy không được kích hoạt.",
  "Resume all schedules?": "Tiếp tục mọi lịch chạy?",
  "Fire times missed while paused follow each schedule's missed-run rule.": "Các lượt bị lỡ khi tạm dừng được xử lý theo quy tắc của từng lịch chạy.",
  "{} started a run": "{} đã bắt đầu một lượt chạy",
  "{} finished: {}": "{} đã xong: {}",
  "Its last run and next run are updated below.": "Lượt gần nhất và lượt tới đã cập nhật bên dưới.",

  // runs
  "Due (UTC)": "Đến hạn (UTC)",
  "Started (UTC)": "Bắt đầu (UTC)",
  "Duration": "Thời lượng",
  "Trigger": "Kích hoạt",
  "By hand": "Thủ công",
  "Schedule · {}": "Lịch chạy · {}",
  "By hand · {}": "Thủ công · {}",
  "{} · Schedule": "{} · Lịch chạy",
  "{} · By hand": "{} · Thủ công",
  "{} · Schedule · {}": "{} · Lịch chạy · {}",
  "{} · By hand · {}": "{} · Thủ công · {}",
  "The one before was still running": "Lượt trước vẫn đang chạy",
  "Missed while the PC was off": "Bị lỡ do PC tắt",
  "Open chat": "Mở chat",
  "Open chat of {}, {d}": "Mở chat của {}, {}",
  "of {}, {d}": "của {}, {}",
  "Open its chat": "Mở chat của lượt này",
  "Open the schedule {}": "Mở lịch chạy {}",
  "Range": "Khoảng",
  "{n} hours": "{} giờ",
  "{n} days": "{} ngày",
  "Its runs on a timeline": "Dòng thời gian của lịch chạy này",
  "Key to the marks": "Chú giải ký hiệu",
  "No runs": "Không có lượt chạy",
  "now": "bây giờ",
  "Times are UTC.": "Giờ theo UTC.",
  "Runs show here once a schedule exists.": "Lượt chạy hiện ở đây khi đã có lịch chạy.",
  "{n} run · {n} failed or timed out": "{} lượt chạy · {} lỗi hoặc quá giờ",
  "{n} runs · {n} failed or timed out": "{} lượt chạy · {} lỗi hoặc quá giờ",
  "Showing {n} of {n} runs": "Đang hiện {}/{} lượt chạy",
  "Loading the runs": "Đang tải lượt chạy",
  "The runs did not load": "Không tải được lượt chạy",

  // one schedule
  "Loading the schedule": "Đang tải lịch chạy",
  "The schedule did not load": "Không tải được lịch chạy",
  "It has not run yet.": "Chưa chạy lần nào.",
  "Run now was refused": "Lệnh Chạy ngay bị từ chối",
  "Running now": "Đang chạy",
  "Keep this page open until the run finishes; leaving stops it.": "Giữ trang này mở đến khi chạy xong; rời trang sẽ dừng lượt chạy.",
  "A new one each run": "Mỗi lượt một chat mới",
  "Timeout": "Giới hạn thời gian",
  "user": "người dùng",
  "Task": "Nhiệm vụ",
  "Delete schedule {}?": "Xóa lịch chạy {}?",
  "Run {} now?": "Chạy {} ngay?",
  "It opens a new chat with {} and runs the task now, as well as at its times.": "Mở một chat mới với {} và chạy nhiệm vụ ngay, ngoài các giờ đã đặt.",
  "Skip missed runs": "Bỏ qua lượt bị lỡ",
  "Run once when the PC is back, within {n} h": "Chạy một lần khi PC bật lại, trong vòng {} giờ",
  "Run once when the PC is back, within {n} min": "Chạy một lần khi PC bật lại, trong vòng {} phút",
  "The agent's own": "Theo agent",

  // the form
  "Create": "Tạo",
  "Each run opens a new chat with the bot and sends this.": "Mỗi lượt mở một chat mới với bot và gửi nội dung này.",
  "Once": "Một lần",
  "Every": "Mỗi",
  "Repeats": "Lặp lại",
  "minutes": "phút",
  "hours": "giờ",
  "Unit": "Đơn vị",
  "Daily": "Hằng ngày",
  "Weekdays": "Ngày làm việc",
  "Weekly": "Hằng tuần",
  "Monthly": "Hằng tháng",
  "Mon": "T2",
  "Tue": "T3",
  "Wed": "T4",
  "Thu": "T5",
  "Fri": "T6",
  "Sat": "T7",
  "Sun": "CN",
  "Date and time": "Ngày giờ",
  "Day of the month": "Ngày trong tháng",
  "Time": "Thời gian",
  "Time zone": "Múi giờ",
  "At least {n} minutes.": "Tối thiểu {} phút.",
  "The next runs show here when the time is complete.": "Các lượt tới hiện ở đây khi nhập đủ thời gian.",
  "Working out the next runs": "Đang tính các lượt tới",
  "Next runs: {}": "Các lượt tới: {}",
  "Start paused": "Tạo ở trạng thái tạm dừng",
  "Give the schedule a name.": "Đặt tên cho lịch chạy.",
  "An interval is at least {n} minutes.": "Chu kỳ tối thiểu là {} phút.",
  "Say when it runs.": "Cho biết khi nào chạy.",

  // what the server refuses or reports
  "an interval is from 5 minutes to 30 days": "chu kỳ từ 5 phút đến 30 ngày",
  "the day of the month is from 1 to 31": "ngày trong tháng từ 1 đến 31",
  "time zone {} is not known; use a name such as Asia/Ho_Chi_Minh or UTC": "không rõ múi giờ {}; dùng tên như Asia/Ho_Chi_Minh hoặc UTC",
  "schedule '{}' of bot '{}' not found": "không tìm thấy lịch chạy '{}' của bot '{}'",
  "bot '{}' is already running a scheduled turn": "bot '{}' đang chạy một lượt theo lịch",
  "the time of this one-time schedule has passed; set a new one with: {}": "thời điểm của lịch chạy một lần này đã qua; đặt thời điểm mới bằng: {}",
  "The harness exited with code {n}.": "Harness thoát với mã {}.",
  "The run took longer than {n} minutes and was stopped.": "Lượt chạy quá {} phút nên đã bị dừng.",
};
