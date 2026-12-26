import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { screen } from "@testing-library/react-native";
import { CodeView, StatBar } from "..";
import { noop, renderIn } from "./harness";

// Words for the screen reader alone stand in the name of what they are about. In a text of no height Android draws them, and
// iOS keeps their width.

const texts = () => JSON.stringify(screen.toJSON());

describe.each(["en", "vi"] as const)("words that only a screen reader says (%s)", (locale) => {
  const t = (en: string, vi: string) => (locale === "vi" ? vi : en);

  it("a count that opens something says so in its name, and the page does not hold the words", async () => {
    await renderIn(<StatBar label="Stats" items={[{ label: "Unread", value: "5", note: "1 waits for you", onPress: noop, openLabel: "Open" }]} />, "light", locale);
    expect(screen.getByRole("button", { name: t("Unread, 5, 1 waits for you, Open", "Chưa đọc, 5, 1 đang chờ bạn, Mở") })).toBeTruthy();
    expect(screen.queryByText(t("Open", "Mở"), { exact: false })).toBeNull();
  });

  it("a count without its number does not say one", async () => {
    await renderIn(<StatBar label="Stats" items={[{ label: "Unread", value: "5", loading: true, onPress: noop, openLabel: "Open" }]} />, "light", locale);
    expect(screen.getByRole("button", { name: t("Unread, Open", "Chưa đọc, Mở") })).toBeTruthy();
  });

  it("a marked line of code says its mark at the icon, and the page does not hold the words", async () => {
    await renderIn(<CodeView label="Alpha" code={"def alpha(df):\n    return df.close"} marks={[{ line: 2, severity: "error", message: "unused" }]} />, "light", locale);
    expect(screen.getByRole("image", { name: /2: unused/ })).toBeTruthy();
    expect(screen.queryByText(/unused/)).toBeNull();
    expect(texts()).not.toContain('"opacity":0');
  });
});

it("no primitive hides words in a text of no height", () => {
  const folder = join(__dirname, "..");
  const hiding = readdirSync(folder).filter((name) => name.endsWith(".tsx") && /height: 0, opacity: 0/.test(readFileSync(join(folder, name), "utf8")));
  expect(hiding).toEqual([]);
});
