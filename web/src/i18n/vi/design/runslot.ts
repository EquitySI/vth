// The account's Run slot and its change flow: what runs, the gates, Source, Pick, Target, Mode and Review. The
// gate numbers are written as the screen writes them; quant words (alpha, paper, live, sandbox, holdout, bars) stay.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const words: Record<string, string> = {};

// The record line of an assignment and a time in a sentence: "Assigned 8 Dec 10:42 by web:trader, preview ap_4f2a, gates 1 of 5".
MONTHS.forEach((month, index) => {
  const number = String(index + 1).padStart(2, "0");
  words[`Assigned {n} ${month} {} by {}, preview {}, gates {n} of {n}`] = `Đã gán {}/${number} {} bởi {}, bản xem trước {}, cổng {} trên {}`;
  words[`Assigned {n} ${month} {} by {}, preview {}, no gates`] = `Đã gán {}/${number} {} bởi {}, bản xem trước {}, không có cổng`;
  words[`{n} ${month} {}`] = `{}/${number} {}`;
});

export const runslot: Readonly<Record<string, string>> = {
  ...words,

  // the Run card
  "Nothing runs on this account": "Không có gì chạy trên tài khoản này",
  "An alpha runs on its own. Strategies and portfolios are for combining several.": "Một alpha tự chạy một mình. Chiến lược và danh mục dùng để kết hợp nhiều alpha.",
  "Choose what to run": "Chọn thứ để chạy",
  "Portfolio": "Danh mục",
  "Example": "Ví dụ",
  "A portfolio is not available yet": "Danh mục chưa có",
  "The engine has no portfolio to run: this is how the slot will look. It cannot be assigned today.": "Engine chưa có danh mục để chạy: đây là hình dạng của ô này sau này. Hôm nay chưa gán được.",
  "Gates of what runs": "Các cổng của thứ đang chạy",
  "Passed on, or what is missing": "Ngày đạt, hoặc còn thiếu gì",
  "Since": "Từ",
  "Last signal": "Tín hiệu gần nhất",
  "None yet": "Chưa có",
  "Live: real orders": "Live: lệnh thật",
  "Paper: no order is sent": "Paper: không gửi lệnh nào",
  "And {n} more, on the strategy's page.": "Và {} nữa, ở trang của chiến lược.",
  "{n} strategies": "{} chiến lược",
  "{n} strategy": "{} chiến lược",
  "Loading what runs": "Đang tải thứ đang chạy",
  "What runs did not load": "Không tải được thứ đang chạy",
  "What runs could not be refreshed": "Không làm mới được thứ đang chạy",
  "It was not stopped": "Chưa dừng được",
  "The account runs what it did.": "Tài khoản vẫn chạy như trước.",
  "Halted: it sends no order until someone resumes the account.": "Đã halt: không gửi lệnh nào cho đến khi có người tiếp tục tài khoản.",
  "Stopping...": "Đang dừng...",
  "Stop what runs on {}?": "Dừng thứ đang chạy trên {}?",
  "This stops, and the slot is empty until you choose something else.": "Thứ này sẽ dừng, và ô để trống cho đến khi bạn chọn thứ khác.",
  "Positions and open orders stay as they are. Cancelling orders at the PC still works.": "Vị thế và lệnh đang mở giữ nguyên. Vẫn huỷ được lệnh ở PC.",

  // the gates
  "Reproduce": "Tái lập",
  "Decided bars": "Bar đã quyết định",
  "Holdout look": "Lần xem holdout",
  "Reproduced": "Đã tái lập",
  "Not reproduced": "Chưa tái lập",
  "Looked at": "Đã xem",
  "Not looked at": "Chưa xem",
  "Not yet": "Chưa",
  "In progress": "Đang chạy",
  "{n} of {n} days": "{} trên {} ngày",
  "{n} of {n} bars": "{} trên {} bar",
  "{n} of {n} fills": "{} trên {} fill",
  "{n} of {n} days and {n} of {n} fills": "{} trên {} ngày và {} trên {} fill",
  "{n} of {n} gates": "{} trên {} cổng",

  // the change flow
  "Change what runs on {}": "Đổi thứ chạy trên {}",
  "Change what runs on the PC": "Đổi thứ chạy ở PC",
  "Open {} in the PC app to choose what it runs.": "Mở {} trong app PC để chọn thứ nó chạy.",
  "Steps of the change": "Các bước của thay đổi",
  "Step {n} of {n}": "Bước {} trên {}",
  "Run source": "Nguồn chạy",
  "Needs the step before": "Cần bước trước",
  "What runs": "Thứ chạy",
  "Portfolio (Not available yet)": "Danh mục (chưa có)",
  "Portfolio: not available yet": "Danh mục: chưa có",
  "A portfolio is not available yet: the engine has no portfolio to run.": "Danh mục chưa có: engine chưa có danh mục để chạy.",
  "A portfolio would run several strategies together under one set of weights. The engine has no portfolio to run yet, so it is drawn here as it will look and cannot be taken.":
    "Danh mục sẽ chạy nhiều chiến lược cùng nhau theo một bộ tỷ trọng. Engine chưa có danh mục để chạy, nên ở đây chỉ vẽ hình dạng sau này và chưa chọn được.",
  "Run one alpha on this account. Choose it next, then the symbol it trades.": "Chạy một alpha trên tài khoản này. Chọn nó ở bước sau, rồi chọn symbol nó giao dịch.",
  "Run a strategy: several alphas combined by their weights. Only a strategy with a profile can run on an account.": "Chạy một chiến lược: nhiều alpha gộp theo tỷ trọng. Chỉ chiến lược có hồ sơ mới chạy được trên tài khoản.",
  "Choose an alpha": "Chọn một alpha",
  "Choose a strategy": "Chọn một chiến lược",
  "Search alphas": "Tìm alpha",
  "Loading the alphas": "Đang tải alpha",
  "The list did not load": "Không tải được danh sách",
  "Nothing matches \"{}\".": "Không có gì khớp \"{}\".",
  "Choose one to go on.": "Hãy chọn một mục để đi tiếp.",
  "Research only": "Chỉ để nghiên cứu",
  "Research only: cannot run on an account": "Chỉ để nghiên cứu: không chạy được trên tài khoản",
  "Research only: cannot run on an account.": "Chỉ để nghiên cứu: không chạy được trên tài khoản.",
  "A strategy without a profile is a returns view: research only, it cannot run on an account.": "Chiến lược không có hồ sơ là một returns view: chỉ để nghiên cứu, không chạy được trên tài khoản.",
  "Sharpe ratio {n} return {n}, drawdown {n}, winrate {n}": "Sharpe ratio {}, lợi suất {}, drawdown {}, winrate {}",
  "One alpha": "Một alpha",
  "Choose the symbol it trades.": "Hãy chọn symbol nó giao dịch.",
  "Choose the symbol": "Chọn symbol",
  "A futures symbol: one alpha, one target, no portfolio. The futures target is drawn here as an example; it is not in the app yet.":
    "Một symbol futures: một alpha, một mục tiêu, không có danh mục. Mục tiêu futures chỉ vẽ làm ví dụ; app chưa có.",
  "One alpha, one target symbol.": "Một alpha, một symbol mục tiêu.",
  "This alpha trades 1 symbol: {}.": "Alpha này giao dịch 1 symbol: {}.",
  "This alpha trades {n} symbols, as its Setup says.": "Alpha này giao dịch {} symbol, như Setup của nó ghi.",
  "This strategy trades {n} symbols.": "Chiến lược này giao dịch {} symbol.",
  "This strategy trades {n} symbol.": "Chiến lược này giao dịch {} symbol.",
  "The symbols come from the alpha's Setup. Change them there, not here.": "Các symbol lấy từ Setup của alpha. Hãy đổi ở đó, không phải ở đây.",
  "The symbols are those of the strategy. Change them on its page, not here.": "Các symbol là của chiến lược. Hãy đổi ở trang của nó, không phải ở đây.",
  "Nothing is chosen yet": "Chưa chọn gì",
  "Go back to Pick and choose what runs.": "Quay lại bước Pick và chọn thứ để chạy.",
  "Live is locked": "Live đang khoá",
  "Every gate must pass first. Still open:": "Mọi cổng phải đạt trước. Còn mở:",
  "Paper first: it sends no order. It decides on every bar as if it traded, and the gates count it.": "Paper trước: không gửi lệnh nào. Nó quyết định ở mỗi bar như thể đã giao dịch, và các cổng tính nó.",
  "Live sends real orders to {}, within its limits.": "Live gửi lệnh thật tới {}, trong hạn mức của nó.",
  "Paper is off until the alpha reproduces its result.": "Paper tắt cho đến khi alpha tái lập được kết quả.",

  // the choice of a symbol and of Paper or Live
  "Search symbols": "Tìm symbol",
  "Futures": "Futures",
  "It decides on every symbol of its dataset and trades the chosen one only, with its weight as it is. A position in another symbol is sold.":
    "Nó quyết định trên mọi symbol của dataset và chỉ giao dịch symbol đã chọn, giữ nguyên tỷ trọng. Vị thế ở symbol khác sẽ được bán.",
  "It decides on every bar and sends no order. The Paper gate counts a session of vth paper start, not this run.":
    "Nó quyết định ở mỗi bar và không gửi lệnh nào. Cổng Paper tính một phiên của vth paper start, không tính lượt chạy này.",
  "Live sends orders to {}, within its limits. This is a demo account: no real money.":
    "Live gửi lệnh tới {}, trong hạn mức của nó. Đây là tài khoản demo: không có tiền thật.",
  "Paper is off until the version reproduces its result.": "Paper tắt cho đến khi phiên bản tái lập được kết quả.",
  "Live is locked until every gate has passed: {}.": "Live bị khoá cho đến khi mọi cổng đã đạt: {}.",
  "{} is not available on this account.": "{} không dùng được trên tài khoản này.",
  "account '{}' is not proved to be a demo account, and only a demo account may trade without a person: {}, each on its own demo host. No setting changes this. Nothing was sent.":
    "chưa chứng minh được tài khoản '{}' là tài khoản demo, và chỉ tài khoản demo mới được giao dịch khi không có người: {}, mỗi loại trên máy chủ demo riêng. Không có cài đặt nào thay đổi điều này. Không có gì được gửi.",
  "Live: orders go to the demo venue": "Live: lệnh đi tới sàn demo",
  "These are the orders it would send. On paper none of them is sent.": "Đây là các lệnh nó sẽ gửi. Ở paper không lệnh nào được gửi.",
  "Gates of the pick": "Các cổng của mục đã chọn",
  "The account": "Tài khoản",
  "Run directly, with no gates": "Chạy thẳng, không qua cổng nào",
  "No gates": "Không có cổng",
  "The direct path (live run --alpha) skips every gate. The app does not offer it in a normal flow.": "Đường chạy thẳng (live run --alpha) bỏ qua mọi cổng. App không đưa nó ra trong luồng bình thường.",
  "None: the direct path skips them": "Không có: đường chạy thẳng bỏ qua chúng",
  "The assignment records that it skipped every gate.": "Lần gán ghi lại rằng nó đã bỏ qua mọi cổng.",
  "{} passed": "{} đã đạt",
  "New orders are refused until someone resumes it, so a live run sends none until then.": "Lệnh mới bị từ chối cho đến khi có người tiếp tục, nên lượt chạy live không gửi lệnh nào cho đến lúc đó.",
  "Assign": "Gán",
  "Assigning": "Đang gán",
  "Assigning...": "Đang gán...",
  "Assigning: the gates are checked again before anything runs.": "Đang gán: các cổng được kiểm tra lại trước khi chạy bất cứ thứ gì.",
  "Steps of the assign": "Các bước của lần gán",
  "Check the gates": "Kiểm tra các cổng",
  "Preview what it would do": "Xem trước nó sẽ làm gì",
  "Record the assignment": "Ghi lại lần gán",
  "Assigned": "Đã gán",
  "Nothing changed: the assign was refused": "Không có gì đổi: lần gán bị từ chối",
  "Back to the review": "Quay lại bước Review",
  "Runs alpha {} v{n} on {}": "Chạy alpha {} v{} trên {}",
  "Runs strategy {}@{n} on {}": "Chạy chiến lược {}@{} trên {}",
  "Runs portfolio {} v{n} on {}": "Chạy danh mục {} v{} trên {}",
};
