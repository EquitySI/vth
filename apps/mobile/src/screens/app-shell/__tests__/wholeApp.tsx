import type { ReactNode } from "react";
import { act, renderRouter, screen } from "expo-router/testing-library";
import * as Linking from "expo-linking";
import RootLayout from "../../../../app/_layout";
import TabsLayout from "../../../../app/(tabs)/_layout";
import ActivityRoute from "../../../../app/(tabs)/activity";
import AgentRoute from "../../../../app/(tabs)/agents/[id]";
import AgentsRoute from "../../../../app/(tabs)/agents/index";
import SchedulesRoute from "../../../../app/(tabs)/agents/schedules";
import SessionRoute from "../../../../app/(tabs)/chat/[session]";
import ChatRoute from "../../../../app/(tabs)/chat/index";
import ComputerRoute from "../../../../app/(tabs)/computers/[id]";
import ComputersRoute from "../../../../app/(tabs)/computers/index";
import FeedRoute from "../../../../app/(tabs)/index";
import LiveRoute from "../../../../app/(tabs)/live";
import SettingsPageRoute from "../../../../app/(tabs)/settings/[page]";
import SettingsRoute from "../../../../app/(tabs)/settings/index";
import UsageRoute from "../../../../app/(tabs)/usage";
import PairRoute from "../../../../app/pair";
import { newPc, pairingWith, secureItems, type FakePc } from "../../../connection/__tests__/pcs";
import { LIST_KEY, entryKey } from "../../../connection/store";
import type { World } from "../../agents/__tests__/world";
import { setWidth } from "./width";

// The whole app over its real router: every route, the shell, the connection and the store, with computers in memory behind the
// network. A fake `navigate` cannot say what stays mounted under the page that opens; this can. The test that uses it mocks
// `expo/fetch` with `networkOf` and `expo-secure-store`.

const ROUTES: Record<string, () => ReactNode> = {
  _layout: RootLayout,
  pair: PairRoute,
  "(tabs)/_layout": TabsLayout,
  "(tabs)/index": FeedRoute,
  "(tabs)/activity": ActivityRoute,
  "(tabs)/agents/index": AgentsRoute,
  "(tabs)/agents/[id]": AgentRoute,
  "(tabs)/agents/schedules": SchedulesRoute,
  "(tabs)/chat/index": ChatRoute,
  "(tabs)/chat/[session]": SessionRoute,
  "(tabs)/computers/index": ComputersRoute,
  "(tabs)/computers/[id]": ComputerRoute,
  "(tabs)/live": LiveRoute,
  "(tabs)/settings/index": SettingsRoute,
  "(tabs)/settings/[page]": SettingsPageRoute,
  "(tabs)/usage": UsageRoute,
};

/** A computer that answers as the world does. */
export function pcOf(world: World, name: string): FakePc {
  return { ...newPc(name, `${name}-token`), run: (argv, options) => world.transport.run(argv, options) };
}

/** The device is paired with these, and on the first of them. `pcs` is what the network of the test looks in. */
export function pairedWith(pcs: Record<string, FakePc>, ...all: FakePc[]) {
  jest.spyOn(Linking, "getInitialURL").mockResolvedValue(null);
  const pairings = all.map((pc, at) => pairingWith(pc.name, `10.0.0.${at + 1}`, `${pc.name}-token`));
  Object.assign(pcs, Object.fromEntries(all.map((pc, at) => [`10.0.0.${at + 1}:8765`, pc])));
  const lines = pairings.map((one, slot) => ({
    id: one.deviceId, slot, device: one.deviceId, scheme: one.scheme, host: one.host, port: one.port, fp: null,
    serverName: one.serverName, serverVersion: one.serverVersion, name: null, pairedAt: one.pairedAt, revokedAt: null,
  }));
  secureItems({
    [LIST_KEY]: JSON.stringify({ v: 1, computers: lines, current: pairings[0]?.deviceId ?? null, adding: [], dropping: [] }),
    ...Object.fromEntries(pairings.map((one, slot) => [entryKey(slot), JSON.stringify(one)])),
  });
}

/** Lets what was asked be answered. */
export const settle = () =>
  act(async () => {
    for (let turn = 0; turn < 60; turn += 1) {
      await Promise.resolve();
    }
  });

export async function openApp(address: string, width: number) {
  setWidth(width);
  await renderRouter(ROUTES, { initialUrl: address });
  await settle();
}

interface Json {
  type: string;
  props: Record<string, unknown>;
  children: (Json | string)[] | null;
}

/** The native windows that are open, whatever page they belong to: each is over the whole app. */
export function windowsOpen(): string[] {
  const walk = (node: Json | string | null): string[] =>
    node === null || typeof node === "string" ? [] : [...(node.type === "Modal" ? [String(node.props["testID"] ?? "a window")] : []), ...(node.children ?? []).flatMap(walk)];
  const root = screen.toJSON() as unknown as Json | Json[] | null;
  return [root].flat().flatMap(walk);
}
