import { Platform } from "react-native";
import { cleanup, screen } from "@testing-library/react-native";
import type { ReactElement } from "react";
import { createLiveApi } from "../../../api/live";
import { androidName, iosName } from "../../../design/primitives/__tests__/iosName";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { setWidth } from "../../app-shell/__tests__/width";
import { Activity } from "../../activity/Activity";
import { HALTED } from "../../activity/__tests__/pictures";
import { Agents } from "../../agents/Agents";
import { createAgentsClient } from "../../agents/client";
import { world } from "../../agents/__tests__/world";
import { ago, botsPc, session } from "./botsPc";
import { AppSchedules } from "../../schedules/AppSchedules";
import { createSchedulesClient } from "../../schedules/client";
import { TradingLive } from "../../trading-live/TradingLive";
import { livePc } from "../../trading-shared/__tests__/pc";
import { NowProvider } from "../clock";

// The screen reader's name of a row on iOS holds its status and its mark, in the words the row shows. iOS reads a view
// inside a text, as a dot or a badge is, as one placeholder character, and Android reads that character and then their words.

jest.mock("expo-router", () => {
  const { useEffect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => useEffect(callback, [callback]), useRouter: jest.fn() };
});

const mockComputer: { transport: unknown } = { transport: null };
jest.mock("../../../connection/provider", () => ({ useConnection: () => ({ state: "connected", ...mockComputer, server: null, ...jest.requireActual("../../../connection/__tests__/connected").pairedAs(null) }) }));

const go = jest.fn();
/** A computer whose Scout asks for something in a chat. */
const agentsPc = () => world({ chats: [session("s_ask", { bot_id: "scout", title: "Fees", work: { state: "waiting", activity: null, since: null, needs: { kind: "confirm", command: "data download", at: ago(5) } } })] });
function activityPc() {
  const pc = world();
  pc.activity = [{ ...HALTED, title: "okx:main", agent_id: null, session: null }];
  return pc;
}
const live = () => createLiveApi(livePc().transport, "Phone");

/** Each kind of row: its screen, the title of one row, and the words of its status and mark in English and Vietnamese. */
const ROWS: [string, () => ReactElement, string, { en: string[]; vi: string[] }][] = [
  ["live account", () => <TradingLive api={live()} onOpen={go} />, "binance:main", { en: ["Trading enabled", "Live"], vi: ["Đã bật giao dịch", "Live"] }],
  ["sandbox account", () => <TradingLive api={live()} onOpen={go} />, "fake:main", { en: ["Ready", "Sandbox"], vi: ["Sẵn sàng", "Sandbox"] }],
  ["thing that happened", () => <Activity address={{ filter: "all" }} />, "okx:main", { en: ["Unread", "Critical"], vi: ["Chưa đọc", "Nghiêm trọng"] }],
  [
    "schedule",
    () => <AppSchedules client={createSchedulesClient(botsPc().transport)} adding={null} onOpen={go} onAdd={go} onClose={go} onSwitched={go} />,
    "Schedule morning",
    { en: ["Next in 10 h"], vi: ["Lần tới sau 10 giờ"] },
  ],
];

const platform = Platform.OS;

beforeEach(() => {
  setWidth(390);
  mockComputer.transport = activityPc().transport;
});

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
  const own = node.props.accessibilityLabel && !node.props.accessible ? [{ name: String(node.props.accessibilityLabel), shows: textOf(node) }] : [];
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

describe.each(["en", "vi"] as const)("the name of a row on Android (%s)", (locale) => {
  it.each(ROWS)("holds the status and the mark of a %s once, and no sign for a picture", async (_kind, screenOf, title, words) => {
    Platform.OS = "android";
    const name = androidName(await rowOf(screenOf, title, locale));

    expect(name).toContain(title);
    expect(name).not.toContain("\uFFFC");
    for (const word of words[locale]) {
      expect(name.split(word)).toHaveLength(2);
    }
  });
});

it.each([["en", "1 waits for you"], ["vi", "1 đang chờ bạn"]] as const)("the name of an agent's row holds that it waits for the person (%s)", async (locale, words) => {
  Platform.OS = "ios";
  const agents = () => <Agents client={createAgentsClient(agentsPc().transport)} creating={false} onOpen={go} onNew={go} onCreated={go} onClose={go} />;
  expect((await nameOf(agents, "Scout", locale)).split(", ")).toEqual(expect.arrayContaining(["Scout", "Fees", words]));
});
