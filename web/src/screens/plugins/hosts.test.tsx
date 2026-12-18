import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { PluginsApi } from "../../api/plugins";
import { readPluginsAddress } from "./address";
import { parseOrigin } from "./parts/Hosts";
import { Plugins } from "./Plugins";
import { EXEC, fakeApi, offers, prepared } from "./testing";

// The hosts of a review (PLG-46): a package lists bare host names (Spec 41 section 5.1), which the modal draws as the
// host they are; only a host the rules refuse is drawn red, "Not allowed".

function Harness({ api }: { api: PluginsApi }) {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <Plugins
      api={api}
      now={() => new Date().toISOString()}
      copy={() => undefined}
      address={readPluginsAddress(new URLSearchParams(location.search), location.pathname)}
      navigate={(address, options) => void navigate(address, options)}
    />
  );
}

const CLICK = { changes: "click" as const, reason: null, message: null };

function packageReview(hosts: string[]) {
  const api = fakeApi({
    offers: offers({ kinds: { ...offers().kinds, python: CLICK }, ui_session: { paired: true, expires_at: "2099-01-01T00:00:00Z", can_pair: true } }),
    review: (request) => prepared(request, { kind: "source", runs_code: true, manifest: { hosts, sends: "Symbols, to the exchange.", credentials: [] } }),
  });
  render(
    <MemoryRouter initialEntries={[`/plugins?change=install:${EXEC.id}@0.1.0`]}>
      <Harness api={api} />
    </MemoryRouter>,
  );
}

describe("a host of a review", () => {
  it("draws a bare host the catalog lists as allowed, and a refused one red", async () => {
    packageReview(["www.okx.com", "ws.okx.com:8443", "*.okx.com"]);
    const modal = await screen.findByRole("dialog");
    const list = await within(modal).findByRole("list", { name: /connects to/ });
    for (const host of ["www.okx.com", "ws.okx.com:8443"]) {
      const chip = within(list).getByText(host).parentElement as HTMLElement;
      expect(chip).not.toHaveAttribute("data-refused");
      expect(within(chip).getByText("host")).toBeInTheDocument();
    }
    const refused = within(list).getByText("*.okx.com").parentElement as HTMLElement;
    expect(refused).toHaveAttribute("data-refused");
    expect(within(refused).getByText("Not allowed")).toBeInTheDocument();
    expect(within(list).getAllByText("Not allowed")).toHaveLength(1);
  });
});

describe("parseOrigin", () => {
  it("takes a bare host name with an optional port, and https and wss origins", () => {
    expect(parseOrigin("www.okx.com")).toEqual({ scheme: "host", host: "www.okx.com", ok: true });
    expect(parseOrigin("api.example.com:8443")).toEqual({ scheme: "host", host: "api.example.com:8443", ok: true });
    expect(parseOrigin("https://api.example.com")).toEqual({ scheme: "https", host: "api.example.com", ok: true });
    expect(parseOrigin("wss://stream.example.com")).toEqual({ scheme: "wss", host: "stream.example.com", ok: true });
  });

  it("refuses a wildcard, a path, another scheme, upper case and spaces", () => {
    for (const text of ["*.okx.com", "okx.com/api", "http://okx.com", "ftp://okx.com", "OKX.com", "okx .com", "https://*.okx.com", "-okx.com", ""]) {
      expect(parseOrigin(text).ok, text).toBe(false);
    }
  });
});
