import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { PluginsApi } from "../../api/plugins";
import { readPluginsAddress } from "./address";
import { NO_TERMINAL } from "./model";
import { isCode, normalCode, pairingStep, type Pairing } from "./pairing";
import { Plugins } from "./Plugins";
import { EXEC, fakeApi, offers, pairable, prepared, refused, TIGHT, VN30 } from "./testing";

// The pairing box (PLG-45): a package, a profile or a dataset on a page that is not paired asks the server for a code
// on its terminal, takes the 8 characters, sends them once and goes on to the same review. Every state of the box, and
// the code kept nowhere: not in the box after a try, not in the page, the address or the browser's storage.

function Where() {
  const location = useLocation();
  return <p data-testid="where">{`${location.pathname}${location.search}`}</p>;
}

function Harness({ api }: { api: PluginsApi }) {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <Plugins
        api={api}
        now={() => new Date().toISOString()}
        copy={() => undefined}
        address={readPluginsAddress(new URLSearchParams(location.search), location.pathname)}
        navigate={(address, options) => void navigate(address, options)}
      />
      <Where />
    </>
  );
}

/** A server that can pair: a package's review is a package's. */
function pairingApi(over: Parameters<typeof fakeApi>[0] = {}) {
  const api = fakeApi({
    offers: pairable(),
    review: (request) => prepared(request, { kind: request.kind === "python" ? "execution" : request.kind, runs_code: request.kind === "python", files: 0, size_bytes: 0, manifest: null }),
    ...over,
  });
  api.pair.mockImplementation(async () => ({ pairing: "terminal" as const, expires_at: new Date(Date.now() + 120_000).toISOString() }));
  return api;
}

function view(api: PluginsApi, at = `/plugins/marketplace?change=install:${EXEC.id}@0.1.0`) {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Harness api={api} />
    </MemoryRouter>,
  );
}

const field = (modal: HTMLElement) => within(modal).getByRole("textbox", { name: "Code from the terminal" });

const type = (modal: HTMLElement, code: string) => fireEvent.change(field(modal), { target: { value: code } });

const pairButton = (modal: HTMLElement) => within(modal).getByRole("button", { name: "Pair this page" });

async function offered(api: PluginsApi) {
  const modal = await screen.findByRole("dialog");
  await within(modal).findByText("A code appears in the terminal where vth serve runs. Type it here.");
  expect(api.pair).toHaveBeenCalledTimes(1);
  return modal;
}

afterEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

describe("the code", () => {
  it("is 8 characters of the terminal's alphabet; case, spaces and the dash do not matter", () => {
    expect(normalCode(" 7kq2-m9xd ")).toBe("7KQ2M9XD");
    expect(isCode("7kq2-m9xd")).toBe(true);
    expect(isCode("7KQ2M9X")).toBe(false);
    expect(isCode("7KQ2M9XI")).toBe(false);
  });

  it("counts wrong tries and is void at the fifth", () => {
    let box: Pairing = pairingStep({ state: "asking" }, { type: "offered", expires_at: "2099-01-01T00:00:00Z" });
    for (let at = 1; at <= 4; at += 1) {
      box = pairingStep(box, { type: "refused", error: refused("FORBIDDEN", "code_wrong", "wrong").view });
      expect(box).toMatchObject({ state: "offered", wrong: at });
    }
    expect(pairingStep(box, { type: "refused", error: refused("FORBIDDEN", "code_wrong", "wrong").view })).toEqual({ state: "locked" });
    expect(pairingStep(box, { type: "refused", error: refused("FORBIDDEN", "code_void", "void").view })).toEqual({ state: "locked" });
  });
});

describe("the pairing box", () => {
  it("is offered for a package, a profile and a dataset: it asks for a code on the terminal and prepares nothing", async () => {
    for (const one of [EXEC, TIGHT, VN30]) {
      const api = pairingApi();
      const { unmount } = view(api, `/plugins?change=install:${one.id}@${one.latest}`);
      const modal = await offered(api);
      expect(within(modal).getByText(/The code is good for [12]:\d\d/)).toBeInTheDocument();
      expect(pairButton(modal)).toBeDisabled();
      expect(api.prepare).not.toHaveBeenCalled();
      expect(api.confirm).not.toHaveBeenCalled();
      unmount();
    }
  });

  it("opens from the row's Install button and says on the page that the first click pairs it", async () => {
    const api = pairingApi();
    view(api, "/plugins/marketplace?kind=source,execution,connector");
    expect(await screen.findByText("Packages, profiles and datasets ask for a code first")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Install Execution algorithms" }));
    await offered(api);
  });

  it("says a wrong code with the tries left, and empties the field", async () => {
    const api = pairingApi();
    api.confirm.mockRejectedValueOnce(refused("FORBIDDEN", "code_wrong", "that is not the code the terminal shows"));
    view(api);
    const modal = await offered(api);
    type(modal, "7KQ2-M9XA");
    fireEvent.click(pairButton(modal));
    expect(await within(modal).findByText("That is not the code the terminal shows. 4 tries left.")).toBeInTheDocument();
    expect(api.confirm).toHaveBeenCalledWith("7KQ2M9XA");
    expect(field(modal)).toHaveValue("");
    expect(api.prepare).not.toHaveBeenCalled();
  });

  it("is void after 5 wrong codes: no field, and a new code is asked for only on the button", async () => {
    const api = pairingApi();
    const wrong = refused("FORBIDDEN", "code_wrong", "wrong");
    api.confirm.mockRejectedValueOnce(wrong).mockRejectedValueOnce(wrong).mockRejectedValueOnce(wrong).mockRejectedValueOnce(wrong);
    api.confirm.mockRejectedValueOnce(refused("FORBIDDEN", "code_void", "too many wrong codes; ask for a new one"));
    view(api);
    const modal = await offered(api);
    for (let at = 1; at <= 5; at += 1) {
      type(modal, `7KQ2-M9X${at}`);
      fireEvent.click(pairButton(modal));
      if (at < 5) {
        await within(modal).findByText(`That is not the code the terminal shows. ${5 - at === 1 ? "1 try left" : `${5 - at} tries left`}.`);
      }
    }
    expect(await within(modal).findByText("Five wrong codes: this code is void")).toBeInTheDocument();
    expect(api.confirm).toHaveBeenCalledTimes(5);
    expect(within(modal).queryByRole("textbox")).toBeNull();
    expect(api.pair).toHaveBeenCalledTimes(1);
    fireEvent.click(within(modal).getByRole("button", { name: "Ask for a new code" }));
    await within(modal).findByRole("textbox", { name: "Code from the terminal" });
    expect(api.pair).toHaveBeenCalledTimes(2);
    expect(field(modal)).toHaveValue("");
  });

  it("expires after its time: the field goes with what was typed", async () => {
    const api = pairingApi();
    api.pair.mockResolvedValueOnce({ pairing: "terminal", expires_at: new Date(Date.now() + 300).toISOString() });
    view(api);
    const modal = await offered(api);
    type(modal, "7KQ2");
    expect(await within(modal).findByText("The code expired", {}, { timeout: 3_000 })).toBeInTheDocument();
    expect(within(modal).queryByRole("textbox")).toBeNull();
    expect(within(modal).getByRole("button", { name: "Ask for a new code" })).toBeInTheDocument();
    expect(api.confirm).not.toHaveBeenCalled();
  });

  it("expires when the server says so", async () => {
    const api = pairingApi();
    api.confirm.mockRejectedValueOnce(refused("FORBIDDEN", "code_expired", "the code expired; ask for a new one"));
    view(api);
    const modal = await offered(api);
    type(modal, "7KQ2M9XD");
    fireEvent.click(pairButton(modal));
    expect(await within(modal).findByText("The code expired")).toBeInTheDocument();
  });

  it("falls back to the command line with its reason when the server cannot show a code", async () => {
    const api = pairingApi();
    api.pair.mockImplementationOnce(async () => {
      // As the server: it reads as terminal-only from now on.
      api.offers.mockResolvedValue(offers());
      throw refused("UNAVAILABLE", "no_terminal", "this server does not run in the foreground of a terminal");
    });
    view(api);
    const modal = await screen.findByRole("dialog");
    expect(await within(modal).findByText("This server cannot show a code")).toBeInTheDocument();
    expect(within(modal).getByText(NO_TERMINAL)).toBeInTheDocument();
    expect(within(modal).getByText("vth plugins install equitysi/exec --version 0.1.0")).toBeInTheDocument();
    expect(within(modal).queryByRole("textbox")).toBeNull();
    expect(api.offers).toHaveBeenCalledTimes(1);
    // Closed, the rows read the offers again and show the command with the reason.
    fireEvent.click(within(modal).getAllByRole("button", { name: "Close" }).at(-1) as HTMLElement);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(api.offers).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("Install from a terminal")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Install Execution algorithms" })).toBeNull();
    expect(api.prepare).not.toHaveBeenCalled();
  });

  it("is cleared on Cancel: the next box starts empty", async () => {
    const api = pairingApi();
    view(api);
    let modal = await offered(api);
    type(modal, "7KQ2-M9");
    fireEvent.click(within(modal).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(await screen.findByRole("button", { name: "Install Execution algorithms" }));
    modal = await screen.findByRole("dialog");
    await within(modal).findByRole("textbox", { name: "Code from the terminal" });
    expect(field(modal)).toHaveValue("");
    expect(api.pair).toHaveBeenCalledTimes(2);
  });
});

describe("after the right code", () => {
  it("goes on to the review, shows when the pairing ends, and keeps the code nowhere", async () => {
    const api = pairingApi();
    const until = new Date(Date.now() + 15 * 60_000).toISOString();
    api.confirm.mockImplementationOnce(async () => {
      // As the server: the new cookie is paired, so the offers read again say so.
      api.offers.mockResolvedValue(pairable({ kinds: { ...pairable().kinds, python: { changes: "click", reason: null, message: null } }, ui_session: { paired: true, expires_at: until, can_pair: true } }));
      return { paired: true, expires_at: until, can_pair: true };
    });
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    view(api);
    const modal = await offered(api);
    type(modal, "7kq2-m9xd");
    fireEvent.click(pairButton(modal));
    await waitFor(() => expect(api.prepare).toHaveBeenCalledWith({ kind: "python", action: "install", name: EXEC.id, version: "0.1.0" }, expect.anything()));
    expect(api.confirm).toHaveBeenCalledTimes(1);
    expect(api.confirm).toHaveBeenCalledWith("7KQ2M9XD");
    const review = await screen.findByRole("dialog");
    expect(await within(review).findByText("This runs code on this computer with your rights")).toBeInTheDocument();
    expect(within(review).getByText(/^Paired with the terminal: the pairing ends in 1[45]:\d\d$/)).toBeInTheDocument();
    expect(screen.getByText("This page is paired with the terminal")).toBeInTheDocument();
    // The code is in no field, no text, no attribute, no address and no storage.
    expect(within(review).queryByRole("textbox")).toBeNull();
    const html = document.body.innerHTML.toUpperCase();
    expect(html).not.toContain("7KQ2M9XD");
    expect(html).not.toContain("7KQ2-M9XD");
    expect(screen.getByTestId("where").textContent?.toUpperCase()).not.toContain("7KQ2");
    expect(setItem.mock.calls.flat().join(" ").toUpperCase()).not.toContain("7KQ2");
    expect(localStorage.length + sessionStorage.length).toBe(0);
    setItem.mockRestore();
    expect(api.pair).toHaveBeenCalledTimes(1);
  });

  it("changes by click while paired: no box, and Pin is offered", async () => {
    const paired = pairable({
      kinds: { ...pairable().kinds, python: { changes: "click", reason: null, message: null } },
      ui_session: { paired: true, expires_at: new Date(Date.now() + 10 * 60_000).toISOString(), can_pair: true },
    });
    const api = pairingApi({ offers: paired });
    view(api);
    await screen.findByRole("dialog");
    await waitFor(() => expect(api.prepare).toHaveBeenCalledTimes(1));
    expect(api.pair).not.toHaveBeenCalled();
  });

  it("asks for a code again in the same modal when the pairing ended before the review", async () => {
    const paired = pairable({
      kinds: { ...pairable().kinds, python: { changes: "click", reason: null, message: null } },
      ui_session: { paired: true, expires_at: new Date(Date.now() + 10 * 60_000).toISOString(), can_pair: true },
    });
    const api = pairingApi({ offers: paired });
    api.prepare.mockRejectedValueOnce(refused("FORBIDDEN", "not_ui_session", "pair this page"));
    view(api);
    const modal = await offered(api);
    expect(field(modal)).toHaveValue("");
  });
});
