import { useEffect, useState } from "react";
import { act, fireEvent, screen } from "@testing-library/react-native";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import type { AppPrefs } from "../../../design/contract/appPrefs";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { Activity } from "../../activity/Activity";
import { filterOf } from "../../activity/activity";
import { setWidth } from "../../app-shell/__tests__/width";
import { FixedAppPrefs } from "../../shared/appPrefs";
import { NowProvider } from "../../shared/clock";
import { SchedulesScreen } from "../../schedules/SchedulesScreen";
import { AgentsScreen } from "../AgentsScreen";
import { LiveScreen } from "../../trading-live/LiveScreen";
import { Usage } from "../../usage/Usage";
import type { World } from "./world";

/** The computer the app is on: all a page needs of it is the way to it. */
type Computer = Pick<World, "transport">;

// The real screens of the Agents, the Schedules, the Live, the Activity and the Usage place over a computer in memory, with an address that the screens change themselves, and a
// second computer to turn to while something is open.

const mockPlace = { go: (_address: string): void => undefined, link: null as unknown, redraw: (): void => undefined };
jest.mock("expo-router", () => {
  const { useEffect: effect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => effect(callback, [callback]), useRouter: jest.fn() };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({ useOpenAddress: () => (address: string) => mockPlace.go(address), useShell: jest.fn() }));

function Place({ start, gone }: { start: string; gone: string[] }) {
  const [address, setAddress] = useState(start);
  const [, redraw] = useState(0);
  useEffect(() => {
    mockPlace.go = (to) => {
      gone.push(to);
      setAddress(to);
    };
    mockPlace.redraw = () => redraw((count) => count + 1);
  }, [gone]);
  const url = new URL(address, "http://app");
  const [, place, id] = url.pathname.split("/");
  const query = Object.fromEntries(url.searchParams);
  if (place === "agents" && id === "schedules") {
    return <SchedulesScreen address={query} />;
  }
  if (place === "activity") {
    return <Activity address={{ filter: filterOf(query["filter"]), item: query["item"] ?? query["alert"] }} />;
  }
  if (place === "live") {
    return <LiveScreen account={query["account"]} />;
  }
  if (place === "usage") {
    return <Usage />;
  }
  // Another place of the app: it is not what these tests are about.
  if (place !== "agents") {
    return null;
  }
  return <AgentsScreen address={{ ...(id ? { id: decodeURIComponent(id) } : {}), ...query }} />;
}

/** The app is on this computer from now on. */
export function turnTo(world: Computer, name = "workstation") {
  (useConnection as jest.Mock).mockReturnValue({
    state: "connected",
    transport: world.transport,
    server: null,
    ...pairedAs({ deviceId: `d_${name}`, deviceName: "Pixel 8", serverName: name, host: "192.168.1.20", port: 8765, pairedAt: "2026-12-01T00:00:00Z" }),
  });
}

/** Another computer while the page stays open. */
export const switchTo = async (world: Computer, name: string) => {
  turnTo(world, name);
  await act(async () => mockPlace.redraw());
  await settle();
};

/** The person turns the device: the window has another width from now on. */
export async function turn(width: number) {
  await act(async () => setWidth(width));
  await settle();
}

export interface Opened {
  /** Where the screens went, in order. */
  gone: string[];
}

export async function open(world: Computer, address: string, { locale = "en", width = 390, prefs }: { locale?: "en" | "vi"; width?: number; prefs?: Partial<AppPrefs> } = {}): Promise<Opened> {
  const gone: string[] = [];
  setWidth(width);
  turnTo(world);
  await renderIn(
    <NowProvider now={new Date()}>
      <FixedAppPrefs part={prefs}>
        <Place start={address} gone={gone} />
      </FixedAppPrefs>
    </NowProvider>,
    "light",
    locale,
  );
  await settle();
  return { gone };
}

/** Lets what was asked be answered. */
export const settle = () =>
  act(async () => {
    for (let turn = 0; turn < 40; turn += 1) {
      await Promise.resolve();
    }
  });

/** Time goes on, and what was asked in it is answered. */
export async function wait(ms: number) {
  await act(async () => {
    await jest.advanceTimersByTimeAsync(ms);
  });
  await settle();
}

export const button = (name: string | RegExp) => screen.getByRole("button", { name });
export const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
export const toggle = (name: string | RegExp) => screen.getByRole("switch", { name });

export async function press(name: string | RegExp) {
  await fireEvent.press(button(name));
  await settle();
}

/** Two presses that are both handled before the screen is drawn again. */
export async function pressTwice(element: ReturnType<typeof button>) {
  const { onClick } = element.props;
  await act(async () => {
    onClick?.();
    onClick?.();
  });
  await settle();
}

export async function type(label: string, value: string) {
  await fireEvent.changeText(screen.getByLabelText(label), value);
}
