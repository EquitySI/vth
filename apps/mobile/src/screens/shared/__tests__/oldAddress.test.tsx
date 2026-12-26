import { Text } from "react-native";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { cleanup, renderRouter, waitFor } from "expo-router/testing-library";
import NotFoundRoute from "../../../../app/+not-found";

// Every address of the app before still opens (Spec 30 section 14.9): a saved link, a notification or a chat may hold one. No
// file is kept for them: the one route for an unknown address leads on.

const APP = join(__dirname, "..", "..", "..", "..", "app");

const OLD: readonly (readonly [address: string, leads: string])[] = [
  ["/alerts", "/activity"],
  ["/alerts?alert=al_1", "/activity?alert=al_1"],
  ["/alphas", "/"],
  ["/alphas/mom_demo", "/"],
  ["/datasets", "/"],
  ["/datasets/sample_panel", "/"],
  ["/research", "/"],
  ["/runs", "/"],
  ["/runs/r_1", "/"],
  ["/runs/compare", "/"],
  ["/paper", "/live"],
  ["/connectors", "/live"],
  ["/connectors?account=fake%3Amain", "/live?account=fake%3Amain"],
  ["/bots", "/agents"],
  ["/bots/scout", "/agents/scout"],
  ["/bots/scout/chat", "/agents/scout?tab=chats"],
  ["/bots/scout/memory", "/agents/scout?tab=memory"],
  ["/bots/scout/schedules", "/agents/scout?tab=schedules"],
  ["/bots/scout/schedule/morning", "/agents/schedules?schedule=scout%3Amorning"],
  ["/bots/schedules", "/agents/schedules"],
  ["/menu", "/"],
];

/** An address under a place that has no page: the place opens, and the app does not turn in a circle. */
const NOWHERE: typeof OLD = [
  ["/agents/scout/files", "/agents"],
  ["/live/orders", "/live"],
  ["/nothing-here", "/"],
];

const Page = () => <Text>page</Text>;
const PAGES = ["index", "activity", "live", "agents/index", "agents/[id]", "agents/schedules"];

afterEach(async () => {
  await cleanup();
});

it.each(PAGES)("the app has the page %s, where they lead", (page) => {
  expect(existsSync(join(APP, "(tabs)", `${page}.tsx`))).toBe(true);
});

it.each([...OLD, ...NOWHERE])("%s leads to %s", async (address, leads) => {
  const pages = Object.fromEntries(PAGES.map((page) => [`(tabs)/${page}`, Page]));
  const view = await renderRouter({ ...pages, "+not-found": NotFoundRoute }, { initialUrl: address });
  await waitFor(() => expect(view.getPathname()).toBe(leads.split("?")[0]));
  expect(view.getSearchParams()).toMatchObject(Object.fromEntries(new URLSearchParams(leads.split("?")[1])));
  expect(view.queryByText("page")).toBeTruthy();
});
