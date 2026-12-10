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
};
