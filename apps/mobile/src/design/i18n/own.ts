// A text that the computer sent, or that a person gave there: the name of an agent, what a role does, the title of a chat. The
// catalog is for the words of the app, and a pattern of it ("Runs {}") would take the first words of such a text and leave the
// rest. So a text of somebody else is marked where it is drawn, alone or inside a sentence of the app, and the translator
// leaves what stands between the marks as it is. The marks are the ones that keep a text of another direction apart from the
// sentence around it (Unicode's isolates). `Host` takes them out before the text reaches React Native.

const START = "\u2068";
const END = "\u2069";
const MARKS = /[\u2068\u2069]/g;

/** The words of somebody else, in their own language. */
export function own(text: string): string {
  return text === "" ? text : `${START}${unmarked(text)}${END}`;
}

/** The whole text is somebody else's. */
export function isOwn(text: string): boolean {
  return text.startsWith(START) && text.indexOf(END) === text.length - 1;
}

export function unmarked(text: string): string {
  return text.includes(START) || text.includes(END) ? text.replace(MARKS, "") : text;
}
