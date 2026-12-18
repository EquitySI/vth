import { codeProblem, fingerprintProblem, formatCode, plainFingerprint } from "../workers/addWorker";

// The desktop app as a remote of a main (DIST-07), pure: the form that pairs it and what each field must hold. The app
// pairs as a device of the platform `desktop` with the scope `operator`; the code is made at the main's own console
// with `vth remote pair --scope operator`. The token stays in the app's config folder and never reaches the page.

export interface PairForm {
  address: string;
  fingerprint: string;
  code: string;
  name: string;
  /** Pair was pressed with a field wrong: the fields say what. */
  tried: boolean;
}

export const EMPTY_FORM: PairForm = { address: "", fingerprint: "", code: "", name: "", tried: false };

/** Plain http is for a main on this same computer only: the app refuses it for any other address. */
export function plainHttp(address: string): boolean {
  return /^http:\/\//i.test(address.trim());
}

export function addressProblem(address: string): string | null {
  const text = address.trim();
  if (text === "") {
    return "Write the main's address as its console shows it: https://HOST:PORT.";
  }
  if (/^[a-z]+:\/\//i.test(text) && !/^https?:\/\//i.test(text)) {
    return "https://HOST:PORT, like https://100.101.102.103:8765.";
  }
  return null;
}

export function nameProblem(name: string): string | null {
  const text = name.trim();
  if (text === "") {
    return "Write a name: the main lists this computer by it.";
  }
  return text.length > 64 ? "At most 64 characters." : null;
}

/** Each field's problem, or null; the fingerprint is not asked for a main on this computer over plain http. */
export function formProblems(form: PairForm): { address: string | null; fingerprint: string | null; code: string | null; name: string | null } {
  return {
    address: addressProblem(form.address),
    fingerprint: plainHttp(form.address) && form.fingerprint.trim() === "" ? null : fingerprintProblem(form.fingerprint),
    code: codeProblem(form.code),
    name: nameProblem(form.name),
  };
}

export function formReady(form: PairForm): boolean {
  return Object.values(formProblems(form)).every((problem) => problem === null);
}

/** What the app is sent: the fingerprint without its colons, the code without its dash. */
export function requestOf(form: PairForm): { address: string; fingerprint: string; code: string; deviceName: string } {
  return { address: form.address.trim(), fingerprint: plainFingerprint(form.fingerprint), code: form.code.replace("-", ""), deviceName: form.name.trim() };
}

export { formatCode };
