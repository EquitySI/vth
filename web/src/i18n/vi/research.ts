// Words of the Research pages (UX-08e: the summary, the run page, Optimize and the period of Runs and Strategies) that
// the design's catalog lacks: English text as the key, Vietnamese as the value. Only the package that takes over these
// screens edits this file.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const ticks: Record<string, string> = {};
// A tick of a time axis that spans less than a year: "12 Feb".
MONTHS.forEach((month, index) => {
  ticks[`{n} ${month}`] = `{}/${String(index + 1).padStart(2, "0")}`;
});

export const research: Readonly<Record<string, string>> = {
  ...ticks,

  // the run page: its three curves from the daily returns
  "The metrics, the curves and the trades appear here when the run finishes.": "Các chỉ số, đường cong và giao dịch sẽ hiện ở đây khi lượt chạy kết thúc.",
  "Drawdown at each day's close from {} to {}, from {n} down to {n} %": "Drawdown lúc đóng cửa mỗi ngày từ {} đến {}, từ {} xuống {} %",
  "Daily return from {} to {}, one bar for each trading day in {}": "Lợi nhuận ngày từ {} đến {}, mỗi ngày giao dịch một cột theo giờ {}",
  "{n} trading days in {}, {}, from a start of {n}": "{} ngày giao dịch theo giờ {}, {}, vốn ban đầu {}",
  "{n} trading days in {}, from a start of {n}": "{} ngày giao dịch theo giờ {}, vốn ban đầu {}",
  "This run spans one trading day: there is no curve to draw.": "Lượt chạy này chỉ có một ngày giao dịch: không có đường cong để vẽ.",
  "The curves did not load": "Không tải được các đường cong",
  "Loading the curves": "Đang tải các đường cong",
  "The book is the sum of its legs.": "Book là tổng các leg của nó.",

  // the Optimize list
  "Best objective, test": "Mục tiêu tốt nhất, test",
  "Best objective, train": "Mục tiêu tốt nhất, train",
  "Best objective on test, highest first": "Mục tiêu tốt nhất trên test, cao nhất trước",
  "The objective of the best trial, on bars the search did not see": "Mục tiêu của trial tốt nhất, trên các bar mà lượt tìm chưa thấy",
  "The objective of the best trial, on the bars the search used": "Mục tiêu của trial tốt nhất, trên các bar mà lượt tìm đã dùng",
  "{}, its page": "{}, trang của nó",
  "{}. Why": "{}. Vì sao",
  "Trials, most first": "Trial, nhiều nhất trước",
  "Run, A to Z": "Lượt chạy, A đến Z",
  "New optimize of this alpha": "Tối ưu mới cho alpha này",
  "Change settings and start again": "Đổi thiết lập và chạy lại",
  "Open the settings": "Mở thiết lập",
  "An optimization searches the parameters of one alpha. Pick the alpha; the next page holds the settings and Start.":
    "Một lượt tối ưu tìm tham số của một alpha. Chọn alpha; trang tiếp theo có thiết lập và nút Bắt đầu.",
  "No alpha can be optimized yet: create one in Alphas first.": "Chưa có alpha nào để tối ưu: hãy tạo một alpha trong Alphas trước.",
  "An optimization searches the parameters of an alpha on a grid. Start one with New optimize; each run appears here with its best trial.":
    "Một lượt tối ưu tìm tham số của một alpha trên một lưới. Bắt đầu bằng Tối ưu mới; mỗi lượt chạy hiện ở đây cùng trial tốt nhất của nó.",
  "Change the search or the alpha, or clear them to see every optimization of the period.":
    "Đổi từ khóa tìm hoặc alpha, hoặc xóa chúng để xem mọi lượt tối ưu trong giai đoạn.",
  "The list holds the newest optimizations of the period. Narrow the period to see older ones.":
    "Danh sách giữ các lượt tối ưu mới nhất của giai đoạn. Thu hẹp giai đoạn để xem các lượt cũ hơn.",
  "The engine stopped without saying why. Open the run to read more.": "Engine dừng mà không nói lý do. Mở lượt chạy để đọc thêm.",
  "Updating the optimizations": "Đang cập nhật các lượt tối ưu",
  "The optimizations could not be refreshed": "Không làm mới được các lượt tối ưu",
  "{} by rank. Train goes from {}.": "{} theo thứ hạng. Train đi từ {}.",
  "{} by rank. Train goes from {}. Test goes from {}.": "{} theo thứ hạng. Train đi từ {}. Test đi từ {}.",
  "{n} at rank 1 to {n} at rank {n}": "{} ở hạng 1 đến {} ở hạng {}",

  // one optimization: its trials and the curves of the best five
  "Best of {n} trials": "Tốt nhất trong {} trial",
  "Best of {n} trials so far": "Tốt nhất trong {} trial đến giờ",
  "Result of the best of {n} trials": "Kết quả tốt nhất trong {} trial",
  "Measured on bars the search did not see (test)": "Đo trên các bar mà lượt tìm chưa thấy (test)",
  "Measured on the bars the search used (train)": "Đo trên các bar mà lượt tìm đã dùng (train)",
  "Trials ranked": "Trial được xếp hạng",
  "of {n} tried, the ones with enough trades": "trên {} đã thử, những trial đủ số giao dịch",
  "Each point is one of the {n} ranked trials, best on train first. When the test line does not follow the train one, the ranking does not hold.":
    "Mỗi điểm là một trong {} trial được xếp hạng, tốt nhất trên train trước. Khi đường test không theo đường train, thứ hạng không giữ được.",
  "Each point is one of the {n} ranked trials, best first. With no split there is no test line to check it against.":
    "Mỗi điểm là một trong {} trial được xếp hạng, tốt nhất trước. Không chia tập thì không có đường test để đối chiếu.",
  "Curves of the best {n} trials": "Đường cong của {} trial tốt nhất",
  "Cumulative return of the best {n} trials, on the bars the search did not see.": "Lợi nhuận lũy kế của {} trial tốt nhất, trên các bar mà lượt tìm chưa thấy.",
  "Cumulative return of the best {n} trials, on every bar (no split).": "Lợi nhuận lũy kế của {} trial tốt nhất, trên mọi bar (không chia tập).",
  "Only the best {n} trials keep a curve. Each is its cumulative return on the bars the search did not see.":
    "Chỉ {} trial tốt nhất giữ đường cong. Mỗi đường là lợi nhuận lũy kế trên các bar mà lượt tìm chưa thấy.",
  "Only the best {n} trials keep a curve. Each is its cumulative return on every bar (no split).":
    "Chỉ {} trial tốt nhất giữ đường cong. Mỗi đường là lợi nhuận lũy kế trên mọi bar (không chia tập).",
  "No curve of these trials is stored.": "Không lưu đường cong nào của các trial này.",
  "The best {n} are listed; {n} more trials ranked lower are kept in the run.": "Liệt kê {} trial tốt nhất; {} trial xếp hạng thấp hơn vẫn được giữ trong lượt chạy.",
  "The best {n} are listed; {n} more trial ranked lower are kept in the run.": "Liệt kê {} trial tốt nhất; {} trial xếp hạng thấp hơn vẫn được giữ trong lượt chạy.",
  "In-sample only: there are no test columns because the split is off.": "Chỉ in-sample: không có cột test vì đã tắt chia tập.",
  "No trial is stored yet": "Chưa lưu trial nào",
  "The trials are stored when the search ends: they appear here then, ranked.": "Các trial được lưu khi lượt tìm kết thúc: lúc đó chúng hiện ở đây, đã xếp hạng.",
  "No trials": "Không có trial",
  "This optimization stored no trial.": "Lượt tối ưu này không lưu trial nào.",
  "No trials match": "Không có trial nào khớp",
  "Change the search, or show all the trials.": "Đổi từ khóa tìm, hoặc hiện mọi trial.",
  "The run and the place of the trial in its grid": "Lượt chạy và vị trí của trial trong lưới",
  "Stored: drawn above": "Đã lưu: vẽ ở trên",
  "Rank, best first": "Thứ hạng, tốt nhất trước",
  "Trial, first tried first": "Trial, thử trước đứng trước",
  "Test Sharpe ratio, highest first": "Sharpe ratio test, cao nhất trước",
  "Test Return, highest first": "Lợi nhuận test, cao nhất trước",
  "Test MDD, shallowest first": "MDD test, nông nhất trước",
  "Train Sharpe ratio, highest first": "Sharpe ratio train, cao nhất trước",
  "{}, lowest first": "{}, thấp nhất trước",
  "{}, highest first": "{}, cao nhất trước",
  "{}, train": "{}, train",
  "{}, test": "{}, test",
  "The optimization was not stopped": "Lượt tối ưu chưa được dừng",
  "Stopped at {n} of {n} trials": "Đã dừng ở {} trên {} trial",
  "{n} of {n} trials": "{} trên {} trial",
  "Nothing was saved: the {n} trials tried are not kept, and there is no result. Start again keeps these settings.":
    "Không có gì được lưu: {} trial đã thử không được giữ và không có kết quả. Chạy lại giữ các thiết lập này.",
  "The {n} trials done so far are not kept. Nothing is saved and there is no result; to try again you start it from the beginning.":
    "{} trial đã xong không được giữ. Không có gì được lưu và không có kết quả; muốn thử lại thì chạy lại từ đầu.",
  "All optimizations of {}": "Mọi lượt tối ưu của {}",
  "The ranking appears when every trial has been tried. Stop ends the search and keeps nothing.":
    "Thứ hạng hiện ra khi mọi trial đã được thử. Dừng sẽ kết thúc lượt tìm và không giữ gì.",

  // the summary's cards when they hold nothing
  "No alpha has a backtest yet. Create an alpha and run its first backtest.": "Chưa alpha nào có backtest. Hãy tạo một alpha và chạy backtest đầu tiên của nó.",
  "No alpha has a backtest yet. Run one from its page.": "Chưa alpha nào có backtest. Chạy một backtest từ trang của alpha.",
  "No data yet. Download a market, or make the sample data.": "Chưa có dữ liệu. Tải một thị trường, hoặc tạo dữ liệu mẫu.",
  "No runs yet. Start a backtest from an alpha.": "Chưa có lượt chạy. Chạy backtest từ một alpha.",
  "No strategy yet. Combine alphas into one under Strategies.": "Chưa có chiến lược. Kết hợp các alpha thành một trong Strategies.",
  "Nothing is running. Backtests and optimizations show here while they work.": "Không có gì đang chạy. Backtest và lượt tối ưu hiện ở đây khi đang chạy.",
  "{n} stale": "{} cũ",
  "No optimizations match": "Không có lượt tối ưu nào khớp",

  // the period of Runs, Strategies and Optimize
  "No runs in the {}": "Không có lượt chạy nào trong {}",
  "No optimizations in the {}": "Không có lượt tối ưu nào trong {}",
  "No fits in the {}": "Không có mục nào khớp trong {}",
  "Widen the period to see the runs made before it.": "Mở rộng giai đoạn để xem các lượt chạy trước đó.",
  "Widen the period to see the strategies made before it.": "Mở rộng giai đoạn để xem các chiến lược trước đó.",
  "Widen the period to see the optimizations made before it.": "Mở rộng giai đoạn để xem các lượt tối ưu trước đó.",
  "Widen to {}": "Mở rộng tới {}",
  "last 7 days": "7 ngày qua",
  "last 30 days": "30 ngày qua",
  "last 90 days": "90 ngày qua",
  "last 180 days": "180 ngày qua",
  "all time": "mọi thời gian",
  "range {}": "khoảng {}",
  "Filters strategies by when a version was saved. The metrics are those of the newest version.":
    "Lọc chiến lược theo thời điểm lưu phiên bản. Các chỉ số là của phiên bản mới nhất.",
};
