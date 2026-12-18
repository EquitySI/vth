// Words of the strategies screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const strategies: Readonly<Record<string, string>> = {
  // the runs view of a strategy, which has no switch and no Start paper here
  "No account runs a version of {}.": "Chưa tài khoản nào chạy phiên bản của {}.",
  "No stage of @{n} yet.": "@{} chưa có giai đoạn nào.",
  // the switch dialog's blocks on the account detail: a sentence that stands before another one is looked up alone when the
  // text nodes are checked one by one; the whole sentence is the design catalog's
  "No earlier version to roll back to.": "Không có phiên bản trước để quay về.",
  "Roll back is off while a change waits for its bar.": "Không quay về được khi còn một thay đổi đang chờ đến bar.",
  // the words of a job that ends badly or was started in another window
  "The job failed.": "Việc này thất bại.",
  "This job was started in another window. Stop it there.": "Việc này được bắt đầu ở cửa sổ khác. Hãy dừng ở đó.",

  // the Run slot of an account (`live slot`): the card, the gates and the five-step change flow
  "Not started": "Chưa bắt đầu",
  "No bar decided yet": "Chưa quyết định bar nào",
  "No record of its assignment was found.": "Không tìm thấy bản ghi của lần gán.",
  "Live: real orders, within the account's limits": "Live: lệnh thật, trong hạn mức của tài khoản",
  "Sandbox: orders go to the venue's sandbox, no real money": "Sandbox: lệnh đi tới sandbox của sàn, không có tiền thật",
  "An alpha runs on its own, as a saved strategy of one member. Strategies are for combining several.":
    "Một alpha tự chạy một mình, dưới dạng một chiến lược đã lưu có một thành viên. Chiến lược dùng để kết hợp nhiều alpha.",
  "Next: {}, from the bar that closes at {}": "Tiếp theo: {}, từ bar đóng lúc {}",
  "nothing (stopped)": "không gì (đã dừng)",
  "The change is recorded; it takes effect at that bar.": "Thay đổi đã được ghi; nó có hiệu lực ở bar đó.",
  "This stops it at the next bar, and the slot is empty until you choose something else.": "Nó sẽ dừng ở bar kế tiếp, và ô để trống cho đến khi bạn chọn thứ khác.",
  "Runs alpha {}": "Chạy alpha {}",
  "Runs strategy {}": "Chạy chiến lược {}",
  "Run alpha {} on {}": "Chạy alpha {} trên {}",
  "Run strategy {} on {}": "Chạy chiến lược {} trên {}",
  "A live account takes it once every gate has passed: {}.": "Tài khoản live nhận nó khi mọi cổng đã đạt: {}.",
  "A sandbox account takes it once every gate has passed: {}.": "Tài khoản sandbox nhận nó khi mọi cổng đã đạt: {}.",
  "No saved version of it alone: fit and save one first.": "Chưa có phiên bản đã lưu của riêng nó: hãy fit và lưu một phiên bản trước.",
  "No saved version of it alone": "Chưa có phiên bản đã lưu của riêng nó",
  "No saved version of it alone.": "Chưa có phiên bản đã lưu của riêng nó.",
  "{} is halted: resume it before you change what it runs.": "{} đang halt: hãy tiếp tục nó trước khi đổi thứ nó chạy.",
  "Sharpe ratio {}, return {}, drawdown {}, win rate {}": "Sharpe ratio {}, lợi suất {}, drawdown {}, win rate {}",
  "A portfolio has no route in the engine yet: it is drawn for later.": "Engine chưa có đường chạy cho danh mục: nó được vẽ cho sau này.",
  "Run one alpha on this account. It runs as the newest saved strategy that holds it alone.":
    "Chạy một alpha trên tài khoản này. Nó chạy dưới dạng chiến lược đã lưu mới nhất chỉ chứa riêng nó.",
  "Run a strategy: several alphas combined by their weights, as its newest saved version holds them.":
    "Chạy một chiến lược: nhiều alpha gộp theo tỷ trọng, như phiên bản đã lưu mới nhất của nó.",
  "No alpha yet.": "Chưa có alpha nào.",
  "No saved strategy yet.": "Chưa có chiến lược nào được lưu.",
  "An alpha with no saved strategy of it alone cannot run yet: fit one with it as the only candidate, save it, then choose it here.":
    "Alpha chưa có chiến lược đã lưu của riêng nó thì chưa chạy được: hãy fit một chiến lược với nó là ứng viên duy nhất, lưu lại, rồi chọn ở đây.",
  "This alpha trades the symbols its saved version {} was fitted on.": "Alpha này giao dịch các symbol mà phiên bản đã lưu {} được fit trên đó.",
  "This strategy trades the symbols its version {} was fitted on.": "Chiến lược này giao dịch các symbol mà phiên bản {} được fit trên đó.",
  "Nothing to choose here: the symbols come from the version's dataset and its alphas. Change them with a new fit, not here.":
    "Không có gì để chọn ở đây: các symbol lấy từ dataset và các alpha của phiên bản. Hãy đổi bằng một lần fit mới, không phải ở đây.",
  "The mode is the account's: a live account asks for every gate, Reproduce, Paper, Decided bars, Sandbox and the Holdout look.":
    "Chế độ là của tài khoản: tài khoản live đòi mọi cổng, Tái lập, Paper, Bar đã quyết định, Sandbox và Lần xem holdout.",
  "The mode is the account's: a sandbox account asks for Reproduce and Paper.": "Chế độ là của tài khoản: tài khoản sandbox đòi Tái lập và Paper.",
  "{} is locked": "{} đang khoá",
  "Previewing the change": "Đang xem trước thay đổi",
  "The preview did not load": "Không tải được bản xem trước",
  "Nothing changes until you press Assign: it records the change with this preview's id, and the gates are checked again first.":
    "Không có gì đổi cho đến khi bạn bấm Gán: nó ghi thay đổi với id của bản xem trước này, và các cổng được kiểm tra lại trước.",
  "Assigning: the gates are checked again before anything is recorded.": "Đang gán: các cổng được kiểm tra lại trước khi ghi bất cứ thứ gì.",
  "Check the gates again": "Kiểm tra lại các cổng",
  "Preview {}, recorded by {}.": "Bản xem trước {}, ghi bởi {}.",
  "None set": "Chưa đặt",
  "And {} more, on the strategy's page.": "Và {} nữa, ở trang của chiến lược.",
};
