import { describe, expect, it } from "vitest";

// The families of the app (FINAL-77): the body and every control take `--font-family-sans`, code and numbers the mono
// token, and no rule or component names a family of its own. The tokens' own declarations are checked in design-kit.

const sheets = import.meta.glob("../src/**/*.css", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const sources = import.meta.glob(["../src/**/*.tsx", "../src/**/*.ts", "!../src/design/tokens/tokens.ts"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;

const FROM_A_TOKEN = /^(var\(--font-family-(sans|mono)\)|var\(--mono\)|inherit)$/;

const styles = sheets["../src/styles.css"] ?? "";

/** Every `font-family` and `font` of a sheet outside its comments, with the value it gives. */
function fontRules(text: string): { property: string; value: string }[] {
  const code = text.replace(/\/\*[\s\S]*?\*\//g, "");
  return [...code.matchAll(/(?<=^|[{;\s])(font-family|font)\s*:\s*([^;}]+)/g)].map((found) => ({ property: found[1] ?? "", value: (found[2] ?? "").trim() }));
}

describe("the font families", () => {
  it("come from the tokens in every rule of every sheet", () => {
    const own = Object.entries(sheets).flatMap(([file, text]) => fontRules(text).filter((rule) => !FROM_A_TOKEN.test(rule.value)).map((rule) => `${file}: ${rule.property}: ${rule.value}`));
    expect(own).toEqual([]);
  });

  it("are named by no component either: a family in the markup is `inherit`", () => {
    const own = Object.entries(sources).flatMap(([file, text]) => [...text.matchAll(/fontFamily\s*[=:]\s*["'`]([^"'`]*)["'`]/g)].filter((found) => found[1] !== "inherit").map((found) => `${file}: ${found[1] ?? ""}`));
    expect(own).toEqual([]);
  });

  it("give the mono of numbers and code from its token", () => {
    expect([...styles.matchAll(/--mono\s*:\s*([^;]+);/g)].map((found) => found[1])).toEqual(["var(--font-family-mono)"]);
  });

  it("give the body the family, the size and the line height of the tokens", () => {
    const body = /^body\s*\{([^}]*)\}/m.exec(styles)?.[1] ?? "";
    expect(body).toContain("font-family: var(--font-family-sans)");
    expect(body).toContain("font-size: var(--font-size-md)");
    expect(body).toContain("line-height: var(--line-height-normal)");
    expect(fontRules(body).map((rule) => rule.property)).toEqual(["font-family"]);
  });
});
