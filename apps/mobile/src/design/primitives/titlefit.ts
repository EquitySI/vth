import { useContext, useState } from "react";
import { useWindowDimensions, type LayoutChangeEvent } from "react-native";
import { TextScaleContext } from "../../theme/ThemeProvider";
import { useT } from "../i18n";
import { unmarked } from "../i18n/own";

// How large a title may be drawn. The text size of the app and that of the phone multiply each other, and at the largest of both
// one word ("Computers") is wider than a phone: the system then breaks it between two letters. So a title grows with them until
// its longest word is as wide as its room, and not over that. It is never smaller than it is without any enlargement.

/** The most a letter of a bold title takes, in sizes of the text. A little too much makes a huge title a little smaller; too little
 * would break it. */
const WIDEST: readonly (readonly [RegExp, number])[] = [
  [/[ijlI.,:;'|!]/, 0.32],
  [/[frt()/-]/, 0.45],
  [/[a-ln-vx-zđ0-9]/, 0.64],
  [/[mw]/, 0.9],
  [/[A-LN-VX-ZĐ_]/, 0.77],
];
const ANY = 1.05;

/** The most the longest word takes, in sizes of the text. The marks over and under a letter take no width. */
export function longestWord(text: string): number {
  const widths = text.split(/\s+/).map((word) => {
    let sum = 0;
    for (const letter of word.normalize("NFD").replace(/[\u0300-\u036f]/g, "")) {
      sum += WIDEST.find(([letters]) => letters.test(letter))?.[1] ?? ANY;
    }
    return sum;
  });
  return Math.max(...widths);
}

export interface TitleFit {
  /** For the style, before the text size of the app, which every text gets on its own. */
  fontSize: number;
  /** For the text itself: how far the text size of the phone may enlarge it. */
  maxFontSizeMultiplier: number | undefined;
  /** How wide the longest word is as it is drawn. */
  word: number;
  /** Whether it is drawn larger than without any enlargement. */
  grown: boolean;
}

/** How wide the room of a title is, and what tells it: a page beside another one is narrower than the window, so what is around
 * the title says its width once it is laid out. Until then it is `first`. */
export function useRoom(first: number): [number, (event: LayoutChangeEvent) => void] {
  const [room, setRoom] = useState(first);
  return [room, (event) => setRoom(event.nativeEvent.layout.width)];
}

/** The size of a title of `usual` points that has `room` points for a line. */
export function useTitleFit(title: string, usual: number, room: number): TitleFit {
  const t = useT();
  const inApp = useContext(TextScaleContext);
  const { fontScale } = useWindowDimensions();
  const longest = longestWord(unmarked(t(title)));
  const asked = Math.round(usual * inApp);
  const most = Math.max(usual, Math.floor(room / longest));
  const drawn = Math.min(asked * fontScale, most);
  const fit = { word: Math.ceil(longest * drawn), grown: drawn > usual };
  if (asked * fontScale <= most) {
    return { ...fit, fontSize: usual, maxFontSizeMultiplier: undefined };
  }
  if (asked <= most) {
    return { ...fit, fontSize: usual, maxFontSizeMultiplier: most / asked };
  }
  // The text size of the app alone is too large: the phone then enlarges it no further.
  return { ...fit, fontSize: most / (inApp * Math.min(1, fontScale)), maxFontSizeMultiplier: 1 };
}
