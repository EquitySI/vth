import type { PairFailure } from "./state";

// What went wrong with a pairing, in words. The catalog has each of them in Vietnamese (design/i18n/vi/appsettings.ts).

const NEW_CODE = "Make a new one on the computer.";

/** Under the Code field: why the code did not work. */
export function codeText(failure: PairFailure | null): string | undefined {
  if (failure?.kind !== "CODE") {
    return undefined;
  }
  switch (failure.answer) {
    case "wrong": {
      const { triesLeft: left } = failure;
      if (!left) {
        return "This code is wrong. Check it on the computer and type it again.";
      }
      return left === 1
        ? "This code is wrong. Check it on the computer and type it again. 1 try left."
        : `This code is wrong. Check it on the computer and type it again. ${left} tries left.`;
    }
    case "used":
      return `This code was used already. ${NEW_CODE}`;
    case "expired":
      return `This code has expired. ${NEW_CODE}`;
    default:
      return `The code is wrong, used or expired. ${NEW_CODE}`;
  }
}

/** Under the Address field. */
export function addressText(failure: PairFailure | null): string | undefined {
  switch (failure?.kind) {
    case "BAD_ADDRESS":
      return failure.link ? "This is not a pairing link of Vector Trading" : "This is not the address the computer shows";
    case "HTTPS_NO_FP":
      return "Open the link from the computer's pair page so the app gets the certificate fingerprint";
    default:
      return undefined;
  }
}
