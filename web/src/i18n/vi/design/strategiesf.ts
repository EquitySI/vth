// Strategies, UX-07 f: the create page asks for the required inputs only (a Strategy or a Returns view, a Method
// from a schema, an Advanced fold of defaults), the Returns view results, the holdout as one deliberate action and
// the refusals with what to do. Quant terms (Sharpe ratio, winrate, drawdown, holdout) stay in English.

export const strategiesf: Record<string, string> = {
  // The list follows the period of the picker.
  "Latest fit": "Lượt fit mới nhất",
  "No fit in this period": "Không có lượt fit trong giai đoạn này",
  "No fits in the {}": "Không có lượt fit trong {}",
  "Strategies are filtered by when a fit was saved. Widen the period to see more.":
    "Chiến lược được lọc theo thời điểm lưu lượt fit. Mở rộng giai đoạn để xem thêm.",

  // The holdout card, its confirmation and what the look found.
  "The last {n} months were kept out of the fit. Looking at them is recorded and can be done once per version.":
    "{} tháng gần nhất được giữ ngoài lượt fit. Việc xem chúng được ghi lại và chỉ làm được một lần cho mỗi phiên bản.",
  "The last {n} month was kept out of the fit. Looking at it is recorded and can be done once per version.":
    "{} tháng gần nhất được giữ ngoài lượt fit. Việc xem nó được ghi lại và chỉ làm được một lần cho mỗi phiên bản.",
  "What is recorded: who looked, when, and the fit {}.": "Được ghi lại: ai xem, khi nào và lượt fit {}.",
  "A change you make after looking is tuned on it: the holdout is no longer clean for that change.":
    "Thay đổi bạn làm sau khi xem là đã chỉnh theo nó: holdout không còn sạch đối với thay đổi đó.",
  "Look once": "Xem một lần",
  "Looked at": "Đã xem",
  "No holdout was kept: run a fit first": "Không có holdout nào được giữ: hãy chạy fit trước",
  "Holdout result": "Kết quả holdout",
  "Equity over the holdout days": "Equity trong các ngày holdout",
  "Metrics of the holdout beside the design period": "Chỉ số của holdout bên cạnh giai đoạn thiết kế",
  "Design period": "Giai đoạn thiết kế",
  "holdout, same members": "holdout, cùng thành viên",
  "out of sample, for comparison": "out of sample, để so sánh",
  "Example curve: it is drawn from the holdout's total return and drawdown; the look's own series is not in this mock.":
    "Đường ví dụ: vẽ từ tổng lợi nhuận và drawdown của holdout; chuỗi riêng của lần xem không có trong mock này.",
  "Profile {}": "Hồ sơ {}",

  // Strategy or Returns view.
  "What to make": "Cần tạo gì",
  "Returns view": "Returns view",
  "Returns view {}": "Returns view {}",
  "Profiled and walk-forward, versioned and gated. It can run on an account.":
    "Có hồ sơ và walk-forward, có phiên bản và cổng kiểm. Có thể chạy trên tài khoản.",
  "Combines the returns of alphas on one symbol. Research only: no profile, no version.":
    "Gộp lợi nhuận của các alpha trên một mã. Chỉ để nghiên cứu: không có hồ sơ, không có phiên bản.",
  "Before fees, slippage and funding. Research only. Cannot run on an account.":
    "Trước phí, slippage và funding. Chỉ để nghiên cứu. Không chạy được trên tài khoản.",
  "Target symbol": "Mã mục tiêu",
  "1d bars, {n} Jan {n} to {n} Nov {n}": "Bar 1d, {} Jan {} đến {} Nov {}",
  "{}, no profile chosen: {n} candidates": "{}, chưa chọn hồ sơ: {} ứng viên",
  "{}, no profile chosen": "{}, chưa chọn hồ sơ",
  "Example: targets are not declared by alphas yet. {n} alphas declare BTCUSDT in this example.":
    "Ví dụ: alpha chưa khai báo mã mục tiêu. {} alpha khai báo BTCUSDT trong ví dụ này.",
  "Example: targets are not declared by alphas yet. {n} alphas declare ETHUSDT in this example.":
    "Ví dụ: alpha chưa khai báo mã mục tiêu. {} alpha khai báo ETHUSDT trong ví dụ này.",
  "Example: targets are not declared by alphas yet. {n} alphas declare SOLUSDT in this example.":
    "Ví dụ: alpha chưa khai báo mã mục tiêu. {} alpha khai báo SOLUSDT trong ví dụ này.",
  "Example: targets are not declared by alphas yet. {n} alphas declare BTCUSDT-PERP in this example.":
    "Ví dụ: alpha chưa khai báo mã mục tiêu. {} alpha khai báo BTCUSDT-PERP trong ví dụ này.",
  "Example": "Ví dụ",
  "Returns view of BTCUSDT: {n} candidates": "Returns view của BTCUSDT: {} ứng viên",
  "Returns view of BTCUSDT: {n} candidate": "Returns view của BTCUSDT: {} ứng viên",
  "Returns view of BTCUSDT: no candidate ticked": "Returns view của BTCUSDT: chưa chọn ứng viên nào",
  "BTCUSDT on {}, no profile": "BTCUSDT trên {}, không có hồ sơ",
  "BTCUSDT on {}, equal weight": "BTCUSDT trên {}, tỷ trọng đều",
  "BTCUSDT on {}, inverse volatility": "BTCUSDT trên {}, nghịch đảo biến động",
  "BTCUSDT on {}, risk parity": "BTCUSDT trên {}, risk parity",

  // The Method block.
  "Method source": "Nguồn phương pháp",
  "Plugin: Not available yet": "Plugin: Chưa có",
  "Code: Blocked: sandbox and D-124 not decided": "Code: Bị chặn: sandbox và D-124 chưa được quyết định",
  "A method plugin needs discovery, a parameter schema the page can read and an open method name in the request. None of that exists yet: this source is drawn as an example.":
    "Plugin phương pháp cần cơ chế tìm thấy, lược đồ tham số mà trang đọc được và tên phương pháp mở trong yêu cầu. Chưa có cái nào: nguồn này chỉ vẽ làm ví dụ.",
  "Plugin: A method plugin needs discovery, a parameter schema the page can read and an open method name in the request. None of that exists yet: this source is drawn as an example.":
    "Plugin: Plugin phương pháp cần cơ chế tìm thấy, lược đồ tham số mà trang đọc được và tên phương pháp mở trong yêu cầu. Chưa có cái nào: nguồn này chỉ vẽ làm ví dụ.",
  "Plugin methods are not available yet": "Plugin phương pháp chưa có",
  "How the members are weighted, fitted in each training window": "Cách đặt tỷ trọng cho các thành viên, fit trong từng cửa sổ huấn luyện",
  "1 / n each. Ignores how much each member moves. Needs nothing but the members.":
    "1 / n mỗi thành viên. Bỏ qua mức dao động của từng thành viên. Chỉ cần danh sách thành viên.",
  "Less to a member that moves more. Ignores correlation. Needs each member's daily volatility over the training days.":
    "Thành viên dao động nhiều thì được ít hơn. Bỏ qua tương quan. Cần biến động hằng ngày của từng thành viên trong các ngày huấn luyện.",
  "The same share of risk each. Falls back to inverse volatility when it cannot be computed. Needs the members' covariance over the training days.":
    "Mỗi thành viên chịu cùng phần rủi ro. Quay về nghịch đảo biến động khi không tính được. Cần hiệp phương sai của các thành viên trong các ngày huấn luyện.",
  "{n} (default, not validated). The most one member may hold. Above {n} up to {n}":
    "{} (mặc định, chưa kiểm chứng). Tối đa một thành viên được giữ. Trên {}, tối đa {}",
  "{n} (default, not validated). The least a kept member holds; never above the cap. From {n} up to {n}":
    "{} (mặc định, chưa kiểm chứng). Tối thiểu một thành viên được giữ giữ lại; không bao giờ trên mức trần. Từ {}, tối đa {}",
  "{n} (default, not validated). How far a weight moves between folds; {n} turns it off. Above {n} up to {n}":
    "{} (mặc định, chưa kiểm chứng). Mức một tỷ trọng được dịch giữa các fold; {} là tắt. Trên {}, tối đa {}",
  "Cap per member: above {n}.": "Mức trần mỗi thành viên: trên {}.",
  "Cap per member: at most {n}.": "Mức trần mỗi thành viên: tối đa {}.",
  "Cap per member: at most {n}": "Mức trần mỗi thành viên: tối đa {}",
  "Cap per member: type a number.": "Mức trần mỗi thành viên: gõ một số.",
  "Floor per member: at least {n}.": "Mức sàn mỗi thành viên: ít nhất {}.",
  "Floor per member: at most {n}": "Mức sàn mỗi thành viên: tối đa {}",
  "Floor per member: at most {n}.": "Mức sàn mỗi thành viên: tối đa {}.",
  "Floor per member: not above the cap ({n}).": "Mức sàn mỗi thành viên: không trên mức trần ({}).",
  "Floor per member: type a number.": "Mức sàn mỗi thành viên: gõ một số.",
  "Change cap: above {n}.": "Giới hạn thay đổi: trên {}.",
  "Change cap: at most {n}.": "Giới hạn thay đổi: tối đa {}.",
  "Change cap: type a number.": "Giới hạn thay đổi: gõ một số.",
  "{n} member: no cap applies. The fit checks every fold.": "{} thành viên: không áp dụng mức trần. Lượt fit kiểm tra mọi fold.",
  "{n} members: a cap of {n} or more. The fit checks every fold.": "{} thành viên: mức trần từ {} trở lên. Lượt fit kiểm tra mọi fold.",
  "Fix the method's parameters first.": "Hãy sửa các tham số của phương pháp trước.",
  "The fit runs as a job; the Returns view opens when it ends.": "Lượt fit chạy như một job; Returns view mở khi nó xong.",
  "Fit the Returns view": "Fit Returns view",

  // The Advanced fold.
  "Advanced: defaults used": "Nâng cao: giá trị mặc định đang dùng",
  "Not editable here": "Không sửa được ở đây",
  "The fit uses these. The holdout is looked at on purpose, once, after the fit.":
    "Lượt fit dùng các giá trị này. Holdout được xem có chủ đích, một lần, sau lượt fit.",
  "Fees": "Phí",
  "Leverage": "Đòn bẩy",
  "Walk-forward window": "Cửa sổ walk-forward",
  "Walk-forward step": "Bước walk-forward",
  "Holdout": "Holdout",
  "None: a Returns view is before fees, slippage and funding": "Không: Returns view là trước phí, slippage và funding",
  "From the profile you choose": "Từ hồ sơ bạn chọn",
  "From the profile {}": "Từ hồ sơ {}",
  "{n} bps (from {})": "{} bps (từ {})",
  "{n} bps": "{} bps",
  "{n}, stops off": "{}, tắt dừng lỗ",
  "{n} months kept out of every fold": "{} tháng, được giữ ngoài mọi fold",
  "{n} days, rolling": "{} ngày, cuốn",
  "{n} days, expanding": "{} ngày, mở rộng",

  // The Returns view results.
  "A Returns view of BTCUSDT: it combines the returns of the alphas and cannot become a version or run on an account.":
    "Returns view của BTCUSDT: gộp lợi nhuận của các alpha, không thể thành phiên bản hay chạy trên tài khoản.",
  "Funding: not modelled. Fees and slippage: none.": "Funding: không mô hình hóa. Phí và slippage: không có.",
  "Make a strategy": "Tạo chiến lược",
  "Make a strategy from this": "Tạo chiến lược từ cái này",
  "A Returns view is not saved and cannot run on an account. A strategy needs a profile for its fees, slippage and gates.":
    "Returns view không được lưu và không chạy được trên tài khoản. Chiến lược cần hồ sơ cho phí, slippage và các cổng kiểm.",
  "oos_before_design": "oos_before_design",
  "holdout_seen": "holdout_seen",

  "No unstable pair: the recent and full values agree.": "Không có cặp không ổn định: giá trị gần đây và toàn bộ lịch sử khớp nhau.",

  // The refusals: the reason, then what to do.
  "What to do:": "Việc cần làm:",
  "The correlation check was refused: {n} problem": "Lượt kiểm tra tương quan bị từ chối: {} vấn đề",
  "profile: a Strategy needs a profile, because the fees, the slippage and the gates come from it.":
    "profile: Chiến lược cần một hồ sơ, vì phí, slippage và các cổng kiểm lấy từ đó.",
  "Choose a profile, or switch to Returns view for research without one.": "Hãy chọn hồ sơ, hoặc chuyển sang Returns view để nghiên cứu không cần hồ sơ.",
  "candidates: no alpha is ticked.": "candidates: chưa chọn alpha nào.",
  "Tick {n} to {n} alphas.": "Hãy chọn từ {} đến {} alpha.",
  "candidates: {n} are ticked; a fit takes {n} at most.": "candidates: đang chọn {}; một lượt fit nhận tối đa {}.",
  "Untick some.": "Hãy bỏ chọn bớt.",
  "target: no target symbol is chosen.": "target: chưa chọn mã mục tiêu.",
  "Choose the symbol the candidates trade.": "Hãy chọn mã mà các ứng viên giao dịch.",
  "{} has {n} days before the {n}-month holdout; the walk-forward needs {n} ({n} + {n} + {n}).":
    "{} có {} ngày trước holdout {} tháng; walk-forward cần {} ({} + {} + {}).",
  "Download more history for this dataset, or choose one that starts earlier.": "Hãy tải thêm lịch sử cho dataset này, hoặc chọn dataset bắt đầu sớm hơn.",
  "Change the choices": "Đổi các lựa chọn",
  "Untick {}, or choose the target it declares.": "Bỏ chọn {}, hoặc chọn mã mục tiêu mà nó khai báo.",
  "{} does not declare BTCUSDT: the candidates of one Returns view share one target.":
    "{} không khai báo BTCUSDT: các ứng viên của một Returns view dùng chung một mã mục tiêu.",
  "{} does not declare ETHUSDT: the candidates of one Returns view share one target.":
    "{} không khai báo ETHUSDT: các ứng viên của một Returns view dùng chung một mã mục tiêu.",
  "{} does not declare SOLUSDT: the candidates of one Returns view share one target.":
    "{} không khai báo SOLUSDT: các ứng viên của một Returns view dùng chung một mã mục tiêu.",
  "{} does not declare BTCUSDT-PERP: the candidates of one Returns view share one target.":
    "{} không khai báo BTCUSDT-PERP: các ứng viên của một Returns view dùng chung một mã mục tiêu.",
  "web:trader": "web:trader",
};
