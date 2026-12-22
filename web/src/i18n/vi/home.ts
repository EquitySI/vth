// Words of the home screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const home: Readonly<Record<string, string>> = {
  // The live accounts' line, which lists only the parts that are not 0: any of the four, in this order.
  "{n} trading": "{} đang giao dịch",
  "{n} trading, {}": "{} đang giao dịch, {}",
  "{n} halted": "{} đã Halt",
  "{n} halted, {}": "{} đã Halt, {}",
  "{n} needs sign-in": "{} cần đăng nhập",
  "{n} needs sign-in, {}": "{} cần đăng nhập, {}",
  "{n} need sign-in": "{} cần đăng nhập",
  "{n} need sign-in, {}": "{} cần đăng nhập, {}",
  "{n} ready": "{} sẵn sàng",

  // Generate examples: what the real command words and what its screen adds to the design's
  "Demo alphas, simulated data, runs and agents, made on this PC": "Alpha mẫu, dữ liệu mô phỏng, lượt chạy và agent, tạo trên PC này",
  "Alphas, data, runs and agents to start from": "Alpha, dữ liệu, lượt chạy và agent để bắt đầu",
  "the department research and {n} agents from templates; they are created, not started": "phòng ban research và {} agent từ mẫu; chỉ tạo, chưa khởi động",
  "{n} alphas, {n} dataset, {n} runs, {n} optimizations, {n} department, {n} agents.": "{} alpha, {} dataset, {} lượt chạy, {} lần tối ưu, {} phòng ban, {} agent.",
  "Generate examples makes demo alphas, simulated data, runs and agents on this PC, so there is something to open. Nothing leaves this PC.":
    "Tạo ví dụ sẽ sinh alpha mẫu, dữ liệu mô phỏng, lượt chạy và agent trên PC này để bạn có thứ để mở. Không có gì rời khỏi PC này.",
  "download the simulated dataset {}": "tải dataset mô phỏng {}",
  "backtest the example book {}": "backtest sổ ví dụ {}",
  "a two-leg example book, long stocks hedged by a short future, on two simulated profiles and the dataset example_fut":
    "một sổ ví dụ hai chân, mua cổ phiếu và bán khống hợp đồng tương lai để phòng hộ, trên hai profile mô phỏng và dataset example_fut",
  "What Generate examples makes": "Tạo ví dụ sẽ tạo ra gì",
  "Demo alphas, simulated data, runs and bots, made on this PC": "Alpha mẫu, dữ liệu mô phỏng, lượt chạy và bot, tạo trên PC này",
  "The examples were generated on {d}: {n} steps done.": "Ví dụ đã được tạo lúc {}: xong {} bước.",
  "The examples were generated on {d}: {n} steps done, {n} failed.": "Ví dụ đã được tạo lúc {}: xong {} bước, {} bước lỗi.",
  "The examples were generated: {n} steps done.": "Ví dụ đã được tạo: xong {} bước.",
  "The examples were generated: {n} steps done, {n} failed.": "Ví dụ đã được tạo: xong {} bước, {} bước lỗi.",
  "The guide {} is in your home folder.": "Hướng dẫn {} nằm trong thư mục home của bạn.",

  // Home's new cards (UX11-36): the words the design's catalog lacks.
  "{}, Sharpe {n}": "{}, chỉ số Sharpe {}",
  "{n} agent, none replying now": "{} agent, không agent nào đang trả lời",
  "{n} agents, none replying now": "{} agent, không agent nào đang trả lời",
  "{n} of {n} agent replying now": "{}/{} agent đang trả lời",
  "of {n} agent": "trên {} agent",
  "All {n} datasets are up to date": "Cả {} dataset đều đã mới nhất",
  "The dataset is up to date": "Dataset đã mới nhất",
  "No successful backtest this week": "Tuần này chưa có backtest nào thành công",
  "No agents yet. Make one under Agents.": "Chưa có agent. Tạo agent ở mục Agents.",
  "Nothing is running. Backtests, optimizations and downloads show here while they work.":
    "Không có gì đang chạy. Backtest, tối ưu hóa và lượt tải hiện ở đây khi đang chạy.",

  // The palette's action
  "Alphas, data, runs and bots to start from": "Alpha, dữ liệu, lượt chạy và bot để bắt đầu",
};
