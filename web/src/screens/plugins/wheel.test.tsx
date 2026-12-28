import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CatalogItem, PluginsApi } from "../../api/plugins";
import { readPluginsAddress } from "./address";
import { Detail } from "./Detail";
import { Plugins } from "./Plugins";
import { fakeApi, item, listing } from "./testing";

// A package installed from a catalog wheel (PLG-43). `vth plugins list` names that install `{kind: "wheel", ...}`,
// but the page reads the catalog, whose item says only whether the package is installed and at which version, from
// its metadata, whatever it was installed from. These tests hold that such a package reads like any other installed
// package and costs no call beyond the page's own reads.

const WHEEL = "wheels/kimnt93.demo/1.1.0/kimnt93_demo-1.1.0-py3-none-any.whl";

const version = (v: string): CatalogItem["versions"][number] => ({
  version: v,
  yanked: false,
  folder: null,
  commit: null,
  built_in: null,
  installed: false,
});

const DEMO = item({
  id: "kimnt93.demo",
  owner: "kimnt93",
  tier: "community",
  name: "kimnt93.demo",
  title: "Demo source",
  kind: "source",
  summary: "A data source with prebuilt wheels.",
  permissions: [],
  cover: null,
  folder: "packages/kimnt93/demo",
  wheels: [
    { platform: "any", file: "wheels/kimnt93.demo/1.0.0/kimnt93_demo-1.0.0-py3-none-any.whl" },
    { platform: "any", file: WHEEL },
  ],
  latest: "1.1.0",
  versions: [version("1.0.0"), version("1.1.0")],
  installed: true,
  current: "1.0.0",
  update_available: true,
});

const CHANGES = ["prepare", "apply", "job", "pin", "pair", "confirm"] as const;

const fetchSpy = vi.fn(async () => {
  throw new Error("network is off in tests");
});

beforeEach(() => {
  vi.stubGlobal("fetch", fetchSpy);
});

afterEach(() => {
  vi.unstubAllGlobals();
  fetchSpy.mockClear();
});

function Harness({ api }: { api: PluginsApi }) {
  const location = useLocation();
  const navigate = useNavigate();
  const address = readPluginsAddress(new URLSearchParams(location.search), location.pathname);
  const go = (to: string, options?: { replace?: boolean }) => void navigate(to, options);
  const id = address.item;
  return (
    <Plugins
      api={api}
      now={() => new Date().toISOString()}
      copy={() => undefined}
      address={address}
      navigate={go}
      installed={async () => []}
      detail={
        id === null
          ? undefined
          : (context) => (
              <Detail
                context={context}
                api={api}
                id={id}
                version={address.version}
                now={() => new Date().toISOString()}
                onBack={() => undefined}
                onVersion={() => undefined}
              />
            )
      }
    />
  );
}

function view(at: string, entries: CatalogItem[]) {
  const api = fakeApi({ catalog: listing(entries) });
  render(
    <MemoryRouter initialEntries={[at]}>
      <Harness api={api} />
    </MemoryRouter>,
  );
  return api;
}

function noChange(api: ReturnType<typeof fakeApi>) {
  for (const call of CHANGES) {
    expect(api[call], call).not.toHaveBeenCalled();
  }
  expect(fetchSpy).not.toHaveBeenCalled();
}

describe("a package installed from a catalog wheel", () => {
  it("lists with its update and the command line, and no button", async () => {
    const api = view("/plugins/marketplace", [DEMO]);
    const row = (await screen.findByText("Demo source")).closest("article") as HTMLElement;
    expect(within(row).getByText("Update available")).toBeInTheDocument();
    expect(within(row).getByText("vth plugins install kimnt93/demo --version 1.1.0")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /^(Install|Update|Use|Remove)\b/ })).toBeNull();
    noChange(api);
  });

  it("lists as installed at the latest once it is there", async () => {
    const api = view("/plugins/marketplace", [{ ...DEMO, current: "1.1.0", update_available: false }]);
    const row = (await screen.findByText("Demo source")).closest("article") as HTMLElement;
    expect(within(row).getByText("Installed 1.1.0")).toBeInTheDocument();
    expect(within(row).queryByText("Update available")).toBeNull();
    noChange(api);
  });

  it("opens with its standing and the wheel by hand, read from the catalog only", async () => {
    const api = view(`/plugins?item=${DEMO.id}`, [DEMO]);
    const method = await screen.findByRole("region", { name: "How to install" });
    expect(screen.getAllByText("Update available (to 1.1.0)").length).toBeGreaterThan(0);
    expect(within(method).getByText("vth plugins install kimnt93/demo --version 1.1.0")).toBeInTheDocument();
    expect(within(method).getByText("python -m pip install --no-deps kimnt93_demo-1.1.0-py3-none-any.whl")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Install|Update|Use|Remove)\b/ })).toBeNull();
    expect(api.entry).toHaveBeenCalledWith(DEMO.id, expect.anything());
    noChange(api);
  });
});
