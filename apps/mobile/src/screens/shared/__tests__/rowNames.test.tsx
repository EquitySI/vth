import { Platform } from "react-native";
import { cleanup, screen } from "@testing-library/react-native";
import type { ReactElement } from "react";
import { createBotsApi } from "../../../api/bots";
import { createLiveApi } from "../../../api/live";
import { createResearchApi } from "../../../api/research";
import { iosName } from "../../../design/primitives/__tests__/iosName";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { Bots } from "../../bots/Bots";
import { botsPc } from "../../bots/__tests__/pc";
import { chatApiOf } from "../../chat/ChatScreen";
import { Datasets } from "../../datasets/Datasets";
import { Runs } from "../../runs/Runs";
import { fullPc } from "../../runs/__tests__/pc";
import { Schedules } from "../../schedules/Schedules";
import { TradingLive } from "../../trading-live/TradingLive";
import { livePc } from "../../trading-shared/__tests__/pc";
import { NowProvider } from "../clock";

// The screen reader's name of a row on iOS holds its status and its mark, in the words the row shows. iOS reads a view
// inside a text, as a dot or a badge is, as one placeholder character. Android reads their words, and keeps its names.

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

const go = jest.fn();
const research = () => createResearchApi(fullPc().transport);
const live = () => createLiveApi(livePc().transport, "Phone");
const bots = () => createBotsApi(botsPc().transport);

/** Each kind of row: its screen, the title of one row, and the words of its status and mark in English and Vietnamese. */
const ROWS: [string, () => ReactElement, string, { en: string[]; vi: string[] }][] = [
  ["run", () => <Runs api={research()} onNavigate={go} />, "r_1", { en: ["Succeeded"], vi: ["Thành công"] }],
  ["dataset", () => <Datasets api={research()} onNavigate={go} open={null} />, "binance_spot_1d", { en: ["Valid"], vi: ["Hợp lệ"] }],
  ["live account", () => <TradingLive api={live()} navigate={go} />, "binance:main", { en: ["Trading enabled", "Live"], vi: ["Đã bật giao dịch", "Live"] }],
  ["sandbox account", () => <TradingLive api={live()} navigate={go} />, "fake:main", { en: ["Ready", "Sandbox"], vi: ["Sẵn sàng", "Sandbox"] }],
  ["bot", () => <Bots api={bots()} chat={chatApiOf(botsPc().transport)} navigate={go} />, "Scout", { en: ["Idle"], vi: ["Đang rảnh"] }],
  ["schedule", () => <Schedules api={bots()} botId="analyst" navigate={go} onBack={go} />, "Schedule morning", { en: ["Active"], vi: ["Đang dùng"] }],
];

const platform = Platform.OS;

beforeEach(() => setWidth(390));

afterEach(async () => {
  await cleanup();
  Platform.OS = platform;
});

type Element = ReturnType<typeof screen.getByText>;

async function rowOf(screenOf: () => ReactElement, title: string, locale: "en" | "vi"): Promise<Element> {
  await renderIn(<NowProvider now={new Date()}>{screenOf()}</NowProvider>, "light", locale);
  let row: Element | null = (await screen.findAllByText(title))[0]!;
  while (row && row.props.accessibilityRole !== "button") {
    row = row.parent as Element | null;
  }
  return row!;
}

const nameOf = async (...of: Parameters<typeof rowOf>) => iosName(await rowOf(...of));

const textOf = (node: Element | string): string => (typeof node === "string" ? node : node.children.map((child) => textOf(child as Element | string)).join(""));

/** The lines of a row that have a name of their own: that name, and the text they show. */
function namedLines(node: Element): { name: string; shows: string }[] {
  const own = node.type === "Text" && node.props.accessibilityLabel ? [{ name: String(node.props.accessibilityLabel), shows: textOf(node) }] : [];
  return [...own, ...node.children.flatMap((child) => (typeof child === "string" ? [] : namedLines(child as Element)))];
}

describe.each(["en", "vi"] as const)("the name of a row on iOS (%s)", (locale) => {
  it.each(ROWS)("holds the status and the mark of a %s", async (_kind, screenOf, title, words) => {
    Platform.OS = "ios";
    const name = await nameOf(screenOf, title, locale);

    expect(name.split(", ")).toContain(title);
    for (const word of words[locale]) {
      expect(name.split(/, |\. /)).toContain(word);
      expect(screen.getAllByText(word).length).toBeGreaterThan(0);
    }
    expect(name).not.toContain("\uFFFC");
  });

  it.each(ROWS)("says nothing that the lines of a %s do not show", async (_kind, screenOf, title) => {
    Platform.OS = "ios";
    const lines = namedLines(await rowOf(screenOf, title, locale));

    expect(lines.length).toBeGreaterThan(0);
    for (const { name, shows } of lines) {
      for (const word of name.split(", ")) {
        expect(shows).toContain(word);
      }
    }
  });
});

it.each(ROWS)("gives the lines of a %s no name of their own on Android", async (_kind, screenOf, title) => {
  Platform.OS = "android";

  expect(await nameOf(screenOf, title, "en")).toContain("\uFFFC");
});
