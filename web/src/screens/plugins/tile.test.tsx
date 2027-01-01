import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { CatalogItem } from "../../api/plugins";
import { Icon, type IconName } from "../../design/primitives";
import { pluginsAddress, readPluginsAddress } from "./address";
import { rowCover } from "./Catalog";
import { Detail } from "./Detail";
import { toneOf } from "./parts/Pictures";
import { Plugins } from "./Plugins";
import { fakeApi, item, listing, SHA, TIGHT, YAHOO } from "./testing";

// A plugin without a picture (FINAL-77): its catalog icon on one of the six tones of the design, the same on the list,
// the market and the detail page. A plugin with a picture keeps its picture.

const PLAIN = item({ ...TIGHT, cover: null, icon: "sliders", installed: true, current: "1.0.0" });
const COVER = `The cover of ${PLAIN.title}`;

/** The path an icon of the design is drawn with. */
function pathOf(name: IconName): string {
  const { container, unmount } = render(<Icon name={name} />);
  const d = container.querySelector("path")?.getAttribute("d") ?? "";
  unmount();
  return d;
}

const tileOf = (root: ParentNode = document) => root.querySelector<HTMLElement>("[role='img'][data-tone]");
const drawnPath = (tile: HTMLElement | null) => tile?.querySelector("path")?.getAttribute("d");

/** What the read of an entry answers: no README and no screenshots. */
const entryOf = (shown: CatalogItem | undefined) => ({ id: shown?.id ?? "", kind: "profile", title: shown?.title ?? "", description: null, changelog: null, cover: shown?.cover ?? null, screenshots: [] });

/** The Plugins page over a catalog of `entries`; `read` answers for the entry the address names, when a test gives it. */
function Where({ entries, read }: { entries: CatalogItem[]; read: Promise<unknown> | undefined }) {
  const location = useLocation();
  const navigate = useNavigate();
  const address = readPluginsAddress(new URLSearchParams(location.search), location.pathname);
  const api = fakeApi({ catalog: listing(entries) });
  const shown = entries.find((one) => one.id === address.item);
  api.entry.mockReturnValue((read ?? Promise.resolve(entryOf(shown))) as never);
  const go = (to: string) => void navigate(to);
  return (
    <Plugins
      api={api}
      now={() => new Date().toISOString()}
      copy={() => undefined}
      installed={async () => []}
      address={address}
      navigate={go}
      list={{ cover: rowCover, onDetail: (one) => go(pluginsAddress({ ...address, item: one.id })) }}
      detail={
        address.item === null
          ? undefined
          : (context) => (
              <Detail context={context} api={api} id={address.item ?? ""} version={address.version} now={() => new Date().toISOString()} onBack={() => go("/plugins")} onVersion={() => undefined} />
            )
      }
    />
  );
}

function at(address: string, entries: CatalogItem[] = [YAHOO, PLAIN], read?: Promise<unknown>) {
  return render(
    <MemoryRouter initialEntries={[address]}>
      <Where entries={entries} read={read} />
    </MemoryRouter>,
  );
}

describe("the tone of an entry", () => {
  it("is one of six, worked out from the id alone, so it is the same at every start", () => {
    expect(toneOf("a")).toBe(1);
    expect(toneOf("b")).toBe(2);
    for (const id of ["equitysi/binance-spot", "kimnt93/dnse-data", "equitysi.exec", "x"]) {
      expect(toneOf(id)).toBe(toneOf(id));
      expect([0, 1, 2, 3, 4, 5]).toContain(toneOf(id));
    }
  });
});

describe("a picture-less entry", () => {
  it("is a tile with its catalog icon on the tone of its id", () => {
    const { container } = render(<>{rowCover(PLAIN)}</>);
    const tile = tileOf(container);
    expect(tile).toHaveAttribute("data-tone", String(toneOf(PLAIN.id)));
    expect(tile).toHaveAttribute("data-size", "tile");
    expect(tile).toHaveAccessibleName(COVER);
    expect(drawnPath(tile)).toBe(pathOf("sliders"));
  });

  it.each([["plugin"], ["no-such-icon"], [undefined]])("draws the icon %s, which the app does not know, as the puzzle", (icon) => {
    const { container } = render(<>{rowCover(item({ cover: null, icon }))}</>);
    expect(drawnPath(tileOf(container))).toBe(pathOf("puzzle"));
  });

  it("keeps its tone on the list, in the market and on the detail page", async () => {
    const tones: (string | null)[] = [];
    for (const [address, size] of [["/plugins", "tile"], ["/plugins/marketplace", "tile"], [`/plugins?item=${PLAIN.id}`, "hero"]] as const) {
      const view = at(address);
      await screen.findAllByText(PLAIN.title);
      await screen.findByRole("img", { name: COVER });
      const tile = tileOf();
      expect(tile).toHaveAttribute("data-size", size);
      expect(drawnPath(tile)).toBe(pathOf("sliders"));
      tones.push(tile?.getAttribute("data-tone") ?? null);
      view.unmount();
    }
    expect(tones).toEqual(Array(3).fill(String(toneOf(PLAIN.id))));
  });
});

describe("an entry with a picture", () => {
  it("keeps its picture in the list and gets no tile", () => {
    const { container } = render(<>{rowCover(YAHOO)}</>);
    expect(tileOf(container)).toBeNull();
    const picture = container.querySelector("[data-size='row']");
    expect(picture).toHaveAttribute("data-state", "loading");
  });

  it("keeps its picture on the detail page, which draws no tile beside it", async () => {
    at(`/plugins?item=${YAHOO.id}`);
    await screen.findByRole("heading", { level: 1 });
    await screen.findByRole("figure", { name: /^Pictures of/ });
    expect(tileOf()).toBeNull();
  });

  it("with screenshots and no cover gets no tile, also while the page reads the entry", async () => {
    let answer: (entry: unknown) => void = () => undefined;
    at(`/plugins?item=${PLAIN.id}`, [PLAIN], new Promise((done) => (answer = done)));
    await screen.findByRole("heading", { level: 1 });
    expect(tileOf()).toBeNull();
    answer({ ...entryOf(PLAIN), screenshots: [{ url: `/api/v1/plugins/assets/github/${SHA}/limits.png`, alt: "The limits of the profile" }] });
    await screen.findByRole("figure", { name: /^Pictures of/ });
    expect(tileOf()).toBeNull();
  });

  it.each([
    ["holds no picture", [PLAIN], false],
    ["holds a picture", [item({ installed: true, current: "1.1.0" }), PLAIN], true],
  ])("stands beside a tile that takes its width only in a list that %s, so the titles stay in one line", async (_, entries, pictured) => {
    at("/plugins", entries);
    const table = await screen.findByRole("table");
    const slot = (await within(table).findByRole("img", { name: COVER })).parentElement;
    expect(slot?.hasAttribute("data-pictured")).toBe(pictured);
  });
});
