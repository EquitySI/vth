import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { PluginsApi } from "../../api/plugins";
import { translate } from "../../i18n/translate";
import { MARKETPLACE_PATH, readPluginsAddress } from "./address";
import { Plugins } from "./Plugins";
import { groupPlan, STARTER_GROUPS, type StarterRow } from "./starter";
import { fakeApi, item, listing, offers } from "./testing";

// The starter groups of the Plugins page: one button picks a group, and the review of today opens for its plugins.

const page = (name: string, over = {}) => item({ id: `equitysi/${name}`, name: `equitysi/${name}`, title: name, folder: `page/equitysi/${name}`, installed: false, current: null, ...over });
const ONE = page("one");
const HERE = page("here", { installed: true, current: "1.0.0" });
const TWO = page("two");
const ROWS: StarterRow[] = [
  { plugin: "equitysi/here", group: "crypto" },
  { plugin: "equitysi/one", group: "crypto" },
  { plugin: "equitysi/two", group: "crypto" },
  { plugin: "equitysi/later", group: "vietnam" },
  { plugin: "equitysi/here", group: "global" },
];

function Harness({ api, included }: { api: PluginsApi; included?: () => Promise<string[]> }) {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <Plugins
        api={api}
        now={() => new Date().toISOString()}
        copy={vi.fn()}
        starters={async () => ROWS}
        included={included}
        address={readPluginsAddress(new URLSearchParams(location.search), location.pathname)}
        navigate={(address, options) => void navigate(address, options)}
      />
      <p data-testid="where">{`${location.pathname}${location.search}`}</p>
    </>
  );
}

function view(api: PluginsApi, included?: () => Promise<string[]>, at = "/plugins") {
  render(
    <MemoryRouter initialEntries={[at]}>
      <Harness api={api} {...(included ? { included } : {})} />
    </MemoryRouter>,
  );
}

async function pick(group: string) {
  fireEvent.click(await screen.findByRole("button", { name: "Starter plugins" }));
  fireEvent.click(screen.getByRole("menuitem", { name: group }));
}

describe("a starter group", () => {
  it("finds a package under either spelling of its id, and leaves out what is here", () => {
    const connector = item({ id: "equitysi.dnse-sandbox", kind: "connector", installed: false });
    const rows = [{ plugin: "equitysi/dnse-sandbox", group: "vietnam" }, { plugin: "equitysi/later", group: "vietnam" }];
    expect(groupPlan(rows, [connector], "vietnam")).toEqual({ items: [connector], unlisted: 1 });
    expect(groupPlan(ROWS, [ONE, HERE, TWO], "crypto").items).toEqual([ONE, TWO]);
  });

  it("opens the review of its first plugin; closing it ends the round and nothing was applied", async () => {
    const api = fakeApi({ catalog: listing([ONE, HERE, TWO]) });
    view(api);
    await pick("Crypto");
    const dialog = await screen.findByRole("dialog");
    expect(api.prepare).toHaveBeenCalledWith(expect.objectContaining({ action: "install", name: "equitysi/one" }), expect.anything());
    fireEvent.click(await within(dialog).findByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.apply).not.toHaveBeenCalled();
    expect(api.prepare).toHaveBeenCalledTimes(1);
  });

  it("goes on with the next plugin after a change that worked", async () => {
    const api = fakeApi({ catalog: listing([ONE, HERE, TWO]) });
    view(api);
    await pick("Crypto");
    fireEvent.click(await within(await screen.findByRole("dialog")).findByRole("button", { name: /^Install/ }));
    await waitFor(() => expect(api.job).toHaveBeenCalled(), { timeout: 5000 });
    fireEvent.click(await within(screen.getByRole("dialog")).findByRole("button", { name: "Close" }));
    await waitFor(() => expect(api.prepare).toHaveBeenLastCalledWith(expect.objectContaining({ action: "install", name: "equitysi/two" }), expect.anything()));
    expect(api.apply).toHaveBeenCalledTimes(1);
  });

  it("says when nothing is left to install, and when the rest is not in the catalog yet", async () => {
    const api = fakeApi({ catalog: listing([ONE, HERE, TWO]) });
    view(api);
    await pick("Global markets");
    expect(await screen.findByText("All its plugins are here.")).toBeInTheDocument();
    await pick("Vietnam");
    expect(await screen.findByText("Its other plugins are not in the catalog yet.")).toBeInTheDocument();
    expect(api.prepare).not.toHaveBeenCalled();
  });

  it("is not offered on a page that is not the PC's own", async () => {
    view(fakeApi({ catalog: listing([ONE]), offers: offers({ local: false }) }));
    await screen.findByText("This page cannot change plugins");
    expect(screen.queryByRole("button", { name: "Starter plugins" })).toBeNull();
  });

  it("has Vietnamese words", () => {
    // "Chat" is the same word in Vietnamese.
    for (const text of ["Included", "Starter plugins", "All its plugins are here.", ...STARTER_GROUPS.map((group) => group.label).filter((label) => label !== "Chat")]) {
      expect(translate(text, "vi")).not.toBe(text);
    }
  });
});

describe("a plugin that came with the desktop app", () => {
  const frozen = offers({ install_mode: "frozen_sidecar" });
  const demo = item({ id: "equitysi.dnse-sandbox", name: "equitysi.dnse-sandbox", title: "Demo", kind: "connector", installed: true, current: "1.0.0" });

  it("is marked as included, and only that one", async () => {
    view(fakeApi({ catalog: listing([demo, HERE]), offers: frozen }), async () => ["equitysi.dnse-sandbox"], MARKETPLACE_PATH);
    expect(await screen.findAllByText("Included")).toHaveLength(1);
  });

  it("is looked for in the desktop app only, and a list that does not load marks nothing", async () => {
    const read = vi.fn(async () => ["equitysi.dnse-sandbox"]);
    view(fakeApi({ catalog: listing([demo]) }), read);
    await screen.findByRole("button", { name: "Starter plugins" });
    expect(read).not.toHaveBeenCalled();
    cleanup();
    view(fakeApi({ catalog: listing([demo]), offers: frozen }), () => Promise.reject(new Error("no answer")), MARKETPLACE_PATH);
    await screen.findAllByText("Demo");
    expect(screen.queryByText("Included")).toBeNull();
  });
});
