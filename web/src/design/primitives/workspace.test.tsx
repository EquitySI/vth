import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BarCopy, BarToggle, TopBar, Workspace } from "./workspace";

// The PC workspace frame (P1b): the dock in the body under the top bar (SH-01), its focus and closing (SH-02), the busy
// toggle's spinner (SH-03), the skip link, the focus after a navigation and the copy answer's closing (SH-08).

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  Reflect.deleteProperty(HTMLElement.prototype, "clientWidth");
});

const press = (target: Element) => fireEvent.pointerDown(target);

function setWidth(width: number) {
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => width });
}

function Harness({ onClose, maximized = false, viewKey = "a" }: { onClose?: () => void; maximized?: boolean; viewKey?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Workspace
      topBar={
        <TopBar>
          <BarToggle icon="panelRight" label="Agent Dock" pressed={open} onPress={() => setOpen((was) => !was)} />
        </TopBar>
      }
      viewKey={viewKey}
      dock={open ? <textarea aria-label="Ask" /> : undefined}
      dockMaximized={maximized}
      onCloseDock={() => {
        onClose?.();
        setOpen(false);
      }}
    >
      <main>
        <button type="button">In the page</button>
      </main>
    </Workspace>
  );
}

const openDock = () => {
  const toggle = screen.getByRole("button", { name: "Agent Dock" });
  toggle.focus();
  fireEvent.click(toggle);
  return toggle;
};

describe("the Agent Dock in the workspace (SH-01, SH-02)", () => {
  it("is drawn in the body beside the view, under the top bar, which runs over it", () => {
    setWidth(1400);
    render(<Harness />);
    openDock();
    const dock = screen.getByRole("complementary", { name: "Agent Dock" });
    const view = document.getElementById("view");
    expect(dock.parentElement).toBe(view?.parentElement);
    expect(screen.getByRole("banner").compareDocumentPosition(dock) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("separator", { name: "Chat panel width" })).toBeInTheDocument();
  });

  it("makes the page inert while maximized, with no edge", () => {
    setWidth(1400);
    render(<Harness maximized />);
    openDock();
    expect(screen.getByRole("complementary", { name: "Agent Dock" })).toHaveAttribute("data-maximized");
    expect(document.getElementById("view")).toHaveAttribute("inert");
    expect(screen.queryByRole("separator", { name: "Chat panel width" })).toBeNull();
  });

  it("takes the focus on its message field when it opens and gives it back to the toggle when it closes", () => {
    setWidth(1400);
    render(<Harness />);
    const toggle = openDock();
    expect(screen.getByRole("textbox", { name: "Ask" })).toHaveFocus();
    fireEvent.click(toggle);
    expect(screen.queryByRole("textbox", { name: "Ask" })).toBeNull();
    expect(toggle).toHaveFocus();
  });

  it("as a sheet closes on Escape and the focus returns to the toggle", () => {
    setWidth(700);
    render(<Harness />);
    const toggle = openDock();
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Ask" }), { key: "Escape" });
    expect(screen.queryByRole("textbox", { name: "Ask" })).toBeNull();
    expect(toggle).toHaveFocus();
  });

  it("as a sheet closes on a press outside it, not on a press inside or on the toggle", () => {
    setWidth(700);
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    const toggle = openDock();
    press(screen.getByRole("textbox", { name: "Ask" }));
    press(toggle);
    expect(onClose).not.toHaveBeenCalled();
    press(screen.getByRole("button", { name: "In the page" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("stays beside the view, a pane, when the window is wide", () => {
    setWidth(1200);
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    openDock();
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Ask" }), { key: "Escape" });
    press(screen.getByRole("button", { name: "In the page" }));
    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("the busy dock toggle (SH-03)", () => {
  it("carries the spinner while an agent answers, and nothing when idle", () => {
    const { rerender, container } = render(<BarToggle icon="panelRight" label="Agent Dock" pressed={false} busy onPress={() => undefined} />);
    expect(container.querySelector("button [data-size='sm']")).not.toBeNull();
    rerender(<BarToggle icon="panelRight" label="Agent Dock" pressed={false} onPress={() => undefined} />);
    expect(container.querySelector("button [data-size='sm']")).toBeNull();
  });
});

describe("the skip link and the focus after a navigation (SH-08)", () => {
  it("is first in the tab order and moves the focus to the page", () => {
    render(<Harness />);
    const skip = screen.getByRole("link", { name: "Skip to content" });
    expect(document.querySelector("a, button")).toBe(skip);
    fireEvent.click(skip);
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("puts the focus on the new page when a link replaced the view", () => {
    const { rerender } = render(<Harness viewKey="a" />);
    (document.activeElement as HTMLElement | null)?.blur();
    rerender(<Harness viewKey="b" />);
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("the answer under Copy address (SH-08)", () => {
  const failing = () => Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  const draw = () =>
    render(
      <>
        <BarCopy label="Copy address" value="/research/runs?x=1" />
        <button type="button">Elsewhere</button>
      </>,
    );

  it("closes on a press outside and the focus returns to its button", async () => {
    failing();
    draw();
    const button = screen.getByRole("button", { name: "Copy address" });
    fireEvent.click(button);
    press(screen.getByRole("textbox", { name: "Address of this view" }));
    expect(screen.getByRole("textbox", { name: "Address of this view" })).toBeInTheDocument();
    press(document.body);
    expect(screen.queryByRole("textbox", { name: "Address of this view" })).toBeNull();
    await waitFor(() => expect(button).toHaveFocus());
  });

  it("closes Address copied on Escape, with the focus on its button", async () => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: () => Promise.resolve() } });
    draw();
    const button = screen.getByRole("button", { name: "Copy address" });
    fireEvent.click(button);
    expect(await screen.findByText("Address copied")).toBeVisible();
    // The button listens for Escape in an effect after the text is drawn, so an Escape right away can come too early.
    // This ends within 1 s, before the text goes by itself after 2.5 s.
    await waitFor(() => {
      fireEvent.keyDown(document.body, { key: "Escape" });
      expect(screen.queryByText("Address copied")).toBeNull();
    });
    expect(button).toHaveFocus();
  });

  it("does not take the focus from another control that was pressed", async () => {
    failing();
    draw();
    fireEvent.click(screen.getByRole("button", { name: "Copy address" }));
    const other = screen.getByRole("button", { name: "Elsewhere" });
    other.focus();
    press(other);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
    expect(other).toHaveFocus();
  });
});
