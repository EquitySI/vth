import * as Linking from "expo-linking";
import { formatBaseUrl } from "../../api/http";

/** Route of the Web Tutorial page on the paired server. */
export const TUTORIAL_PATH = "/tutorial";

export interface TutorialTarget {
  scheme: "http" | "https";
  host: string;
  port: number;
}

export type OpenTutorialResult = "opened" | "unpaired" | "failed";

export const TUTORIAL_UNPAIRED_HINT =
  "Pair this phone with a PC to open the Web Tutorial.";
export const TUTORIAL_FAILED_HINT =
  "Could not open the tutorial. Check that this phone can reach the PC server.";

/** `${scheme}://${host}:${port}/tutorial` for the paired server, or null when not paired. */
export function buildTutorialUrl(pairing: TutorialTarget | null | undefined): string | null {
  if (!pairing || !pairing.host) return null;
  return `${formatBaseUrl(pairing.scheme, pairing.host, pairing.port)}${TUTORIAL_PATH}`;
}

/** Opens the paired server's Web Tutorial in the browser; never throws. */
export async function openTutorial(
  pairing: TutorialTarget | null | undefined
): Promise<OpenTutorialResult> {
  const url = buildTutorialUrl(pairing);
  if (!url) return "unpaired";
  try {
    await Linking.openURL(url);
    return "opened";
  } catch {
    return "failed";
  }
}
