// Words of the profiles screens that the design's catalog lacks: English text as the key, Vietnamese as the value.
// Only the package that takes over these screens edits this file.
export const profiles: Readonly<Record<string, string>> = {
  // The validator reads the YAML text of a profile (`profiles validate -`), where the design read a file path.
  "Check a profile": "Kiểm tra hồ sơ",
  "No backtest can use it. Fix the fields below, then check the profile again.":
    "Không backtest nào dùng được hồ sơ này. Sửa các trường bên dưới rồi kiểm tra lại hồ sơ.",
  "Profile (YAML)": "Hồ sơ (YAML)",
  "Paste the YAML of a profile.": "Dán YAML của một hồ sơ.",
  "Reads the YAML of one profile and lists every problem in it, field by field. It changes nothing.":
    "Đọc YAML của một hồ sơ và liệt kê mọi vấn đề trong đó, theo từng trường. Không thay đổi gì.",
  "Fix these in the text and press Validate again. Nothing was saved or changed.":
    "Sửa trong văn bản rồi bấm Kiểm tra lại. Chưa lưu hay đổi gì.",
  "{} Check the text and press Validate again.": "{} Kiểm tra văn bản rồi bấm Kiểm tra lại.",
  "The profile could not be checked": "Không kiểm tra được hồ sơ",
  "Reading the profile...": "Đang đọc hồ sơ...",
  "The profile is valid": "Hồ sơ hợp lệ",
  "The profile is invalid ({})": "Hồ sơ không hợp lệ ({})",
  // Where a profile comes from: official, or community from a plugin.
  "All sources": "Mọi nguồn",
  "Where this profile comes from": "Hồ sơ này đến từ đâu",
  // The label of a problem that names no field: the profile itself.
  "profile": "profile",

  // the plugin that installed a profile (FINAL-22)
  "Official profile from the plugin {}": "Profile chính thức từ plugin {}",
  "An official profile is a YAML file of rules: fees, lot size, leverage and sessions, with no code.":
    "Profile chính thức là một file YAML quy tắc: phí, lot size, đòn bẩy và phiên, không có code.",
  "A community profile is a YAML file of rules: fees, lot size, leverage and sessions, with no code.":
    "Profile cộng đồng là một file YAML quy tắc: phí, lot size, đòn bẩy và phiên, không có code.",
};
