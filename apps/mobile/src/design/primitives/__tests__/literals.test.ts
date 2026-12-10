import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

// The colours live in src/design/tokens and nowhere else: not as a hex, rgb() or hsl() literal in a control. A colour
// worked out from a token (theme.ts mixes two) is no literal.
const SRC = join(__dirname, "..", "..", "..");
const KIT = [join(SRC, "design"), join(SRC, "screens"), join(SRC, "theme")];

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      return name === "__tests__" || name === "tokens" ? [] : files(path);
    }
    return /\.tsx?$/.test(name) ? [path] : [];
  });
}

describe("colours", () => {
  it("are not written as literals outside the tokens", () => {
    const found = KIT.flatMap(files).flatMap((file) =>
      readFileSync(file, "utf8")
        .split("\n")
        .flatMap((line, at) => (/#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl)a?\(\s*\d/.test(line) ? [`${relative(SRC, file)}:${at + 1}: ${line.trim()}`] : [])),
    );
    expect(found).toEqual([]);
  });
});
