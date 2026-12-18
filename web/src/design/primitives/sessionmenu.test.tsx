import { cleanup, render, screen } from "@testing-library/react";
import { SessionChoices } from "./sessionmenu";

afterEach(cleanup);

const harnesses = [{ id: "claude" as const, name: "Claude", ready: true, reason: null }];
const noop = () => undefined;

describe("the session choices", () => {
  it("is a menu of the renew row and the harnesses", () => {
    render(<SessionChoices harnesses={harnesses} onRenew={noop} onNew={noop} />);
    expect(screen.getByRole("menu", { name: "New session" })).toBeTruthy();
    expect(screen.getAllByRole("menuitem")).toHaveLength(2);
  });

  it("holds no empty menu when a search finds nothing: it says so in a status", () => {
    render(<SessionChoices harnesses={harnesses} sessions={[{ id: "s1", title: "Walk-forward", when: "5 min ago", home: false }]} query="zzz" onQuery={noop} onRenew={noop} onNew={noop} />);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("No session matches");
  });

  it("lists what a search found as menu items", () => {
    render(<SessionChoices harnesses={harnesses} sessions={[{ id: "s1", title: "Walk-forward", when: "5 min ago", home: false }]} query="walk" onQuery={noop} onRenew={noop} onNew={noop} />);
    expect(screen.getAllByRole("menuitem")).toHaveLength(1);
  });
});
