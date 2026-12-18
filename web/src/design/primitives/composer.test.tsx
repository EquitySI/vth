import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AttachTile, ComposerBox, ContextSwitch, HarnessIcon, HarnessIconSheet, HarnessMenu, ModelPicker, QueueList, UsageRing, type ModelPickerProps } from ".";

afterEach(cleanup);

describe("the harness marks", () => {
  it("name each harness for a screen reader, and hide from it beside a name", () => {
    render(<HarnessIconSheet />);
    for (const name of ["claude", "codex", "antigravity", "pi agent"]) {
      expect(screen.getAllByRole("img", { name }).length).toBe(2);
    }
    cleanup();
    const { container } = render(<HarnessIcon harness="pi" size={24} decorative />);
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByRole("img")).toBeNull();
  });
});

const MODELS = [
  { id: "sonnet", name: "Sonnet 5.5", note: "Fast and balanced", hasLevels: true },
  { id: "opus", name: "Opus 5.5", note: "The deepest reasoning", hasLevels: true },
  { id: "agy", name: "Gemini Pro", note: "Long context", hasLevels: false },
];
const LEVELS = ["low", "medium", "high"].map((value) => ({ value, label: value }));

function Picker(props: Partial<ModelPickerProps> & { onChanged?: (what: string) => void }) {
  const [model, setModel] = useState("sonnet");
  const [level, setLevel] = useState("medium");
  const none = model === "agy";
  return (
    <>
      <ModelPicker
        modelText={MODELS.find((entry) => entry.id === model)?.name ?? ""}
        levelText={none ? null : level}
        models={MODELS}
        model={model}
        levels={none ? [] : LEVELS}
        level={none ? null : level}
        onModel={(id) => {
          setModel(id);
          props.onChanged?.(`model:${id}`);
        }}
        onLevel={(value) => {
          setLevel(value);
          props.onChanged?.(`level:${value}`);
        }}
        {...props}
      />
      <button type="button">Elsewhere</button>
    </>
  );
}

const chip = () => screen.getByTitle("Model and reasoning level");

describe("the model popover", () => {
  it("opens with the search focused and the models listed, the chosen one checked", () => {
    render(<Picker />);
    fireEvent.click(chip());
    expect(screen.getByRole("combobox", { name: "Search models" })).toHaveFocus();
    const options = within(screen.getByRole("listbox", { name: "Models" })).getAllByRole("option");
    expect(options.map((entry) => entry.getAttribute("aria-selected"))).toEqual(["true", "false", "false"]);
    expect(screen.getByRole("radiogroup", { name: "Effort" })).toBeInTheDocument();
  });

  it("goes from the model to the Effort row with the keys, picks with Enter, and returns the focus to the chip", () => {
    const changed: string[] = [];
    render(<Picker onChanged={(what) => changed.push(what)} />);
    fireEvent.click(chip());
    const search = screen.getByRole("combobox", { name: "Search models" });
    fireEvent.keyDown(search, { key: "ArrowDown" });
    fireEvent.keyDown(search, { key: "Enter" });
    expect(changed).toEqual(["model:opus"]);
    // The popover stays open, with the chosen level focused.
    const medium = screen.getByRole("radio", { name: "medium" });
    expect(medium).toHaveFocus();
    fireEvent.keyDown(medium, { key: "ArrowRight" });
    expect(screen.getByRole("radio", { name: "high" })).toHaveFocus();
    fireEvent.keyDown(screen.getByRole("radio", { name: "high" }), { key: "Enter" });
    expect(changed).toEqual(["model:opus", "level:high", "level:high"]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(chip()).toHaveFocus();
    expect(chip()).toHaveAccessibleName("Opus 5.5 high");
  });

  it("moves to the Effort row with Tab and back to the models with Up", () => {
    render(<Picker />);
    fireEvent.click(chip());
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Search models" }), { key: "Tab" });
    expect(screen.getByRole("radio", { name: "medium" })).toHaveFocus();
    fireEvent.keyDown(screen.getByRole("radio", { name: "medium" }), { key: "ArrowUp" });
    expect(screen.getByRole("combobox", { name: "Search models" })).toHaveFocus();
  });

  it("closes at the model click for a harness with no levels, and shows no Effort row for it", () => {
    render(<Picker />);
    fireEvent.click(chip());
    fireEvent.click(screen.getByRole("option", { name: /Gemini Pro/ }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(chip()).toHaveAccessibleName("Gemini Pro");
    fireEvent.click(chip());
    expect(screen.queryByRole("radiogroup", { name: "Effort" })).toBeNull();
  });

  it("closes with Escape, keeps the model, and a click outside closes it too", () => {
    render(<Picker />);
    fireEvent.click(chip());
    fireEvent.click(screen.getByRole("option", { name: /Opus/ }));
    fireEvent.keyDown(screen.getByRole("radio", { name: "medium" }), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(chip()).toHaveFocus();
    expect(chip()).toHaveAccessibleName(/Opus 5.5/);
    fireEvent.click(chip());
    fireEvent.pointerDown(screen.getByRole("button", { name: "Elsewhere" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("searches the models and says when nothing fits", () => {
    render(<Picker />);
    fireEvent.click(chip());
    const search = screen.getByRole("combobox", { name: "Search models" });
    fireEvent.change(search, { target: { value: "deepest" } });
    expect(within(screen.getByRole("listbox", { name: "Models" })).getAllByRole("option")).toHaveLength(1);
    fireEvent.change(search, { target: { value: "zebra" } });
    expect(screen.getByText("No match")).toBeInTheDocument();
  });
});

describe("the harness menu", () => {
  const ROWS = [
    { id: "claude" as const, name: "claude", ready: true, reason: null },
    { id: "codex" as const, name: "codex", ready: true, reason: null },
    { id: "antigravity" as const, name: "antigravity", ready: false, reason: "Sign in on the PC" },
  ];

  it("lists the harnesses with their state, checks the current one and cannot pick one that is not ready", () => {
    const onPick = vi.fn();
    render(<HarnessMenu current="claude" rows={ROWS} onPick={onPick} title="Switch harness for this chat" />);
    fireEvent.click(screen.getByRole("button", { name: /Harness: claude/ }));
    const items = screen.getAllByRole("menuitemradio");
    expect(items.map((entry) => entry.getAttribute("aria-checked"))).toEqual(["true", "false", "false"]);
    expect(within(items[2] as HTMLElement).getByText("Sign in on the PC")).toBeInTheDocument();
    fireEvent.click(items[2] as HTMLElement);
    expect(onPick).not.toHaveBeenCalled();
    fireEvent.click(items[1] as HTMLElement);
    expect(onPick).toHaveBeenCalledWith("codex");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("walks with the arrows over the rows that are ready and closes with Escape, back on the mark", () => {
    render(<HarnessMenu current="claude" rows={ROWS} onPick={() => undefined} title="Switch harness for this chat" />);
    const mark = screen.getByRole("button", { name: /Harness: claude/ });
    fireEvent.click(mark);
    const items = screen.getAllByRole("menuitemradio");
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(items[0] as HTMLElement, { key: "ArrowDown" });
    expect(items[1]).toHaveFocus();
    fireEvent.keyDown(items[1] as HTMLElement, { key: "ArrowDown" });
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(items[0] as HTMLElement, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(mark).toHaveFocus();
  });
});

function Box(props: Partial<React.ComponentProps<typeof ComposerBox>> & { start?: string }) {
  const [value, setValue] = useState(props.start ?? "");
  return (
    <ComposerBox
      value={value}
      onChange={setValue}
      placeholder="Ask"
      onSend={() => undefined}
      running={false}
      canSend={value.trim() !== ""}
      onStop={() => undefined}
      {...props}
    />
  );
}

describe("the composer box", () => {
  it("sends with Enter and starts a line with Shift+Enter", () => {
    const onSend = vi.fn();
    render(<Box start="hello" onSend={onSend} />);
    const field = screen.getByRole("textbox", { name: "Message" });
    fireEvent.keyDown(field, { key: "Enter", shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: "Enter" });
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it("keeps Send grey until there is something to send", () => {
    render(<Box />);
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("is Stop while the agent runs, and Escape stops it", () => {
    const onStop = vi.fn();
    render(<Box running onStop={onStop} />);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Message" }), { key: "Escape" });
    expect(onStop).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("button", { name: "Queue" })).toBeNull();
  });

  it("adds a Queue button beside Stop when something is typed while the agent runs", () => {
    const onSend = vi.fn();
    render(<Box running start="and the fees" onSend={onSend} />);
    fireEvent.click(screen.getByRole("button", { name: "Queue" }));
    expect(onSend).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Stop" })).toBeEnabled();
  });

  it("turns a pasted file into its name and size, and the text of a paste stays text", () => {
    const onFiles = vi.fn();
    render(<Box onFiles={onFiles} />);
    const field = screen.getByRole("textbox", { name: "Message" });
    const png = new File([new Uint8Array(5)], "shot.png", { type: "image/png" });
    fireEvent.paste(field, { clipboardData: { files: [png], getData: () => "" } });
    expect(onFiles).toHaveBeenCalledWith([{ name: "shot.png", size: 5, type: "image/png" }]);
    fireEvent.paste(field, { clipboardData: { files: [], getData: () => "text" } });
    expect(onFiles).toHaveBeenCalledTimes(1);
  });

  it("draws Drop to attach while a file is dragged over, and attaches the file that is dropped", () => {
    const onFiles = vi.fn();
    render(
      <main>
        <Box onFiles={onFiles} />
      </main>,
    );
    const file = new File(["x"], "table.csv", { type: "text/csv" });
    const transfer = { types: ["Files"], files: [file] };
    fireEvent.dragEnter(document, { dataTransfer: transfer });
    expect(screen.getByText("Drop to attach")).toBeInTheDocument();
    fireEvent.drop(document, { dataTransfer: transfer });
    expect(screen.queryByText("Drop to attach")).toBeNull();
    expect(onFiles).toHaveBeenCalledWith([{ name: "table.csv", size: 1, type: "text/csv" }]);
  });

  it("ignores a drag that holds no file", () => {
    render(<Box onFiles={() => undefined} />);
    fireEvent.dragEnter(document, { dataTransfer: { types: ["text/plain"], files: [] } });
    expect(screen.queryByText("Drop to attach")).toBeNull();
  });

  it("walks the mention menu from the text, picks with Enter and puts it away with Escape or a click outside", () => {
    const onPick = vi.fn();
    const onClose = vi.fn();
    const mention = {
      open: true,
      groups: [{ id: "agents", label: "Agents", items: [{ id: "agent:a", label: "Researcher", icon: "bot" as const }, { id: "agent:b", label: "Backtester", icon: "bot" as const }] }],
      empty: "None",
      active: 1,
      onActive: () => undefined,
      onPick,
      onClose,
    };
    render(
      <>
        <Box start="hi @" mention={mention} />
        <button type="button">Elsewhere</button>
      </>,
    );
    const field = screen.getByRole("combobox", { name: "Message" });
    expect(field).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(field, { key: "Enter" });
    expect(onPick).toHaveBeenCalledWith("agent:b");
    fireEvent.keyDown(field, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.pointerDown(screen.getByRole("button", { name: "Elsewhere" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("keeps the footnote and the hint on one line each", () => {
    render(<Box footnote="workstation - claude" hint="The open page is sent in the background, not shown here." />);
    expect(screen.getByText("workstation - claude")).toBeInTheDocument();
    expect(screen.getByText(/open page is sent/)).toBeInTheDocument();
  });
});

describe("the Page context switch and the usage ring", () => {
  it("is a switch with the page in its title text", () => {
    const onChange = vi.fn();
    render(<ContextSwitch on={false} onChange={onChange} page="/research/runs/r_5a0b9c12" />);
    const toggle = screen.getByRole("switch", { name: "Page context" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toHaveAttribute("title", "Page context: /research/runs/r_5a0b9c12");
    fireEvent.click(toggle);
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("says its usage in one line when it is pointed at, and Escape puts it away", () => {
    render(<UsageRing value={0.14} text="54.5k of 400k tokens used" />);
    const ring = screen.getByRole("button", { name: "Context used: 54.5k of 400k tokens used" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.focus(ring);
    expect(screen.getByRole("tooltip", { hidden: true })).toHaveTextContent("54.5k of 400k tokens used");
    fireEvent.keyDown(ring, { key: "Escape" });
    expect(screen.queryByRole("tooltip", { hidden: true })).toBeNull();
  });
});

describe("a file tile", () => {
  it("shows the number, the size and a remove button, and the progress while it uploads", () => {
    const onRemove = vi.fn();
    render(<AttachTile index={2} name="trades.csv" size="340 KB" kind="data" state="uploading" progress={0.4} onRemove={onRemove} />);
    expect(screen.getByText("#2")).toBeInTheDocument();
    expect(screen.getByText("Uploading 40%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Upload of trades.csv" })).toHaveAttribute("value", "0.4");
    fireEvent.click(screen.getByRole("button", { name: "Remove trades.csv" }));
    expect(onRemove).toHaveBeenCalled();
  });

  it("says an error in words and offers Retry only when it can help", () => {
    const onRetry = vi.fn();
    const { rerender } = render(<AttachTile index={1} name="a.exe" size="1 KB" kind="text" state="error" progress={0} error="Type not supported" onRemove={() => undefined} onRetry={onRetry} />);
    expect(screen.getByText("Type not supported")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    rerender(<AttachTile index={1} name="a.csv" size="1 KB" kind="data" state="error" progress={0} error="Upload failed" retryable onRemove={() => undefined} onRetry={onRetry} />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalled();
  });
});

describe("the queued follow-ups", () => {
  const items = [
    { id: "q1", text: "Then the fees.", files: 0 },
    { id: "q2", text: "And the table.", files: 1 },
  ];

  it("lists them in order with Edit, Remove and Send now", () => {
    const onRemove = vi.fn();
    const onSendNow = vi.fn();
    render(<QueueList items={items} onEdit={() => undefined} onRemove={onRemove} onSendNow={onSendNow} />);
    expect(screen.getByRole("heading", { name: "Queued follow-ups (2)" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove follow-up 2" }));
    fireEvent.click(screen.getByRole("button", { name: "Send now: follow-up 1" }));
    expect(onRemove).toHaveBeenCalledWith("q2");
    expect(onSendNow).toHaveBeenCalledWith("q1");
  });

  it("edits a row in place: Enter saves, Escape leaves it as it was", () => {
    const onEdit = vi.fn();
    render(<QueueList items={items} onEdit={onEdit} onRemove={() => undefined} onSendNow={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit follow-up 1" }));
    const field = screen.getByRole("textbox", { name: "Edit follow-up 1" });
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "Then 6 bps." } });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(onEdit).toHaveBeenCalledWith("q1", "Then 6 bps.");
    fireEvent.click(screen.getByRole("button", { name: "Edit follow-up 2" }));
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Edit follow-up 2" }), { key: "Escape" });
    expect(screen.queryByRole("textbox", { name: "Edit follow-up 2" })).toBeNull();
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("draws nothing for an empty queue", () => {
    const { container } = render(<QueueList items={[]} onEdit={() => undefined} onRemove={() => undefined} onSendNow={() => undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("a held queue", () => {
  it("says Paused with its way out in one line, and Resume lets it go", () => {
    const onResume = vi.fn();
    render(<QueueList items={[{ id: "q1", text: "Then the fees.", files: 0 }]} onEdit={() => undefined} onRemove={() => undefined} onSendNow={() => undefined} paused onResume={onResume} />);
    expect(screen.getByRole("status")).toHaveTextContent("Paused: Send now or Resume");
    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(onResume).toHaveBeenCalledTimes(1);
  });

  it("says nothing about a pause while the queue goes on", () => {
    render(<QueueList items={[{ id: "q1", text: "Then the fees.", files: 0 }]} onEdit={() => undefined} onRemove={() => undefined} onSendNow={() => undefined} />);
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
  });
});

describe("a file that was refused", () => {
  it("says what to change in one line and offers no Retry when the file itself is the problem", () => {
    render(<AttachTile index={1} name="big.csv" size="42 MB" kind="data" state="error" progress={0} error="Too large (max 20 MB)" fix="Choose a file under 20 MB" onRemove={() => undefined} onRetry={() => undefined} />);
    expect(screen.getByText("Choose a file under 20 MB")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });
});
