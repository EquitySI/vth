// The texts of the address-and-code pairing (Spec 30 section 12.8), in the app's two languages.
// The texts both pairing screens already had stay in `src/i18n` (`t.pair`).

import { useI18n, type Locale } from "../../i18n";

const en = {
  title: "Pair with a PC",
  intro:
    "On your PC, run vth remote pair. It shows an address and a code. Type them here. " +
    "Nothing is sent until you check the address on the next step.",
  addressLabel: "Address shown on your PC",
  addressHint: "The link, or just the address and the port.",
  codeLabel: "Code",
  codeHint:
    "8 letters and numbers, like ABCD-EFGH. Capitals or not, with or without the dash.",
  nameLabel: "Name of this phone",
  nameProblem: "Enter a name of 1 to 64 characters.",
  next: "Next",
  checkTitle: "Check that this is the address on your PC",
  server: "Server",
  address: "Address",
  network: "Network",
  pair: "Pair",
  notSent: "Nothing has been sent yet. Pair sends the code to this address only.",
  change: "Change the address or the code",
  sending: "Pairing with the PC...",
  lockedHint:
    "Pairing is paused for this phone so the code cannot be guessed. If the code on the PC has " +
    "expired, make a new one there.",
  badAddress: "This is not the address shown on your PC",
  badLink: "This is not a Vector Trading Harness pairing link",
  httpsNoFingerprint:
    "Open the link from the PC's pair page so the app gets the certificate fingerprint",
  codeInvalid: "The code is wrong, used or expired. Make a new one on the PC.",
  unreachable: (address: string) =>
    `Cannot reach ${address}. Is vth serve --remote running, and is this phone on the same ` +
    "network or VPN?",
};

export type PairStrings = typeof en;

const vi: PairStrings = {
  title: "Ghép nối với PC",
  intro:
    "Trên PC, chạy vth remote pair. PC hiện một địa chỉ và một mã. Nhập cả hai vào đây. " +
    "Chưa có gì được gửi đi cho đến khi bạn kiểm tra địa chỉ ở bước sau.",
  addressLabel: "Địa chỉ hiện trên PC",
  addressHint: "Đường liên kết, hoặc chỉ địa chỉ và cổng.",
  codeLabel: "Mã",
  codeHint: "8 chữ và số, ví dụ ABCD-EFGH. Chữ hoa hay thường, có hoặc không có dấu gạch.",
  nameLabel: "Tên điện thoại này",
  nameProblem: "Nhập tên từ 1 đến 64 ký tự.",
  next: "Tiếp",
  checkTitle: "Kiểm tra rằng đây là địa chỉ trên PC của bạn",
  server: "Máy chủ",
  address: "Địa chỉ",
  network: "Mạng",
  pair: "Ghép nối",
  notSent: "Chưa có gì được gửi đi. Ghép nối chỉ gửi mã đến địa chỉ này.",
  change: "Đổi địa chỉ hoặc mã",
  sending: "Đang ghép nối với PC...",
  lockedHint:
    "Ghép nối tạm dừng trên điện thoại này để không ai đoán được mã. Nếu mã trên PC đã hết hạn, " +
    "hãy tạo mã mới ở đó.",
  badAddress: "Đây không phải địa chỉ hiện trên PC của bạn",
  badLink: "Đây không phải liên kết ghép nối của Vector Trading Harness",
  httpsNoFingerprint:
    "Mở liên kết từ trang ghép nối của PC để ứng dụng nhận được vân tay chứng chỉ",
  codeInvalid: "Mã sai, đã dùng hoặc đã hết hạn. Hãy tạo mã mới trên PC.",
  unreachable: (address: string) =>
    `Không kết nối được ${address}. vth serve --remote có đang chạy không, và điện thoại có ` +
    "cùng mạng hoặc VPN không?",
};

const STRINGS: Record<Locale, PairStrings> = { en, vi };

export function usePairStrings(): PairStrings {
  return STRINGS[useI18n().locale];
}
