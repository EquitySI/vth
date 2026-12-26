import { Text } from "react-native";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { cleanup, renderRouter, waitFor } from "expo-router/testing-library";
import { OldAddress } from "../OldAddress";

// Every address of the app before still opens (Spec 30 section 14.9): a saved link, a notification or a chat may hold one.

const APP = join(__dirname, "..", "..", "..", "..", "app");

/** The route file, an address of it, and where it leads. */
const OLD: readonly (readonly [file: string, address: string, leads: string])[] = [
  ["alerts", "/alerts", "/activity"],
  ["alphas/index", "/alphas", "/"],
  ["alphas/[name]", "/alphas/mom_demo", "/"],
  ["datasets/index", "/datasets", "/"],
  ["datasets/[id]", "/datasets/sample_panel", "/"],
  ["(tabs)/research", "/research", "/"],
  ["(tabs)/runs/index", "/runs", "/"],
  ["(tabs)/runs/[id]", "/runs/r_1", "/"],
  ["(tabs)/runs/compare", "/runs/compare", "/"],
  ["(tabs)/paper", "/paper", "/live"],
  ["(tabs)/connectors", "/connectors?account=fake%3Amain", "/live?account=fake%3Amain"],
  ["(tabs)/bots/index", "/bots", "/agents"],
  ["(tabs)/bots/[id]/index", "/bots/scout", "/agents/scout"],
  ["(tabs)/bots/[id]/chat", "/bots/scout/chat", "/agents/scout?tab=chats"],
  ["(tabs)/bots/[id]/memory", "/bots/scout/memory", "/agents/scout?tab=memory"],
  ["(tabs)/bots/[id]/schedules", "/bots/scout/schedules", "/agents/scout?tab=schedules"],
  ["(tabs)/bots/[id]/schedule/[sid]", "/bots/scout/schedule/morning", "/agents/schedules?schedule=scout%3Amorning"],
];

const filesUnder = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((item) => (item.isDirectory() ? filesUnder(join(dir, item.name)) : [join(dir, item.name)]));

const Page = () => <Text>page</Text>;

afterEach(async () => {
  await cleanup();
});

it("has a case for every route file that only leads on", () => {
  const files = filesUnder(APP)
    .filter((file) => readFileSync(file, "utf8").includes("OldAddress"))
    .map((file) => relative(APP, file).split(sep).join("/").replace(/\.tsx$/, ""));
  expect(OLD.map(([file]) => file).sort()).toEqual(files.sort());
});

it.each(OLD)("%s: %s leads to %s", async (file, address, leads) => {
  expect(existsSync(join(APP, `${file}.tsx`))).toBe(true);
  const view = await renderRouter(
    { index: Page, activity: Page, live: Page, "agents/index": Page, "agents/[id]": Page, "agents/schedules": Page, [file]: OldAddress },
    { initialUrl: address },
  );
  await waitFor(() => expect(view.getPathname()).toBe(leads.split("?")[0]));
  expect(view.getSearchParams()).toMatchObject(Object.fromEntries(new URLSearchParams(leads.split("?")[1])));
});
