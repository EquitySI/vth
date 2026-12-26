import type { ReactNode } from "react";
import { cleanup, screen } from "@testing-library/react-native";
import { SafeAreaInsetsContext } from "react-native-safe-area-context";
import type { AppPrefs } from "../../../design/contract/appPrefs";
import type { ScreenState } from "../../../design/contract/common";
import type { Computer } from "../../../design/contract/computers";
import { noop, renderIn, type Mode } from "../../../design/primitives/__tests__/harness";
import { traceTranslations } from "../../../design/i18n/translate";
import { setWidth } from "../../app-shell/__tests__/width";
import { AppShellView, type AppShellViewProps } from "../../app-shell/AppShellView";
import type { Connection } from "../../app-shell/ConnectionNotice";
import { FixedAppPrefs } from "../appPrefs";
import { NowProvider } from "../clock";
import { fullState } from "../state";
import { TERMS } from "./terms";

// Drawing a state of a screen of the app as its render test does: in the app's shell, on a phone and on a tablet, in
// English and in Vietnamese, with the edges of a device. What must hold on every screen is checked here for each of them.

export const NOW_ISO = "2026-12-06T09:00:00Z";
export const NOW = new Date(NOW_ISO);

/** A time before now, in minutes. */
export const ago = (minutes: number): string => new Date(NOW.getTime() - minutes * 60_000).toISOString().replace(/\.\d{3}Z$/, "Z");

export const PHONE = 390;
export const TABLET = 820;
export const LANDSCAPE = 1180;
export const EDGES = { top: 47, right: 21, bottom: 34, left: 13 };

export const WORKSTATION: Computer = {
  id: "c_workstation",
  name: "workstation",
  main: true,
  state: "connected",
  route: "vpn",
  address: "100.101.102.103:8765",
  version: "0.3.0",
  last_seen: NOW_ISO,
  paired_at: ago(40 * 24 * 60),
  working: 2,
  waiting: 2,
};
export const LAPTOP: Computer = { ...WORKSTATION, id: "c_laptop", name: "laptop", main: false, route: "lan", address: "192.168.1.24:8765", working: 0, waiting: 0 };
export const OFFICE: Computer = { ...WORKSTATION, id: "c_office", name: "office-server", main: false, state: "unreachable", address: "100.101.102.140:8765", working: null, waiting: null };
export const COMPUTERS: readonly Computer[] = [WORKSTATION, LAPTOP, OFFICE];

export interface FrameProps {
  address: string;
  connection?: Connection;
  computers?: ScreenState<Computer[]>;
  current?: string;
  prefs?: Partial<AppPrefs>;
  more?: boolean;
  sheet?: AppShellViewProps["sheet"];
  opening?: string;
  onComputer?: (id: string) => void;
  dragged?: AppShellViewProps["dragged"];
  onOpen?: (address: string) => void;
  onRetry?: () => void;
  children?: ReactNode;
}

export function Frame({ address, connection = "connected", computers = fullState([WORKSTATION], NOW_ISO), current, prefs, more, sheet = more ? "more" : undefined, opening, onComputer = noop, dragged, onOpen = noop, onRetry = noop, children }: FrameProps) {
  return (
    <SafeAreaInsetsContext.Provider value={{ ...EDGES, top: 0 }}>
      <NowProvider now={NOW}>
        <FixedAppPrefs part={prefs}>
          <AppShellView
            address={address}
            onOpen={onOpen}
            link={{ connection, onRetry }}
            computers={computers}
            current={current ?? computers.data?.[0]?.id ?? null}
            sheet={sheet}
            opening={opening}
            onComputer={onComputer}
            onComputersRetry={onRetry}
            dragged={dragged}
          >
            {children}
          </AppShellView>
        </FixedAppPrefs>
      </NowProvider>
    </SafeAreaInsetsContext.Provider>
  );
}

interface Json {
  type: string;
  props: Record<string, unknown>;
  children: (Json | string)[] | null;
}

const NAMED = ["accessibilityLabel", "accessibilityHint", "aria-label", "placeholder"] as const;

type Element = ReturnType<typeof screen.getByText>;

/** What an element shows, as one text: a line of several parts is one to a person. */
export const textOf = (node: Element | string): string => (typeof node === "string" ? node : node.children.map((child) => textOf(child as Element | string)).join(" ")).replace(/\s+/g, " ").trim();

/** Every text a person reads or hears in what is drawn. */
export function wordsShown(): string[] {
  const found: string[] = [];
  const visit = (node: Json | string | null) => {
    if (node === null || typeof node === "string") {
      return;
    }
    for (const name of NAMED) {
      const value = node.props[name];
      if (typeof value === "string") {
        found.push(value);
      }
    }
    // Texts side by side are one sentence to a person.
    let text = "";
    for (const child of node.children ?? []) {
      if (typeof child === "string") {
        text += child;
      } else {
        found.push(text);
        text = "";
        visit(child);
      }
    }
    found.push(text);
  };
  const root = screen.toJSON() as unknown as Json | Json[] | null;
  (Array.isArray(root) ? root : [root]).forEach(visit);
  return [...new Set(found.map((text) => text.replace(/\s+/g, " ").trim()).filter(Boolean))];
}

const VIETNAMESE = /[ăâđêôơưàằầèềìòồờùừỳáắấéếíóốớúứýảẳẩẻểỉỏổởủửỷãẵẫẽễĩõỗỡũữỹạặậẹệịọộợụựỵ]/i;
const TERM = new RegExp(`(?<![\\p{L}])(${[...TERMS].sort((a, b) => b.length - a.length).join("|")})(?![\\p{L}])`, "giu");

/** Every string in a value: the names and the texts of the data a state is drawn with. */
export function stringsIn(value: unknown, into: Set<string> = new Set()): Set<string> {
  if (typeof value === "string") {
    into.add(value);
  } else if (Array.isArray(value)) {
    value.forEach((item) => stringsIn(item, into));
  } else if (typeof value === "object" && value !== null) {
    Object.values(value).forEach((item) => stringsIn(item, into));
  }
  return into;
}

/** The texts of the app that are still English while it is drawn in Vietnamese. `data` is what the state is drawn with. */
export function stillEnglish(said: ReadonlySet<string>, data: unknown): string[] {
  const names = [...stringsIn([data, COMPUTERS])].filter((text) => /\p{L}{2}/u.test(text)).sort((a, b) => b.length - a.length);
  return wordsShown().filter((text) => {
    if (said.has(text) || VIETNAMESE.test(text)) {
      return false;
    }
    const rest = names.reduce((left, name) => left.split(name).join(" "), text).replace(TERM, " ");
    return /\p{L}{2,}/u.test(rest);
  });
}

export interface Way {
  width: number;
  locale: "en" | "vi";
}

/** Draws a state in every way it has and runs `check` for each: a phone and a tablet, English and Vietnamese. In
 * Vietnamese nothing of the app may still be English. */
export async function inEveryWay(
  element: ReactNode,
  check: (way: Way) => void | Promise<void>,
  { data, widths = [PHONE, LANDSCAPE], mode = "light" }: { data?: unknown; widths?: readonly number[]; mode?: Mode } = {},
): Promise<void> {
  for (const width of widths) {
    for (const locale of ["en", "vi"] as const) {
      const said = new Set<string>();
      setWidth(width);
      traceTranslations(said);
      await renderIn(<>{element}</>, mode, locale);
      traceTranslations(null);
      if (locale === "vi") {
        expect(stillEnglish(said, data)).toEqual([]);
      }
      await check({ width, locale });
      await cleanup();
    }
  }
  setWidth(PHONE);
}
