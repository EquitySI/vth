import type { IsoTime } from "./common";

// This phone or tablet as a computer knows it, and what a computer answers to a pairing code that did not work.

/** This device on the computer the app is on. Its name there is given when it is paired; no command changes it later. */
export interface ThisDevice {
  id: string;
  name: string;
  paired_at: IsoTime;
}

/** Why a pairing code was refused. A computer with an older vth does not say it. */
export type CodeAnswer = "wrong" | "used" | "expired";
