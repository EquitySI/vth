// The Code source of the Method (UX-07 g): a check only. Quant terms (Sharpe ratio, winrate, drawdown) and the names
// of the code (returns, previous, get_alpha, vector_trading) stay in the original.

/** A message of the check, and the same message as the hidden words of a marked line in the code. */
const problem = (english: string, vietnamese: string): Record<string, string> => ({
  [english]: vietnamese,
  [`Error on line {n}: ${english}.`]: `Lỗi ở dòng {}: ${vietnamese}.`,
});

const ALLOWED = "{}, math, typing, {}";

export const codemethod: Record<string, string> = {
  // The badges and the one line.
  "Runs in the server, not sandboxed; resource limits not applied": "Chạy trong máy chủ, không có sandbox; chưa áp giới hạn tài nguyên",
  "Blocked: sandbox and D-124 not decided": "Bị chặn: sandbox và D-124 chưa được quyết định",
  "You can check a method here; it cannot be run, saved as a version or assigned until a capped sandbox exists.":
    "Bạn có thể kiểm tra một phương pháp ở đây; nó chưa thể chạy, lưu thành phiên bản hay gán cho đến khi có sandbox giới hạn tài nguyên.",

  // The template.
  "Template": "Mẫu",
  "Choose a template": "Chọn một mẫu",
  "Choose a template above to see its code. The check reads the code of the method; nothing runs on an account.":
    "Chọn một mẫu ở trên để xem mã. Việc kiểm tra chỉ đọc mã của phương pháp; không có gì chạy trên tài khoản.",
  "A template is a proposal: no method template exists in the engine yet.": "Mẫu chỉ là đề xuất: engine chưa có mẫu phương pháp nào.",
  "Templates (Example: no method templates exist yet)": "Mẫu (Ví dụ: chưa có mẫu phương pháp nào)",
  "Start from a built-in": "Bắt đầu từ phương pháp có sẵn",
  "Blank": "Trống",
  "Equal weight with floor": "Tỷ trọng đều có mức sàn",
  "Inverse volatility, shrunk": "Nghịch đảo biến động, co về đều",
  "Inverse volatility": "Nghịch đảo biến động",
  "Risk parity": "Risk parity",
  "The function and the decorator, equal weight until you change it.": "Hàm và decorator, tỷ trọng đều cho đến khi bạn đổi.",
  "1 / n, no member below the floor or above the cap.": "1 / n, không thành viên nào dưới mức sàn hay trên mức trần.",
  "Inverse volatility pulled toward equal weight; four parameter types.": "Nghịch đảo biến động kéo về tỷ trọng đều; đủ bốn kiểu tham số.",
  "The built-in equal weight, as code.": "Tỷ trọng đều có sẵn, viết thành mã.",
  "The built-in inverse volatility, as code.": "Nghịch đảo biến động có sẵn, viết thành mã.",
  "The built-in risk parity, as code.": "Risk parity có sẵn, viết thành mã.",

  // The tabs and the editor.
  "Code method": "Phương pháp bằng mã",
  "Editor": "Trình soạn",
  "Params": "Tham số",
  "Sample check": "Kiểm tra mẫu",
  "Code of the method": "Mã của phương pháp",
  "The template is a proposal; nothing of it exists in the engine yet. returns holds the members' daily net returns on the shared days, the training window only. previous holds the last weights, or none. The parameters come from the defaults in the signature.":
    "Mẫu chỉ là đề xuất; engine chưa có gì trong đó. returns là lợi nhuận ròng theo ngày của các thành viên trên những ngày chung, chỉ trong cửa sổ huấn luyện. previous là tỷ trọng gần nhất, hoặc không có. Tham số lấy từ giá trị mặc định trong chữ ký hàm.",
  "What this code may use": "Mã này được dùng gì",
  "Four imports": "Bốn import",
  "Nothing else: no numpy and no pandas, no relative import. These calls are banned: eval, exec, compile, open, {}, globals, locals, vars, help and breakpoint, and every attribute that starts with an underscore.":
    "Không có gì khác: không numpy, không pandas, không import tương đối. Các lệnh gọi bị cấm: eval, exec, compile, open, {}, globals, locals, vars, help và breakpoint, cùng mọi thuộc tính bắt đầu bằng dấu gạch dưới.",
  "A method cannot call {}, and it cannot read days after the training window ends.": "Phương pháp không được gọi {}, và không được đọc những ngày sau khi cửa sổ huấn luyện kết thúc.",
  "Read only in this design: choose another template to change the code. A problem in the list below marks its line.":
    "Chỉ đọc trong bản thiết kế này: chọn mẫu khác để đổi mã. Một vấn đề trong danh sách bên dưới đánh dấu dòng của nó.",
  "Line {n} is marked in the code.": "Dòng {} được đánh dấu trong mã.",

  // The parameters.
  "Parameters of the method": "Tham số của phương pháp",
  "The parameters are read when the code is checked. Press Check to read them from the signature.": "Tham số được đọc khi kiểm tra mã. Bấm Kiểm tra để đọc chúng từ chữ ký hàm.",
  "This method has no parameters: its signature is only returns and previous.": "Phương pháp này không có tham số: chữ ký hàm chỉ có returns và previous.",
  "Name": "Tên",
  "Default": "Mặc định",
  "Choices": "Lựa chọn",
  "Range": "Khoảng",
  "Literal": "Literal",
  "None: a default is required": "Không có: bắt buộc có giá trị mặc định",
  "Needs a new declaration": "Cần khai báo mới",
  "Sample value": "Giá trị mẫu",
  "Sample value of {}": "Giá trị mẫu của {}",
  "Used by the check on the example returns only; the code keeps its own default.": "Chỉ dùng cho lần kiểm tra trên lợi nhuận ví dụ; mã vẫn giữ mặc định của nó.",
  "A range cannot be declared in code today: the signature gives a type and a default, nothing more. The Range column stays empty until a new declaration exists. A sample value changes the check only, never the code.":
    "Hiện chưa khai báo được khoảng giá trị trong mã: chữ ký hàm chỉ cho kiểu và mặc định. Cột Khoảng giữ nguyên cho đến khi có khai báo mới. Giá trị mẫu chỉ đổi lần kiểm tra, không bao giờ đổi mã.",

  // The sample.
  "Example returns": "Lợi nhuận ví dụ",
  "{n} members, {n} days, the training window only. The weights come from the check, not from a run.":
    "{} thành viên, {} ngày, chỉ trong cửa sổ huấn luyện. Tỷ trọng đến từ lần kiểm tra, không phải từ một lượt chạy.",
  "The sample shows the weights your method gives on example returns for 5 members over 60 days. Press Check to compute it. The returns are an example, not a run.":
    "Mẫu cho thấy tỷ trọng phương pháp của bạn cho trên lợi nhuận ví dụ của 5 thành viên trong 60 ngày. Bấm Kiểm tra để tính. Lợi nhuận chỉ là ví dụ, không phải một lượt chạy.",
  "The code did not run": "Mã chưa được chạy",
  "The check stopped at a problem in the code, so no weights exist. Fix the problems listed under Check.":
    "Lần kiểm tra dừng ở một vấn đề trong mã nên chưa có tỷ trọng. Hãy sửa các vấn đề liệt kê dưới nút Kiểm tra.",
  "Sample weights": "Tỷ trọng mẫu",
  "Member": "Thành viên",
  "Mean daily return": "Lợi nhuận trung bình ngày",
  "Daily volatility": "Biến động ngày",
  "Weight of {}": "Tỷ trọng của {}",
  "No weight": "Chưa có tỷ trọng",
  "{}: refused": "{}: bị từ chối",
  "Sum of the weights": "Tổng tỷ trọng",
  "Equals {n}": "Bằng {}",
  "Must be {n}": "Phải bằng {}",
  "Each weight finite": "Mỗi tỷ trọng là số hữu hạn",
  "Each weight at least {n}": "Mỗi tỷ trọng ít nhất {}",
  "Second identical run": "Lần chạy giống hệt thứ hai",
  "Same weights": "Cùng tỷ trọng",
  "Not run": "Chưa chạy",
  "Differs at {}": "Khác ở {}",

  // The check.
  "Check": "Kiểm tra",
  "Not checked yet. The check reads the code; it never runs it on an account.": "Chưa kiểm tra. Việc kiểm tra đọc mã; nó không bao giờ chạy mã trên tài khoản.",
  "Checking on the example returns": "Đang kiểm tra trên lợi nhuận ví dụ",
  "The check did not finish": "Lần kiểm tra chưa xong",
  "The check service did not answer.": "Dịch vụ kiểm tra không trả lời.",
  "The templates did not answer.": "Các mẫu không trả lời.",
  "The result is out of date": "Kết quả đã cũ",
  "You changed the code or a sample value after the check.": "Bạn đã đổi mã hoặc một giá trị mẫu sau lần kiểm tra.",
  "Check passed on example returns": "Kiểm tra đạt trên lợi nhuận ví dụ",
  "The code follows every rule of a method. It was not run on real data, and nothing was saved.":
    "Mã tuân theo mọi quy tắc của một phương pháp. Nó chưa được chạy trên dữ liệu thật và chưa lưu gì.",
  "Pinned source hash (example)": "Hash mã nguồn đã ghim (ví dụ)",
  "The source has no pinned hash yet. A hash is pinned when a check passes.": "Mã nguồn chưa có hash được ghim. Hash được ghim khi một lần kiểm tra đạt.",
  "The source changed after the check, so its pinned hash no longer holds. Check again.": "Mã nguồn đã đổi sau lần kiểm tra nên hash đã ghim không còn đúng. Hãy kiểm tra lại.",
  "A version needs a capped sandbox, and none exists yet.": "Một phiên bản cần sandbox giới hạn tài nguyên và hiện chưa có.",
  "{n} error and no warnings. An error means the method is refused: no hash is pinned.": "{} lỗi và không có cảnh báo. Có lỗi nghĩa là phương pháp bị từ chối: không ghim hash.",
  "{n} errors and no warnings. An error means the method is refused: no hash is pinned.": "{} lỗi và không có cảnh báo. Có lỗi nghĩa là phương pháp bị từ chối: không ghim hash.",
  "Fix": "Cách sửa",

  // The Fit bar of the page when the Code source is chosen.
  "{n} candidates, a Code method": "{} ứng viên, một phương pháp bằng mã",
  "A Code method can be checked but not fitted: choose Built-in to fit.": "Phương pháp bằng mã chỉ kiểm tra được, chưa fit được: chọn Có sẵn để fit.",

  // The refusals, as the check words them.
  ...problem(
    `Import of {} is not allowed: a method may import ${ALLOWED} only, so no numpy and no pandas.`,
    `Không được import {}: phương pháp chỉ được import ${ALLOWED}, nên không có numpy và pandas.`,
  ),
  ...problem(
    `A relative import is not allowed ({}): a method may import ${ALLOWED} only.`,
    `Không được import tương đối ({}): phương pháp chỉ được import ${ALLOWED}.`,
  ),
  ...problem("{}() is banned: a method cannot open files, run text as code or reach the interpreter.", "{}() bị cấm: phương pháp không được mở file, chạy văn bản như mã hay chạm vào trình thông dịch."),
  ...problem("The attribute {} is banned: attributes that start with an underscore are private to the host.", "Thuộc tính {} bị cấm: thuộc tính bắt đầu bằng dấu gạch dưới là riêng của host."),
  ...problem("get_alpha is not allowed inside a method: a version could not pin the source of an alpha it calls.", "Không được gọi get_alpha trong phương pháp: một phiên bản không ghim được mã nguồn của alpha mà nó gọi."),
  ...problem("This reads data beyond the training window ({}): returns holds the training days only.", "Mã này đọc dữ liệu ngoài cửa sổ huấn luyện ({}): returns chỉ chứa các ngày huấn luyện."),
  ...problem("The function is not registered: @register_method(name, description) is missing above it.", "Hàm chưa được đăng ký: thiếu @register_method(name, description) phía trên nó."),
  ...problem("No function named method: the check needs def method(returns, previous, ...).", "Không có hàm tên method: phép kiểm tra cần def method(returns, previous, ...)."),
  ...problem("The parameter {} has no default: a method reads its parameters from the signature, and each needs one.", "Tham số {} không có giá trị mặc định: phương pháp đọc tham số từ chữ ký hàm và mỗi tham số cần một giá trị."),
  ...problem("The parameter {} has a type the page cannot draw: a parameter is an int, a float, a bool, a str or a Literal.", "Tham số {} có kiểu mà trang không vẽ được: tham số là int, float, bool, str hoặc Literal."),
  ...problem("The weight of {} is not finite ({}): every weight must be a number.", "Tỷ trọng của {} không hữu hạn ({}): mọi tỷ trọng phải là một số."),
  ...problem("The weight of {} is below {n} ({n}): a weight is at least {n}.", "Tỷ trọng của {} thấp hơn {} ({}): tỷ trọng ít nhất là {}."),
  ...problem("The weights sum to {n}, not {n}.", "Tổng tỷ trọng là {}, không phải {}."),
  ...problem("Two identical runs gave different weights: the first difference is {} ({} then {}).", "Hai lần chạy giống hệt cho tỷ trọng khác nhau: khác biệt đầu tiên ở {} ({} rồi {})."),

  // What to do about each.
  "Remove the import of {}. Use math, or write the loop with plain lists.": "Bỏ import {}. Dùng math, hoặc viết vòng lặp với list thường.",
  "Remove the import and put the code in this file.": "Bỏ import và đặt mã vào file này.",
  "Remove the call to {}. A method only reads returns and previous.": "Bỏ lệnh gọi {}. Phương pháp chỉ đọc returns và previous.",
  "Use the public attribute, or compute the value from returns.": "Dùng thuộc tính công khai, hoặc tính giá trị từ returns.",
  "Take the numbers from returns. Combine alphas on the Candidates step.": "Lấy số từ returns. Gộp các alpha ở bước Ứng viên.",
  "Use only the days of returns as they are given.": "Chỉ dùng các ngày của returns như được cung cấp.",
  "Add @register_method(name, description) above def method.": "Thêm @register_method(name, description) phía trên def method.",
  "Name the function method and give it returns and previous first.": "Đặt tên hàm là method và cho nó returns và previous trước.",
  "Write a default, for example {}: int = {n}.": "Viết giá trị mặc định, ví dụ {}: int = {}.",
  "Write a default, for example {}: bool = False.": "Viết giá trị mặc định, ví dụ {}: bool = False.",
  "Write a default, for example {}: float = {n}.": "Viết giá trị mặc định, ví dụ {}: float = {}.",
  "Give the parameter one of those types.": "Cho tham số một trong các kiểu đó.",
  "Divide only by values above {n} and check each weight before you return it.": "Chỉ chia cho giá trị lớn hơn {} và kiểm tra từng tỷ trọng trước khi trả về.",
  "Clip each weight at {n}, then divide by their sum.": "Cắt mỗi tỷ trọng ở mức {}, rồi chia cho tổng của chúng.",
  "Divide each weight by their sum before you return them.": "Chia mỗi tỷ trọng cho tổng của chúng trước khi trả về.",
  "Remove hash(), id() and anything that depends on the process or on the order of a set. A version must give the same weights again.":
    "Bỏ hash(), id() và mọi thứ phụ thuộc vào tiến trình hay thứ tự của set. Một phiên bản phải cho lại cùng tỷ trọng.",
};
