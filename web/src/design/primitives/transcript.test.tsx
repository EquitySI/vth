import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ReasoningRow } from "./reasoningrow";
import { ToolCall, ToolFold } from "./toolcall";
import { Transcript, type TranscriptRowData } from "./transcript";

afterEach(cleanup);

const rows = (count: number): TranscriptRowData[] => Array.from({ length: count }, (_, index) => ({ id: `r${index}`, node: <p>{`Row ${index}`}</p> }));

describe("the transcript", () => {
  it("is a log with a name, quiet and busy while an answer streams", () => {
    const { rerender } = render(<Transcript label="Messages with Chief" rows={rows(2)} follow="2" />);
    const log = screen.getByRole("log", { name: "Messages with Chief" });
    expect(log).not.toHaveAttribute("aria-busy");
    expect(log.tabIndex).toBe(0);
    rerender(<Transcript label="Messages with Chief" rows={rows(2)} follow="2" busy />);
    expect(log).toHaveAttribute("aria-busy", "true");
    expect(log).toHaveAttribute("aria-live", "off");
  });

  it("says once, politely, what finished", () => {
    render(<Transcript label="Log" rows={rows(1)} follow="1" announce="Chief replied" />);
    expect(screen.getByRole("status")).toHaveTextContent("Chief replied");
  });

  it("draws the newest rows and shows the earlier ones in steps", () => {
    render(<Transcript label="Log" rows={rows(25)} follow="25" windowSize={10} />);
    expect(screen.queryByText("Row 14")).toBeNull();
    expect(screen.getByText("Row 15")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show 10 earlier" }));
    expect(screen.getByText("Row 5")).toBeInTheDocument();
    expect(screen.queryByText("Row 4")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 5 earlier" }));
    expect(screen.getByText("Row 0")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /earlier/ })).toBeNull();
  });

  it("draws a day separator before the row it belongs to, and the empty content when there is no row", () => {
    const { rerender } = render(<Transcript label="Log" rows={[{ id: "a", day: "Yesterday", node: <p>A</p> }]} follow="1" />);
    expect(within(screen.getByRole("log")).getByRole("separator", { name: "Yesterday" })).toBeInTheDocument();
    rerender(<Transcript label="Log" rows={[]} follow="0" empty={<p>Ask anything</p>} />);
    expect(screen.getByText("Ask anything")).toBeInTheDocument();
  });

  it("offers Jump to latest when it opens away from the end", () => {
    render(<Transcript label="Log" rows={rows(5)} follow="5" openAway />);
    expect(screen.getByRole("button", { name: "Jump to latest" })).toBeInTheDocument();
  });
});

describe("the reasoning row", () => {
  it("opens from the keyboard's button and says so", () => {
    render(<ReasoningRow streaming={false} seconds={9} text={"First thought.\nSecond thought."} />);
    const head = screen.getByRole("button", { name: /Thought for 9 s/ });
    expect(head).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Second thought.")).toBeNull();
    fireEvent.click(head);
    expect(head).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/Second thought\./)).toBeInTheDocument();
  });

  it("says Thinking while it streams", () => {
    render(<ReasoningRow streaming seconds={null} text="Looking at it" />);
    expect(screen.getByRole("button", { name: /Thinking/ })).toBeInTheDocument();
  });
});

describe("a tool call", () => {
  it("is closed with its title and status, and opens to show the input and output", () => {
    render(<ToolCall kind="run" title="Run vth backtest summary" status="done" duration="1.9 s" input="$ vth backtest summary" output="12 windows" />);
    const head = screen.getByRole("button", { name: /Run vth backtest summary/ });
    expect(head).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(head);
    expect(head).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/12 windows/)).toBeInTheDocument();
  });

  it("says why it failed", () => {
    render(<ToolCall kind="run" title="Run logs" status="failed" input="$ logs" output="" error="The command exited with code 2." defaultOpen />);
    expect(screen.getByText("The command exited with code 2.")).toBeInTheDocument();
  });

  it("folds under a count, with the failed ones counted, closed until it is opened", () => {
    render(
      <ToolFold count={3} failed={1}>
        <p>Inside</p>
      </ToolFold>,
    );
    const head = screen.getByRole("button", { name: /3 tool calls/ });
    expect(head).toHaveTextContent("1 failed");
    expect(head).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Inside")).toBeNull();
    fireEvent.click(head);
    expect(screen.getByText("Inside")).toBeInTheDocument();
  });
});
