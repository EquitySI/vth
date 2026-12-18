import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AttachMenu, ComposerBox, HarnessMenu, ModelPicker, UsageRing } from ".";

afterEach(cleanup);

// Card UX-06 for every popup of the composer: it closes on Escape and on a press outside, and the focus goes back to what
// opened it. One row of the table below per popup; each fails when its rule is missing. The rule itself is layers.ts.

const press = (name: string) => fireEvent.pointerDown(screen.getByRole("button", { name }));

function Elsewhere() {
  return <button type="button">Elsewhere</button>;
}

const ROWS = [
  { id: "claude" as const, name: "claude", ready: true, reason: null },
  { id: "codex" as const, name: "codex", ready: true, reason: null },
];

function Models() {
  const [model, setModel] = useState("sonnet");
  return (
    <>
      <ModelPicker
        modelText="Sonnet 5.5"
        levelText="medium"
        models={[
          { id: "sonnet", name: "Sonnet 5.5", note: "Fast", hasLevels: true },
          { id: "opus", name: "Opus 5.5", note: "Deep", hasLevels: true },
        ]}
        model={model}
        levels={[{ value: "medium", label: "Med" }]}
        level="medium"
        onModel={setModel}
        onLevel={() => undefined}
      />
      <Elsewhere />
    </>
  );
}

function Mention() {
  const [open, setOpen] = useState(true);
  const [value, setValue] = useState("hi @");
  return (
    <>
      <ComposerBox
        value={value}
        onChange={setValue}
        placeholder="Ask"
        onSend={() => undefined}
        running={false}
        canSend
        onStop={() => undefined}
        mention={{ open, groups: [{ id: "a", label: "Agents", items: [{ id: "agent:a", label: "Researcher", icon: "bot" as const }] }], empty: "None", active: 0, onActive: () => undefined, onPick: () => undefined, onClose: () => setOpen(false) }}
      />
      <Elsewhere />
    </>
  );
}

interface Popup {
  name: string;
  show: () => void;
  open: () => HTMLElement | null;
  trigger: () => HTMLElement;
  /** Where the focus is while it is open, to press Escape on (the popup's own search box, a row, or the text). */
  inside: () => HTMLElement;
}

const POPUPS: Popup[] = [
  {
    name: "the harness menu",
    show: () => {
      render(
        <>
          <HarnessMenu current="claude" rows={ROWS} onPick={() => undefined} title="Switch harness for this chat" />
          <Elsewhere />
        </>,
      );
      fireEvent.click(screen.getByRole("button", { name: /Harness: claude/ }));
    },
    open: () => screen.queryByRole("menu"),
    trigger: () => screen.getByRole("button", { name: /Harness: claude/ }),
    inside: () => screen.getAllByRole("menuitemradio")[0] as HTMLElement,
  },
  {
    name: "the model popover",
    show: () => {
      render(<Models />);
      fireEvent.click(screen.getByTitle("Model and reasoning level"));
    },
    open: () => screen.queryByRole("dialog"),
    trigger: () => screen.getByTitle("Model and reasoning level"),
    inside: () => screen.getByRole("combobox", { name: "Search models" }),
  },
  {
    name: "the attach menu",
    show: () => {
      render(
        <>
          <AttachMenu groups={[{ id: "file", items: [{ id: "upload", label: "Upload a file", icon: "upload" as const }] }]} onPick={() => undefined} onFiles={() => undefined} />
          <Elsewhere />
        </>,
      );
      fireEvent.click(screen.getByRole("button", { name: "Attach" }));
    },
    open: () => screen.queryByRole("menu"),
    trigger: () => screen.getByRole("button", { name: "Attach" }),
    inside: () => screen.getAllByRole("menuitem")[0] as HTMLElement,
  },
];

describe.each(POPUPS)("$name", (popup) => {
  it("opens", () => {
    popup.show();
    expect(popup.open()).not.toBeNull();
  });

  it("closes on Escape and the focus goes back to its trigger", () => {
    popup.show();
    fireEvent.keyDown(popup.inside(), { key: "Escape" });
    expect(popup.open()).toBeNull();
    expect(popup.trigger()).toHaveFocus();
  });

  it("closes on Escape wherever the focus is", () => {
    popup.show();
    (screen.getByRole("button", { name: "Elsewhere" })).focus();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(popup.open()).toBeNull();
  });

  it("closes on a press outside and the focus goes back to its trigger", async () => {
    popup.show();
    fireEvent.pointerDown(document.body);
    expect(popup.open()).toBeNull();
    await waitFor(() => expect(popup.trigger()).toHaveFocus());
  });

  it("closes on a press on another control, which keeps the focus it took", () => {
    popup.show();
    press("Elsewhere");
    expect(popup.open()).toBeNull();
  });

  it("stays open for a press inside it", () => {
    popup.show();
    fireEvent.pointerDown(popup.inside());
    expect(popup.open()).not.toBeNull();
  });
});

describe("the model popover search", () => {
  it("closes on the first Escape with text typed in the search, instead of clearing it", () => {
    render(<Models />);
    const trigger = screen.getByTitle("Model and reasoning level");
    fireEvent.click(trigger);
    const search = screen.getByRole("combobox", { name: "Search models" });
    fireEvent.change(search, { target: { value: "opu" } });
    expect(search).toHaveValue("opu");
    fireEvent.keyDown(search, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(trigger).toHaveFocus();
    // Opened again, the search starts empty.
    fireEvent.click(trigger);
    expect(screen.getByRole("combobox", { name: "Search models" })).toHaveValue("");
  });
});

describe("the mention menu", () => {
  const open = () => screen.getByLabelText("Message").getAttribute("aria-expanded") === "true";

  it("closes on Escape wherever the focus is, and the focus stays in the text", () => {
    render(<Mention />);
    const field = screen.getByLabelText("Message");
    field.focus();
    expect(open()).toBe(true);
    fireEvent.keyDown(field, { key: "Escape" });
    expect(open()).toBe(false);
    expect(field).toHaveFocus();
  });

  it("closes on Escape with the focus elsewhere", () => {
    render(<Mention />);
    screen.getByRole("button", { name: "Elsewhere" }).focus();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(open()).toBe(false);
  });

  it("closes on a press outside and gives the focus back to the text", async () => {
    render(<Mention />);
    fireEvent.pointerDown(document.body);
    expect(open()).toBe(false);
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveFocus());
  });

  it("stays open for a press inside the composer", () => {
    render(<Mention />);
    fireEvent.pointerDown(screen.getByLabelText("Message"));
    expect(open()).toBe(true);
  });

  it("takes the Escape key itself and does not stop a running turn with it", () => {
    const onStop = vi.fn();
    render(
      <ComposerBox
        value="@"
        onChange={() => undefined}
        placeholder="Ask"
        onSend={() => undefined}
        running
        canSend={false}
        onStop={onStop}
        mention={{ open: true, groups: [], empty: "None", active: 0, onActive: () => undefined, onPick: () => undefined, onClose: () => undefined }}
      />,
    );
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Escape" });
    expect(onStop).not.toHaveBeenCalled();
  });
});

describe("the usage tooltip", () => {
  it("is a hint, not a popover: Escape puts it away, the focus stays on the ring", () => {
    render(<UsageRing value={0.5} text="200k of 400k tokens used" />);
    const ring = screen.getByRole("button", { name: /Context used/ });
    ring.focus();
    fireEvent.focus(ring);
    expect(screen.getByRole("tooltip", { hidden: true })).toBeInTheDocument();
    fireEvent.keyDown(ring, { key: "Escape" });
    expect(screen.queryByRole("tooltip", { hidden: true })).toBeNull();
    expect(ring).toHaveFocus();
  });
});
