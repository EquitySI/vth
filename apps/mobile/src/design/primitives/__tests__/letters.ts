import { StyleSheet, type TextStyle } from "react-native";

// How wide the bold letters of the iPhone's own font are, in sizes of the text: measured in the font itself. "Computers" is
// 4.94 sizes wide by it, and as wide on the simulator.
const WIDTH: Readonly<Record<string, number>> = {
  0: 0.638, 1: 0.467, 2: 0.589, 3: 0.616, 4: 0.632, 5: 0.61, 6: 0.639, 7: 0.563, 8: 0.631, 9: 0.639, a: 0.531,
  b: 0.581, c: 0.529, d: 0.58, e: 0.539, f: 0.337, g: 0.577, h: 0.568, i: 0.228, j: 0.227, k: 0.519, l: 0.228,
  m: 0.841, n: 0.558, o: 0.557, p: 0.577, q: 0.577, r: 0.343, s: 0.497, t: 0.335, u: 0.558, v: 0.512, w: 0.763,
  x: 0.506, y: 0.52, z: 0.491, A: 0.671, B: 0.627, C: 0.703, D: 0.692, E: 0.565, F: 0.541, G: 0.719, H: 0.718, I: 0.25,
  J: 0.535, K: 0.634, L: 0.536, M: 0.85, N: 0.709, O: 0.745, P: 0.603, Q: 0.745, R: 0.625, S: 0.617, T: 0.594,
  U: 0.703, V: 0.661, W: 0.95, X: 0.667, Y: 0.646, Z: 0.626, "-": 0.436, ":": 0.231, ".": 0.231, ",": 0.231,
  "?": 0.517, "!": 0.298, "'": 0.264, "(": 0.36, ")": 0.36, "/": 0.294, "&": 0.69, "+": 0.631, đ: 0.597, Đ: 0.713,
  ơ: 0.557, ư: 0.578, Ư: 0.703,
};

/** The longest word of a text, in sizes of the text. A letter with a mark is as wide as the letter; "_" and what is not in the
 * table as a wide capital. */
export function wordWidth(text: string): number {
  const letters = (word: string) => [...word.normalize("NFD").replace(/\p{M}/gu, "")];
  return Math.max(...text.split(" ").map((word) => letters(word).reduce((sum, letter) => sum + (WIDTH[letter] ?? 0.75), 0)));
}

/** How large the phone draws a text: its size with the app's own text size in it, times the phone's up to what the text allows. */
export function drawnSize(node: { props: Record<string, unknown> }, fontScale: number): number {
  const { fontSize = 14 } = StyleSheet.flatten(node.props.style as TextStyle) ?? {};
  return fontSize * Math.min(fontScale, Number(node.props.maxFontSizeMultiplier ?? fontScale));
}
