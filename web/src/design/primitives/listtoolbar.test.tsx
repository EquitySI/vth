import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ListToolbar, type ListToolbarProps } from "./listtoolbar";
import { StatusChip } from "./statuschip";

// The bar above a list: one Filter menu that adds chips, the count, the columns and the view, the slash that
// finds the search, and the selection bar that takes the place of all of it.

afterEach(cleanup);

const STATUS = [
  { value: "failed", label: "Failed" },
  { value: "succeeded", label: "Succeeded" },
];

function bar(over: Partial<ListToolbarProps> = {}) {
  const calls = { search: vi.fn(), filter: vi.fn(), clear: vi.fn(), column: vi.fn(), reset: vi.fn(), sort: vi.fn(), view: vi.fn() };
  render(
    <ListToolbar
      label="Search and filter the runs"
      search={{ label: "Search runs", placeholder: "Search", value: "", onChange: calls.search }}
      filters={{ fields: [{ id: "status", label: "Status", options: STATUS, values: [] }], onChange: calls.filter, onClear: calls.clear }}
      sort={{ value: "new", options: [{ value: "new", label: "Newest first" }, { value: "old", label: "Oldest first" }], onChange: calls.sort }}
      count="7 of 42"
      columns={{
        items: [
          { id: "name", label: "Name", locked: true },
          { id: "size", label: "Size" },
        ],
        visible: ["name", "size"],
        onToggle: calls.column,
        onReset: calls.reset,
      }}
      view={[{ id: "auto", label: "Evaluate on open", hint: "Runs a backtest when an alpha opens.", checked: false, onChange: calls.view }]}
      {...over}
    />,
  );
  return calls;
}

describe("the toolbar", () => {
  it("has the search, one Filter menu, the count, Columns and View", () => {
    bar();
    expect(screen.getByRole("searchbox", { name: "Search runs" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Filter" })).toBeInTheDocument();
    expect(screen.getByText("7 of 42")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Columns" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "View" })).toBeInTheDocument();
  });

  it("asks for a filter from the menu and shows each filter on as a chip that can be removed", () => {
    const calls = bar();
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Failed" }));
    expect(calls.filter).toHaveBeenCalledExactlyOnceWith("status", ["failed"]);
    cleanup();
    const again = bar({ filters: { fields: [{ id: "status", label: "Status", options: STATUS, values: ["failed"] }], onChange: vi.fn(), onClear: vi.fn() } });
    expect(again.filter).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Status: Failed, remove filter" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  });

  it("clears the filters from the chips", () => {
    const onClear = vi.fn();
    bar({ filters: { fields: [{ id: "status", label: "Status", options: STATUS, values: ["failed"] }], onChange: vi.fn(), onClear } });
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onClear).toHaveBeenCalledOnce();
  });

  it("keeps the name column on and toggles the others", () => {
    const calls = bar();
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));
    const items = screen.getAllByRole("menuitemcheckbox");
    expect(items.map((item) => item.textContent)).toEqual(expect.arrayContaining([expect.stringMatching(/Name/), expect.stringMatching(/Size/)]));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: /Size/ }));
    expect(calls.column).toHaveBeenCalledExactlyOnceWith("size");
  });

  it("puts a switch of the View menu with its one-line hint", () => {
    const calls = bar();
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    expect(screen.getByRole("menuitemcheckbox", { name: /Evaluate on open/ })).toHaveTextContent("Runs a backtest when an alpha opens.");
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: /Evaluate on open/ }));
    expect(calls.view).toHaveBeenCalledExactlyOnceWith(true);
  });

  it("focuses the search on the slash, but not while a field is being typed in", () => {
    bar();
    fireEvent.keyDown(document.body, { key: "/" });
    expect(screen.getByRole("searchbox", { name: "Search runs" })).toHaveFocus();
    const other = document.createElement("input");
    document.body.append(other);
    other.focus();
    fireEvent.keyDown(other, { key: "/" });
    expect(other).toHaveFocus();
    other.remove();
  });

  it("is a toolbar with a name", () => {
    bar();
    expect(screen.getByRole("toolbar", { name: "Search and filter the runs" })).toBeInTheDocument();
  });
});

describe("the selection bar", () => {
  it("takes the place of the search and the filters, with the count, the actions and Clear selection", () => {
    const onClear = vi.fn();
    const onPress = vi.fn();
    bar({ selection: { count: 3, note: "Compare takes up to 6.", actions: [{ id: "compare", label: "Compare", onPress }, { id: "delete", label: "Delete", danger: true, onPress: vi.fn() }], onClear } });
    expect(screen.getByText("3 selected")).toBeInTheDocument();
    expect(screen.getByText("Compare takes up to 6.")).toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Filter" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Compare" }));
    expect(onPress).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(onClear).toHaveBeenCalledOnce();
  });

  it("has a disabled action that says so", () => {
    bar({ selection: { count: 1, actions: [{ id: "compare", label: "Compare", disabled: true, onPress: vi.fn() }], onClear: vi.fn() } });
    expect(screen.getByRole("button", { name: "Compare" })).toBeDisabled();
  });
});

describe("a status chip", () => {
  it("says the status in words and opens the reason of a failure in a popover", () => {
    render(<StatusChip label="Failed" tone="danger" icon="alert" reason="Not enough bars" reasonTitle="Why it failed" />);
    const chip = screen.getByRole("button", { name: /Failed/ });
    expect(chip).toHaveTextContent("Failed");
    fireEvent.click(chip);
    const popover = screen.getByRole("dialog", { name: "Why it failed" });
    expect(within(popover).getByText("Not enough bars")).toBeInTheDocument();
  });

  it("is plain text without a reason", () => {
    render(<StatusChip label="Succeeded" tone="success" icon="check" />);
    expect(screen.getByText("Succeeded")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
