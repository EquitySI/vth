// The Setup tab of an alpha (UX-07 B3): what the code declares, the checks and the run. Quant terms stay in the
// original language (Sharpe ratio, warmup is "khởi động" only as a plain word).

export const alphaSetup: Readonly<Record<string, string>> = {
  // the notice and the empty tab
  "Example": "Ví dụ",
  "Example: this alpha's setup is read from its code.": "Ví dụ: cấu hình của alpha này được đọc từ mã của nó.",
  "The code declaration is not available in the app yet.": "Ứng dụng chưa có khai báo trong mã.",
  "This alpha declares no setup": "Alpha này chưa khai báo cấu hình",
  "A setup is declared in the code as plain data that is read without running the alpha: the parameters with their bounds, the datasets it reads, what it trades and the bar. This tab shows what the code declares and lets you change a value only inside those bounds. Whatever the code does not declare cannot be edited here.":
    "Cấu hình được khai báo trong mã dưới dạng dữ liệu thuần, đọc được mà không cần chạy alpha: các tham số cùng giới hạn, các bộ dữ liệu nó đọc, thứ nó giao dịch và khung nến. Tab này cho thấy mã khai báo gì và chỉ cho đổi một giá trị trong các giới hạn đó. Điều gì mã không khai báo thì không sửa được ở đây.",
  "Example of a declaration in the code": "Ví dụ một khai báo trong mã",
  "Open the code": "Mở mã",
  "Loading the setup": "Đang tải cấu hình",
  "In the code": "Trong mã",
  "In the code {}": "Trong mã {}",

  // params
  "Params": "Tham số",
  "Grid": "Lưới",
  "Value of {}": "Giá trị của {}",
  "Slider of {}": "Thanh trượt của {}",
  "Grid of {}": "Lưới của {}",
  "Grid of {}, from": "Lưới của {}, từ",
  "Grid of {}, to": "Lưới của {}, đến",
  "to": "đến",
  "Not read from the code yet: drawn as an example": "Chưa đọc từ mã: vẽ làm ví dụ",
  "The code declares these parameters and the bounds each may move in. A value outside its bounds is refused; Grid turns a parameter into a range for a run grid.":
    "Mã khai báo các tham số này và giới hạn mỗi tham số được di chuyển. Giá trị ngoài giới hạn bị từ chối; Lưới biến một tham số thành một khoảng cho lưới chạy.",
  "{n} values": "{n} giá trị",
  "Grid: all {n} choices": "Lưới: cả {n} lựa chọn",
  "Grid: both values": "Lưới: cả hai giá trị",

  // data
  "Fields": "Trường",
  "Stamped": "Đóng dấu lúc",
  "Read at": "Đọc lúc",
  "Alignment": "Căn thời gian",
  "On this computer": "Trên máy này",
  "Same bar": "Cùng khung nến",
  "None declared": "Chưa khai báo",
  "Community example": "Ví dụ cộng đồng",
  "bar open": "đầu nến",
  "bar close": "cuối nến",
  "end of day": "cuối ngày",
  "last known": "giá trị gần nhất",
  "as of": "tại thời điểm",
  "exact": "khớp đúng",
  "The code declares the datasets it reads: the symbols, the bar, when each value is stamped and when the code reads it. A dataset on another bar needs a rule that puts it on the target's bars.":
    "Mã khai báo các bộ dữ liệu nó đọc: mã, khung nến, lúc mỗi giá trị được đóng dấu và lúc mã đọc nó. Bộ dữ liệu ở khung nến khác cần một quy tắc đặt nó lên các nến của mục tiêu.",

  // targets
  "Targets": "Mục tiêu",
  "Instrument": "Công cụ",
  "Perpetual future": "Hợp đồng tương lai vĩnh cửu",
  "Perpetual": "Vĩnh cửu",
  "Spot": "Giao ngay",
  "Data symbol": "Mã của dữ liệu",
  "Trade live": "Giao dịch thật",
  "Trade live {}": "Giao dịch thật {}",
  "Backtest: yes. Live: yes": "Backtest: có. Giao dịch thật: có",
  "Backtest: yes. Live: not available yet": "Backtest: có. Giao dịch thật: chưa có",
  "Backtest: yes (funding not modelled). Live: not available yet": "Backtest: có (chưa mô hình hóa funding). Giao dịch thật: chưa có",
  "The code declares what it trades, apart from the data it reads: the venue, the instrument and the symbol. Several targets are allowed.":
    "Mã khai báo thứ nó giao dịch, tách khỏi dữ liệu nó đọc: sàn, công cụ và mã. Được phép có nhiều mục tiêu.",

  // time
  "Warmup": "Khởi động",
  "Timezone": "Múi giờ",
  "Signal": "Tín hiệu",
  "Stamped at bar close": "Đóng dấu lúc cuối nến",
  "{n} bars (the longest lookback)": "{n} nến (lookback dài nhất)",
  "{n} bars": "{n} nến",
  "Inside the warmup": "Nằm trong phần khởi động",
  "Check the dates": "Kiểm tra các ngày",
  "All the data": "Toàn bộ dữ liệu",
  "{} (the code's)": "{} (theo mã)",
  "{n} bars dropped": "Bỏ {n} nến",
  "The code fixes the warmup and the bars the data can run at. The period and the bar are yours, inside the days the data holds.":
    "Mã cố định phần khởi động và các khung nến dữ liệu chạy được. Giai đoạn và khung nến do bạn chọn, trong các ngày dữ liệu có.",
  "The code fixes the warmup and the bars the data can run at. The period and the bar are yours, inside the days the data holds, from {} to {}.":
    "Mã cố định phần khởi động và các khung nến dữ liệu chạy được. Giai đoạn và khung nến do bạn chọn, trong các ngày dữ liệu có, từ {} đến {}.",
  "Long {}": "Mua {}",
  "Short {}": "Bán khống {}",
  "The profile sets no cap": "Hồ sơ không đặt giới hạn",
  "The code declares each leg with its target, side, weight and bar. Each leg runs under its own profile; its leverage stays inside that profile's cap.":
    "Mã khai báo từng chân với mục tiêu, chiều, tỷ trọng và khung nến. Mỗi chân chạy theo hồ sơ riêng; đòn bẩy của nó nằm trong giới hạn của hồ sơ đó.",
  "No profile is chosen: a run needs at least one. Add a profile below.": "Chưa chọn hồ sơ nào: một lượt chạy cần ít nhất một hồ sơ. Thêm một hồ sơ bên dưới.",
  "Run grid is off: no parameter has Grid ticked. Tick Grid on a parameter to search a range of values.":
    "Không chạy lưới được: chưa tham số nào được chọn Lưới. Chọn Lưới ở một tham số để tìm trong một khoảng giá trị.",
  "Run is off: this setup could not be checked.": "Không chạy được: không kiểm tra được cấu hình này.",
  "A dataset on a coarser bar than the run's needs a rule (align_to) that puts it on the run's bars; without one its bars are dropped, never filled forward.":
    "Bộ dữ liệu ở khung nến thô hơn của lượt chạy cần một quy tắc (align_to) đặt nó lên các nến của lượt chạy; không có quy tắc thì các nến của nó bị bỏ, không bao giờ điền tiếp giá trị cũ.",
  "The code declares the bar, the warmup and the zone. The period is yours, inside the days the data holds, from {} to {}.":
    "Mã khai báo khung nến, phần khởi động và múi giờ. Giai đoạn do bạn chọn, trong các ngày dữ liệu có, từ {} đến {}.",

  // legs and profiles
  "Legs open and close together": "Các chân mở và đóng cùng lúc",
  "The code declares each leg with its own symbol, profile, weight and bar.": "Mã khai báo từng chân với mã, hồ sơ, tỷ trọng và khung nến riêng.",
  "Profile of the {} leg": "Hồ sơ của chân {}",
  "Leverage of the {} leg": "Đòn bẩy của chân {}",
  "long": "mua",
  "short": "bán khống",
  "The profile caps it at {n}": "Hồ sơ giới hạn ở mức {n}",
  "Above the profile's cap": "Vượt giới hạn của hồ sơ",
  "Funding paid and received from {}": "Funding trả và nhận từ {}",
  "A spot leg pays no funding.": "Chân giao ngay không trả funding.",
  "Funding not modelled": "Chưa mô hình hóa funding",
  "This leg has no funding series, so the run is refused.": "Chân này không có chuỗi funding nên lượt chạy bị từ chối.",
  "Leverage cap": "Giới hạn đòn bẩy",
  "Funding": "Funding",
  "Close rule": "Quy tắc đóng lệnh",
  "{n} bps (a rebate)": "{n} bps (hoàn phí)",
  "{n} bps per 8 h": "{n} bps mỗi 8 giờ",
  "Add a profile": "Thêm một hồ sơ",
  "No profile is chosen.": "Chưa chọn hồ sơ nào.",
  "Each leg runs under its own profile, chosen in the leg. A profile says what a trade costs.": "Mỗi chân chạy theo hồ sơ riêng, chọn ngay trong chân. Hồ sơ cho biết một giao dịch tốn bao nhiêu.",
  "A profile says what a trade costs: the fee and the slippage applied, the leverage cap, the funding and the close rule. Add or remove one from the list the data allows.":
    "Hồ sơ cho biết một giao dịch tốn bao nhiêu: phí và trượt giá áp dụng, giới hạn đòn bẩy, funding và quy tắc đóng lệnh. Thêm hoặc bỏ một hồ sơ trong danh sách mà dữ liệu cho phép.",

  // the matrix
  "Run matrix": "Ma trận chạy",
  "Symbol": "Mã",
  "{n} trials": "{n} lượt thử",
  "{n} trial": "{n} lượt thử",
  "{n} of {n} trials": "{n} trên {n} lượt thử",
  "Trials done": "Số lượt thử đã xong",
  "Why it was refused": "Vì sao bị từ chối",
  "Sharpe ratio {n}": "Sharpe ratio {n}",
  "Best of {n} trials": "Tốt nhất trong {n} lượt thử",
  "Best of {n} trial": "Tốt nhất trong {n} lượt thử",
  "One run for each symbol under each profile. The params are shared by every run.": "Mỗi mã chạy một lượt dưới mỗi hồ sơ. Các tham số dùng chung cho mọi lượt.",
  "One run for each symbol under each profile. The code gives each symbol its own values.": "Mỗi mã chạy một lượt dưới mỗi hồ sơ. Mã cho mỗi mã giao dịch giá trị riêng.",
  "{n} of {n} runs done. Read each result under its own symbol and profile.": "Đã xong {n} trên {n} lượt chạy. Đọc mỗi kết quả theo đúng mã và hồ sơ của nó.",

  // the checks and the run bar
  "Checks": "Kiểm tra",
  "Flagged": "Cảnh báo",
  "Nothing is refused: every check on the setup passes.": "Không có gì bị từ chối: mọi kiểm tra của cấu hình đều đạt.",
  "A run is refused while a check stands above. A grid asks first above {n} trials and is refused above {n}": "Lượt chạy bị từ chối khi còn một kiểm tra không đạt ở trên. Lưới sẽ hỏi trước khi vượt {n} lượt thử và bị từ chối khi vượt {n}",
  "Run grid": "Chạy lưới",
  "Run is off: {n} check is refused above.": "Không chạy được: {n} kiểm tra bị từ chối ở trên.",
  "Run is off: {n} checks are refused above.": "Không chạy được: {n} kiểm tra bị từ chối ở trên.",
  "Every run stores the resolved setup, the code version and the data snapshot.": "Mỗi lượt chạy lưu cấu hình đã chốt, phiên bản mã và bản chụp dữ liệu.",
  "The run did not start. {}": "Lượt chạy chưa bắt đầu. {}",
  "{n} trials, about {n} s": "{n} lượt thử, khoảng {n} giây",
  "{n} trials, about {n} min": "{n} lượt thử, khoảng {n} phút",
  "{n} trial, about {n} s": "{n} lượt thử, khoảng {n} giây",
  "{n} trials in 1 run, about {n} s": "{n} lượt thử trong 1 lượt chạy, khoảng {n} giây",
  "{n} trials in 1 run, about {n} min": "{n} lượt thử trong 1 lượt chạy, khoảng {n} phút",
  "{n} runs x {n} trials = {n} trials, about {n} s": "{n} lượt chạy x {n} lượt thử = {n} lượt thử, khoảng {n} giây",
  "{n} runs x {n} trials = {n} trials, about {n} min": "{n} lượt chạy x {n} lượt thử = {n} lượt thử, khoảng {n} phút",
  "{n} runs x 1 trial = {n} trials, about {n} s": "{n} lượt chạy x 1 lượt thử = {n} lượt thử, khoảng {n} giây",
  "{n} runs x 1 trial = {n} trials, about {n} min": "{n} lượt chạy x 1 lượt thử = {n} lượt thử, khoảng {n} phút",
  "Run {n} trials?": "Chạy {n} lượt thử?",
  "Run {n} trials": "Chạy {n} lượt thử",
  "This grid is {n} trials, above the cap of {n} that runs without asking.": "Lưới này có {n} lượt thử, vượt mức {n} được chạy mà không hỏi.",
  "It keeps running if you leave this tab.": "Nó vẫn chạy nếu bạn rời tab này.",

  // the look-ahead check before a run
  "Checking for look-ahead": "Đang kiểm tra look-ahead",
  "Not tested": "Chưa kiểm tra",
  "Look-ahead: passed. Cells checked: {n}. Bars tested: {n}.": "Look-ahead: đạt. Số ô đã kiểm tra: {}. Số nến đã kiểm tra: {}.",
  "Look-ahead: passed. Cells checked: {n}. Bars tested: {n}. Cells with fewer than two bars, not tested: {n}.":
    "Look-ahead: đạt. Số ô đã kiểm tra: {}. Số nến đã kiểm tra: {}. Số ô có ít hơn hai nến, chưa kiểm tra: {}.",
  "Look-ahead: not tested, because the setup is refused.": "Look-ahead: chưa kiểm tra, vì cấu hình bị từ chối.",
  "Look-ahead: not tested, because the data has fewer than two bars.": "Look-ahead: chưa kiểm tra, vì dữ liệu có ít hơn hai nến.",
  "Look-ahead: the weight of {} at {} is {} with the later bars and {} without them. The alpha uses future data.":
    "Look-ahead: tỷ trọng của {} lúc {} là {} khi có các nến về sau và {} khi không có chúng. Alpha dùng dữ liệu tương lai.",
  "The run did not start. Look-ahead: the weight of {} at {} is {} with the later bars and {} without them. The alpha uses future data.":
    "Lượt chạy chưa bắt đầu. Look-ahead: tỷ trọng của {} lúc {} là {} khi có các nến về sau và {} khi không có chúng. Alpha dùng dữ liệu tương lai.",
  "The look-ahead check was stopped.": "Lần kiểm tra look-ahead đã bị dừng.",
  "The look-ahead check gave no answer.": "Lần kiểm tra look-ahead không trả lời.",

  // the refusals (the text of each check)
  "Look-ahead: {} is stamped at {} but the code reads it at {}. The value would be used before it is known.":
    "Nhìn trước tương lai: {} được đóng dấu lúc {} nhưng mã đọc nó lúc {}. Giá trị sẽ được dùng trước khi nó được biết.",
  "{} has no alignment rule for the {} bars: {n} bars would be dropped, never filled forward. Declare last known, as of or exact in the code.":
    "{} chưa có quy tắc căn thời gian cho nến {}: {n} nến sẽ bị bỏ, không bao giờ điền tiếp giá trị cũ. Hãy khai báo giá trị gần nhất, tại thời điểm hoặc khớp đúng trong mã.",
  "{} is not installed on this computer. Install it from the datasets before a run.": "{} chưa được cài trên máy này. Hãy cài từ phần bộ dữ liệu trước khi chạy.",
  "Target {} reads the data of {}: the code does not declare that the two differ.": "Mục tiêu {} đọc dữ liệu của {}: mã không khai báo rằng hai mã này khác nhau.",
  "{} is a perpetual on {}: funding not modelled, so the backtest leaves it out. Live is not available yet.":
    "{} là hợp đồng vĩnh cửu trên {}: chưa mô hình hóa funding nên backtest bỏ qua nó. Giao dịch thật chưa có.",
  "A date is not written as YYYY-MM-DD.": "Có ngày không viết theo dạng YYYY-MM-DD.",
  "The period ends on {d}, before it starts on {d}.": "Giai đoạn kết thúc ngày {d}, trước khi bắt đầu ngày {d}.",
  "The period ends on {d}, after the data ends on {d}.": "Giai đoạn kết thúc ngày {d}, sau khi dữ liệu kết thúc ngày {d}.",
  "Start {d} is inside the warmup of {n} bars. The first start with every lookback filled is {d}.": "Ngày bắt đầu {d} nằm trong phần khởi động {n} nến. Ngày bắt đầu đầu tiên có đủ mọi lookback là {d}.",
  "Leg {} trades a perpetual with no funding series: funding not modelled. Add a funding dataset in the code or make the leg spot.":
    "Chân {} giao dịch hợp đồng vĩnh cửu mà không có chuỗi funding: chưa mô hình hóa funding. Hãy thêm bộ dữ liệu funding trong mã hoặc đổi chân sang giao ngay.",
  "Leverage {n}x on {} {} is above the {n}x cap of profile {}.": "Đòn bẩy {n}x của chân {} {} vượt giới hạn {n}x của hồ sơ {}.",
  "No profile: a run needs at least one. Add a profile below.": "Chưa có hồ sơ: một lượt chạy cần ít nhất một. Hãy thêm hồ sơ ở dưới.",
  "The code pools the results of {n} profiles into one number. Their fees differ, so they are read one profile at a time.":
    "Mã gộp kết quả của {n} hồ sơ thành một con số. Phí của chúng khác nhau nên phải đọc từng hồ sơ một.",
  "{} is not a number. The code allows {n} to {n}.": "{} không phải là số. Mã cho phép từ {n} đến {n}.",
  "{} is {n} but the code allows {n} to {n}.": "{} là {n} nhưng mã chỉ cho phép từ {n} đến {n}.",
  "The grid of {} needs a start and an end, the start not above the end.": "Lưới của {} cần một điểm đầu và một điểm cuối, điểm đầu không lớn hơn điểm cuối.",
  "The grid of {} runs {n} to {n} but the code allows {n} to {n}.": "Lưới của {} chạy từ {n} đến {n} nhưng mã chỉ cho phép từ {n} đến {n}.",
  "{n} trials is above the cap of {n} for one grid. Narrow a range or untick a grid.": "{n} lượt thử vượt mức {n} cho một lưới. Hãy thu hẹp một khoảng hoặc bỏ chọn một lưới.",
};
