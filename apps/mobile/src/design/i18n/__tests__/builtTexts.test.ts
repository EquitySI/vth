import path from "node:path";
import { limitLines } from "../../../screens/trading-shared/words";
import { receiptText } from "../../../screens/chat/format";
import { TERMS } from "../../../screens/shared/__tests__/terms";
import { unmarked } from "../own";
import { translate } from "../translate";
import { builtTexts, FILLS, type BuiltText } from "./builtTexts";

// A sentence that the app builds from parts is looked up whole, so the catalog needs each of its forms: "{n} positions" beside
// "{n} position". Here every such text of the app is read in Vietnamese with 0, 1 and 2, and no English word may be left of it.

/** Built texts that are no sentence a person reads, each with the reason. */
const NO_SENTENCE: readonly [file: string, text: RegExp, why: string][] = [
  ["src/design/primitives/theme.ts", /^((light|dark) (blue|violet|teal|pink|graphite)|rgba?\(.*\))$/, "a color"],
  ["src/design/primitives/codeview.tsx", /^(Error|Warning) on line \d: Xyz$/, "the phone draws output, which has no such marks"],
  ["src/design/primitives/data.tsx", /^Point \d of \d:? Xyz$/, "no page of the phone draws this chart yet"],
  ["src/design/primitives/pointer.ts", / to /, "no page of the phone draws this chart yet"],
  ["src/design/primitives/runtimeline.tsx", /^Xyz\. Latest runs, oldest first: /, "no page of the phone draws this strip yet"],
  ["src/design/primitives/mobile.tsx", /^field /, "a name in the code"],
  ["src/design/primitives/reorderlist.tsx", /^Xyz (up|down)$/, "a name in the code"],
  ["src/features/settings/diagnostics.ts", /^/, "the diagnostics are for the developers, in English"],
  ["src/features/alerts/words.ts", /^No new bar of Xyz\. /, "a dataset always comes with its time"],
  ["src/design/primitives/agentmessage.tsx", /^Xyz to Xyz, Xyz$/, "each state of a message has a text of its own"],
  ["src/screens/account-detail/Block.tsx", / could not be refreshed$/, "each block has a text of its own"],
  ["src/screens/activity/Activity.tsx", /^read /, "a name in the code"],
  ["src/screens/agents/AgentPage.tsx", /^run /, "a name in the code"],
  ["src/screens/agents/AgentSkillsView.tsx", /^(own|shared|builtin) Xyz$/, "a name in the code"],
  ["src/screens/agents/page.ts", /^It goes to the trash of Xyz$/, "a part of a sentence below it"],
  ["src/screens/agents/page.ts", /^in \d (min|h|days)$/, "a part of \"Next in 2 h\""],
  ["src/screens/app-shell/ConnectionNotice.tsx", /^Cannot reach (the computer at )?Xyz$/, "the name and the address come together"],
  ["src/screens/chat/Chat.tsx", /^(done|waiting|working|failed) Xyz$/, "a name in the code"],
  ["src/screens/chat/Conversation.tsx", /^Ask Plain chat$/, "a chat without an agent has the name of its harness"],
  ["src/screens/chat/format.ts", /^\d\s(tokens?\sin|out)$/, "a part of the receipt, below"],
  ["src/screens/shared/flips.ts", /^switch /, "a name in the code"],
  ["src/screens/trading-shared/useHalt.tsx", /^Xyz on Xyz$/, "a part of \"The halt of {} on {} is not confirmed\""],
  ["src/screens/trading-shared/words.ts", /^(\d orders?|Order .*|Day Xyz)$/, "a part of the limits, below"],
];

/** Words that are the same in Vietnamese. */
const TERM = new RegExp(`(?<![\\p{L}])(${[...TERMS, "byte", "KiB", "MiB", "checksum", "harness"].sort((a, b) => b.length - a.length).join("|")})(?![\\p{L}])`, "giu");
const wordsOf = (text: string): string[] => FILLS.reduce((rest, fill) => rest.split(unmarked(fill)).join(" "), unmarked(text)).replace(TERM, " ").match(/\p{L}{2,}/gu) ?? [];

/** The English words that are left of a text in Vietnamese, and a comma that a number took with it and the sentence has too. */
function leftOf(text: string): string[] {
  const english = new Set(wordsOf(text));
  const read = translate(text, "vi");
  return [...wordsOf(read).filter((word) => english.has(word)), ...(read.match(/,,/g) ?? [])];
}

/** What a failure says: the text, and what a person reads. */
const said = (text: string): string => `${unmarked(text)} => ${unmarked(translate(text, "vi"))}`;

describe("a text built from parts", () => {
  let texts: BuiltText[] = [];
  beforeAll(() => {
    texts = builtTexts(path.resolve(__dirname, "../../../.."));
  }, 120_000);

  it("is read from the source, with 0, 1 and 2 where a number stands", () => {
    const forms = texts.filter(({ at }) => at.startsWith("src/screens/account-detail/AccountDetailView.tsx")).flatMap(({ ways }) => ways);
    expect(forms).toEqual(expect.arrayContaining(["1,234.50 in 0 positions", "1,234.50 in 1 position", "1,234.50 in 2 positions"]));
    expect(texts.length).toBeGreaterThan(500);
  });

  it("has each of its forms in Vietnamese", () => {
    const open: string[] = [];
    const used = new Set<RegExp>();
    for (const { at, ways } of texts) {
      const [first = ""] = ways;
      if (ways.some((way) => leftOf(way).length === 0)) {
        continue;
      }
      const apart = NO_SENTENCE.find(([file, text]) => at.startsWith(`${file}:`) && text.test(unmarked(first)));
      if (apart) {
        used.add(apart[1]);
      } else {
        open.push(`${at} ${said(first)}`);
      }
    }
    expect(open).toEqual([]);
    // An exception that nothing needs any more goes.
    expect(NO_SENTENCE.filter(([, text]) => !used.has(text)).map(([file, text]) => `${file} ${String(text)}`)).toEqual([]);
  });

  it("has each form of the limits of an account", () => {
    const lines = [null, "USDT"].flatMap((caps_currency) =>
      [null, "500"].flatMap((max_order_value) =>
        [null, "5000"].flatMap((max_notional_per_day) =>
          [null, 0, 1, 2].map((max_orders_per_day) => limitLines({ caps_currency, max_order_value, max_notional_per_day, max_orders_per_day }).join(", ")),
        ),
      ),
    );
    expect(lines.filter((line) => leftOf(line).length > 0).map(said)).toEqual([]);
    const ofDay = (count: number) => limitLines({ caps_currency: "USDT", max_order_value: "500", max_notional_per_day: "5000", max_orders_per_day: count }).join(", ");
    expect([0, 1, 2].map(ofDay)).toEqual(["0 orders", "1 order", "2 orders"].map((orders) => `Order 500 USDT, Day 5,000 USDT, ${orders}`));
    expect([0, 1, 2].map((count) => translate(ofDay(count), "vi"))).toEqual([0, 1, 2].map((count) => `Lệnh 500 USDT, Ngày 5,000 USDT, ${count} lệnh`));
  });

  it("has the halt that the computer did not carry out, alone and before each of the sentences that follow it", () => {
    const message = "The PC did not report demo_x as halted. Check the account on the PC.";
    const lines = [
      message,
      `${message} The PC did not confirm the halt, so it may still be trading. If it keeps failing, halt it at the PC.`,
      `${message} It may still be trading. The app sends no second halt: check the account on ${FILLS[0] ?? ""}.`,
    ];
    // An account of this name is no word of the catalog, so it stays.
    expect(lines.filter((line) => leftOf(line).some((word) => word !== "demo")).map(said)).toEqual([]);
  });

  it("has each form of the receipt under an answer", () => {
    const lines = [0, 1, 64].flatMap((seconds) =>
      [undefined, 0, 1, 2].flatMap((input_tokens) =>
        [undefined, 0, 1, 2].flatMap((output_tokens) => [undefined, 0.0049].map((total_cost_usd) => receiptText({ seconds, usage: { input_tokens, output_tokens, total_cost_usd } as never }))),
      ),
    );
    expect(lines.filter((line) => leftOf(line).length > 0).map(said)).toEqual([]);
    const took = (count: number) => receiptText({ seconds: 12, usage: { input_tokens: count, output_tokens: 86 } as never }).replace(/\u00a0/g, " ");
    expect([0, 1, 2].map(took)).toEqual(["0 tokens in", "1 token in", "2 tokens in"].map((tokens) => `12 s · ${tokens}, 86 out`));
    expect([0, 1, 2].map((count) => translate(took(count), "vi"))).toEqual([0, 1, 2].map((count) => `12 s · ${count} token vào, 86 ra`));
  });

  it("has these texts of one form too, which no state of a page draws", () => {
    const lines = [
      "Morning brief",
      "New orders on it are refused until someone resumes it on the PC.",
      "Opens a menu",
      "Reading...",
      "Starting the install...",
      "This vth is the desktop app's bundled build; the app replaces it, not this page.",
      "This vth runs from a source checkout, so update it with git in its folder.",
    ];
    // "app", "git" and "menu" are the same words in Vietnamese.
    expect(lines.filter((line) => translate(line, "vi") === line)).toEqual([]);
  });
});
