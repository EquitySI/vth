// Pairing (Spec 30 section 5): the address and the typed code, `me`, and the page the link opens.
import { createHttpTransport } from "../src/api/http";
import type { Transport } from "../src/api/transport";
import { formatCodeInput, normalizeCrockfordCode, parseAddress, parsePairLink } from "../src/features/pair/link";
import { argValue, check, computersOf, milestone, pairDevice, requiredEnv, targetFromArgs, until, whoAmI, type Phone, type TwoComputers } from "./client";

/** The code as the person types it and as the Pair screen then sends it. */
export function typedCode(code: string): string {
  const sent = normalizeCrockfordCode(formatCodeInput(code.toLowerCase().replace("-", "")));
  check(sent !== null, "the pairing code does not normalize");
  return sent;
}

export async function pairSteps(): Promise<Phone> {
  const home = argValue("--home");
  const server = targetFromArgs(argValue("--host"), argValue("--port"));
  const address = parseAddress(requiredEnv("VT_E2E_PAIR_LINK"));
  check(address.ok, "the app refused the link the PC shows");
  const { scheme, host, port } = address.target;
  check(scheme === "http", "the link of a plain server is not HTTP");
  check(host === server.host && port === server.port, "the link has another address");
  const target = { scheme, host, port };
  const code = requiredEnv("VT_E2E_PAIR_CODE");
  const chatText = requiredEnv("VT_E2E_CHAT_TEXT");
  const slowText = requiredEnv("VT_E2E_SLOW_TEXT");
  const deviceName = requiredEnv("VT_E2E_DEVICE_NAME");
  const platform = requiredEnv("VT_E2E_PLATFORM") === "ios" ? "ios" : "android";

  const { pairing, response } = await pairDevice(target, typedCode(code), deviceName, platform);
  milestone("paired", {
    device_id: response.device_id,
    server: response.server.name,
    version: response.server.version,
    home_label: response.server.home_label,
  });

  const me = await whoAmI(pairing);
  check(me.device_id === pairing.deviceId, "me returned another device");
  check(me.scope === "mobile", "me returned another scope");
  check(me.name === deviceName, "me returned another device name");
  milestone("me", { device_id: me.device_id, platform: me.platform, scope: me.scope });

  if (process.env.VT_E2E_WITH_LINK === "1") {
    const appLink = requiredEnv("VT_E2E_APP_LINK");
    const serverName = requiredEnv("VT_E2E_SERVER_NAME");
    const parsed = parsePairLink(appLink);
    check(parsed !== null, "the app link parser refused the app link");
    check(parsed.host === target.host, "the app link has another host");
    check(parsed.port === target.port, "the app link has another port");
    check(parsed.name === serverName, "the app link has another server name");
    check(parsed.fp === undefined, "a plain HTTP app link must not carry a fingerprint");
    const page = await fetch(requiredEnv("VT_E2E_PAIR_LINK"), { redirect: "error" });
    check(page.status === 200, `the pair page answered ${page.status}`);
    const html = await page.text();
    check(html.includes(`href="${appLink}"`), "the pair page does not open the app link");
    check(!html.includes(code) && !html.includes(typedCode(code)), "the pair page holds the code");
    milestone("pair_link", { host: parsed.host, port: parsed.port, name: parsed.name });
  }

  const transport: Transport = createHttpTransport({
    baseUrl: `${target.scheme}://${target.host}:${target.port}`,
    getToken: () => pairing.token,
  });

  return { home, target, pairing, transport, code, deviceName, platform, chatText, slowText };
}

/** The phone was paired by an app that knew one computer. The app moves that pairing, then pairs with a second computer. */
export async function secondComputerSteps({ pairing, deviceName, platform }: Phone): Promise<TwoComputers> {
  const stored = new Map([["vt.pairing.v1", JSON.stringify(pairing)]]);
  const computers = await computersOf(stored);
  await computers.start();
  const [moved] = computers.snapshot().computers;
  check(moved !== undefined && computers.snapshot().computers.length === 1, "the pairing was not moved");
  const first = moved.id;
  await until(() => computers.linkOf(first)?.view.state === "connected", "the moved pairing does not work");
  check(computers.linkOf(first)?.view.me?.device_id === pairing.deviceId, "the moved pairing is another device");
  check(!stored.has("vt.pairing.v1"), "the old entry is still there after the move");

  const address = parseAddress(requiredEnv("VT_E2E_SECOND_LINK"));
  check(address.ok, "the app refused the link of the second PC");
  const { scheme, host, port } = address.target;
  const second = await computers.pair({ scheme, host, port }, typedCode(requiredEnv("VT_E2E_SECOND_CODE")), deviceName, platform);
  await until(() => computers.linkOf(second.id)?.view.state === "connected", "the second computer does not answer");
  const { computers: both, current } = computers.snapshot();
  check(both.length === 2 && second.id !== first, "the second computer is not beside the first one");
  check(current === first, "pairing the second computer turned the app away from the first");
  check(computers.linkOf(first)?.pairing.token === pairing.token, "pairing the second computer changed the first pairing");
  milestone("two_computers", { names: both.map((one) => one.serverName), second_device_id: computers.linkOf(second.id)?.pairing.deviceId });
  return { computers, first, second: second.id };
}
