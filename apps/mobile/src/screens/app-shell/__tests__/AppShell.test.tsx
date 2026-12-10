import { cleanup, screen } from "@testing-library/react-native";
import { Text } from "react-native";
import { usePathname } from "expo-router";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { AppShell } from "../AppShell";
import { setWidth } from "./width";

// The app's own shell, not the design's: what it hands the design's shell. The chat side panel from 1 100 pt on every
// view but Chat, and the tabs that draw their views under their large title.

jest.mock("expo-router", () => ({ usePathname: jest.fn(), useRouter: () => ({ navigate: jest.fn() }) }));
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../../features/alerts/AlertCountsProvider", () => ({ useAlertCounts: () => ({ counts: null, state: "ready" }) }));
jest.mock("../updateNotice", () => ({ useUpdateNotice: () => ({ latest: null }) }));
jest.mock("../../../api/home", () => ({ createHomeApi: () => ({ live: () => new Promise(() => undefined) }) }));
jest.mock("../../dock/ChatDock", () => {
  const { Text: Label } = jest.requireActual("react-native");
  return { ChatDock: () => <Label>Chat side panel</Label> };
});

const TRANSPORT = { run: jest.fn() };

beforeEach(() => {
  (useConnection as jest.Mock).mockReturnValue({ state: "connected", transport: TRANSPORT, server: null, pairing: null, retry: jest.fn() });
  (usePathname as jest.Mock).mockReturnValue("/bots");
});

afterEach(async () => {
  await cleanup();
  setWidth(390);
});

async function draw(width: number, pathname: string) {
  setWidth(width);
  (usePathname as jest.Mock).mockReturnValue(pathname);
  await renderIn(
    <AppShell>
      <Text>Page</Text>
    </AppShell>,
  );
}

describe("the chat side panel", () => {
  it("shows from 1 100 pt on a view of the app", async () => {
    await draw(1100, "/bots");
    expect(screen.getByText("Chat side panel")).toBeTruthy();
  });

  it("shows on Research and Live too", async () => {
    await draw(1280, "/research");
    expect(screen.getByText("Chat side panel")).toBeTruthy();
  });

  it("is not drawn below 1 100 pt", async () => {
    await draw(1099, "/bots");
    expect(screen.queryByText("Chat side panel")).toBeNull();
  });

  it("is not drawn on a phone", async () => {
    await draw(390, "/bots");
    expect(screen.queryByText("Chat side panel")).toBeNull();
  });

  it("is not drawn on Chat or a chat of it, where the page is the chat", async () => {
    await draw(1280, "/chat");
    expect(screen.queryByText("Chat side panel")).toBeNull();
    await cleanup();
    await draw(1280, "/chat/s_1");
    expect(screen.queryByText("Chat side panel")).toBeNull();
  });

  it("is not drawn while no PC is paired", async () => {
    (useConnection as jest.Mock).mockReturnValue({ state: "unpaired", transport: null, server: null, pairing: null, retry: jest.fn() });
    await draw(1280, "/bots");
    expect(screen.queryByText("Chat side panel")).toBeNull();
  });
});

describe("the views of a tab", () => {
  it.each(["/research", "/live", "/bots", "/chat"])("%s draws them under its own large title, so the shell has no row at the top", async (pathname) => {
    await draw(768, pathname);
    expect(screen.queryByLabelText(/ views$/)).toBeNull();
  });

  it("keeps the row at the top for a page of today", async () => {
    await draw(768, "/runs");
    expect(screen.getAllByLabelText("Research views").length).toBeGreaterThan(0);
  });
});
