import { act, cleanup, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import { useState } from "react";
import { useViewportWidth } from "./device";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CellText, DataTable, ROW_HEIGHT, WINDOW_FROM, fitColumns, useColumnChoice, type DataColumn, type DataSelection } from "./datatable";

// The dense table on its own: the order of a sort, the ticks, the keyboard, how many rows exist in the document
// for a long list, and which columns are drawn when there is no room.

interface Row {
  id: string;
  name: string;
  value: number;
}

const rowsOf = (count: number): Row[] => Array.from({ length: count }, (_, index) => ({ id: `r_${String(index).padStart(4, "0")}`, name: `name ${index}`, value: index * 3 }));

const COLUMNS: DataColumn<Row>[] = [
  { id: "name", label: "Name", priority: 1, minWidth: 200, sortable: true, primary: true, render: (row) => <CellText>{row.name}</CellText> },
  { id: "value", label: "Value", align: "end", priority: 1, width: 80, sortable: true, render: (row) => <CellText number>{row.value}</CellText> },
  { id: "note", label: "Note", priority: 2, width: 200, render: () => <CellText>note</CellText> },
  { id: "extra", label: "Extra", priority: 3, width: 300, render: () => <CellText>extra</CellText> },
];

afterEach(cleanup);

describe("sorting", () => {
  it("says which column is sorted and which way, and asks for the sort of a column when its header is pressed", () => {
    const onSort = vi.fn();
    render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(3)} rowKey={(row) => row.id} sort={{ key: "value", asc: false, onSort }} />);
    expect(screen.getByRole("columnheader", { name: /^Value/ })).toHaveAttribute("aria-sort", "descending");
    expect(screen.getByRole("columnheader", { name: /^Name/ })).toHaveAttribute("aria-sort", "none");
    expect(screen.getByRole("columnheader", { name: /^Note/ })).not.toHaveAttribute("aria-sort");
    fireEvent.click(screen.getByRole("button", { name: /^Name/ }));
    expect(onSort).toHaveBeenCalledExactlyOnceWith("name");
    expect(screen.queryByRole("button", { name: /^Note/ })).not.toBeInTheDocument();
  });

  it("says ascending too", () => {
    render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(3)} rowKey={(row) => row.id} sort={{ key: "name", asc: true, onSort: vi.fn() }} />);
    expect(screen.getByRole("columnheader", { name: /^Name/ })).toHaveAttribute("aria-sort", "ascending");
  });
});

describe("rows", () => {
  it("draws one row a line, a header of its own, and the row count for assistive technology", () => {
    render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(5)} rowKey={(row) => row.id} />);
    const table = screen.getByRole("table", { name: "Rows" });
    expect(within(table).getAllByRole("row")).toHaveLength(6);
    expect(table).toHaveAttribute("aria-rowcount", "6");
    expect(ROW_HEIGHT).toBe(32);
  });

  it("shows the empty content in place of rows and the skeleton while it loads", () => {
    const { rerender } = render(<DataTable label="Rows" columns={COLUMNS} rows={[]} rowKey={(row) => row.id} empty={<p>Nothing here</p>} />);
    expect(screen.getByText("Nothing here")).toBeInTheDocument();
    rerender(<DataTable label="Rows" columns={COLUMNS} rows={[]} rowKey={(row) => row.id} loading />);
    expect(screen.getByRole("table", { name: "Rows" })).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("Nothing here")).not.toBeInTheDocument();
  });

  it("marks the open row and the new row", () => {
    render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(3)} rowKey={(row) => row.id} current="r_0001" fresh={(row) => row.id === "r_0002"} />);
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[1]).toHaveAttribute("aria-current", "true");
    expect(rows[0]).not.toHaveAttribute("aria-current");
    expect(rows[2]).toHaveAttribute("data-fresh");
  });
});

function Picking({ onOpen, limit }: { onOpen?: (row: Row) => void; limit?: number }) {
  const [selected, setSelected] = useState<string[]>([]);
  const selection: DataSelection = {
    selected,
    onToggle: (key) => setSelected((was) => (was.includes(key) ? was.filter((item) => item !== key) : [...was, key])),
    onToggleAll: (keys, on) => setSelected(on ? keys : []),
    rowLabel: (key) => `Select ${key}`,
    disabled: (key) => limit !== undefined && !selected.includes(key) && selected.length >= limit,
    onClear: () => setSelected([]),
  };
  return (
    <>
      <output aria-label="Picked">{selected.join(",")}</output>
      <DataTable label="Rows" columns={COLUMNS} rows={rowsOf(5)} rowKey={(row) => row.id} selection={selection} onOpen={onOpen} openLabel={(row) => `Open ${row.id}`} />
    </>
  );
}

const picked = () => screen.getByLabelText("Picked").textContent ?? "";
function rowAt(index: number): HTMLElement {
  const row = screen.getAllByRole("row").slice(1)[index];
  if (!row) {
    throw new Error(`no row ${index}`);
  }
  return row;
}

describe("selection", () => {
  it("ticks a row with its box, every row of the page with the header box, and says so with aria-selected", () => {
    render(<Picking />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Select r_0001" }));
    expect(picked()).toBe("r_0001");
    expect(rowAt(1)).toHaveAttribute("aria-selected", "true");
    expect(rowAt(0)).toHaveAttribute("aria-selected", "false");
    fireEvent.click(screen.getByRole("checkbox", { name: "Select every row of this page" }));
    expect(picked().split(",")).toHaveLength(5);
    fireEvent.click(screen.getByRole("checkbox", { name: "Select every row of this page" }));
    expect(picked()).toBe("");
  });

  it("switches the boxes off past the limit", () => {
    render(<Picking limit={2} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Select r_0000" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select r_0001" }));
    expect(screen.getByRole("checkbox", { name: "Select r_0002" })).toBeDisabled();
    expect(screen.getByRole("checkbox", { name: "Select r_0000" })).toBeEnabled();
  });
});

describe("keyboard", () => {
  it("is one tab stop a row: the row, and its menu only while the row holds the focus", () => {
    render(<Picking onOpen={vi.fn()} />);
    expect(rowAt(0)).toHaveAttribute("tabindex", "0");
    expect(rowAt(1)).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("checkbox", { name: "Select r_0000" })).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("button", { name: "Actions of r_0000" })).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("button", { name: "Actions of r_0001" })).toHaveAttribute("tabindex", "-1");
  });

  it("reaches the menu of a row with the right arrow and comes back with the left arrow", () => {
    render(<Picking onOpen={vi.fn()} />);
    rowAt(0).focus();
    fireEvent.keyDown(rowAt(0), { key: "ArrowRight" });
    const menu = screen.getByRole("button", { name: "Actions of r_0000" });
    expect(menu).toHaveFocus();
    fireEvent.keyDown(menu, { key: "ArrowLeft" });
    expect(rowAt(0)).toHaveFocus();
  });

  it("moves with Up, Down, Home and End, ticks with Space, opens with Enter and clears with Escape", () => {
    const onOpen = vi.fn();
    render(<Picking onOpen={onOpen} />);
    rowAt(0).focus();
    fireEvent.keyDown(rowAt(0), { key: "ArrowDown" });
    expect(rowAt(1)).toHaveFocus();
    fireEvent.keyDown(rowAt(1), { key: "ArrowDown" });
    expect(rowAt(2)).toHaveFocus();
    fireEvent.keyDown(rowAt(2), { key: "ArrowUp" });
    expect(rowAt(1)).toHaveFocus();
    fireEvent.keyDown(rowAt(1), { key: "End" });
    expect(rowAt(4)).toHaveFocus();
    fireEvent.keyDown(rowAt(4), { key: "ArrowDown" });
    expect(rowAt(4)).toHaveFocus();
    fireEvent.keyDown(rowAt(4), { key: "Home" });
    expect(rowAt(0)).toHaveFocus();
    fireEvent.keyDown(rowAt(0), { key: " " });
    expect(picked()).toBe("r_0000");
    fireEvent.keyDown(rowAt(0), { key: "Enter" });
    expect(onOpen).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: "r_0000" }));
    fireEvent.keyDown(rowAt(0), { key: "Escape" });
    expect(picked()).toBe("");
  });

  it("opens a row on a double click", () => {
    const onOpen = vi.fn();
    render(<Picking onOpen={onOpen} />);
    fireEvent.doubleClick(rowAt(2));
    expect(onOpen).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: "r_0002" }));
  });
});

describe("the menu of a row", () => {
  it("has Open first, the verbs of the row, and Copy id last", () => {
    const onRowAction = vi.fn();
    render(
      <DataTable
        label="Rows"
        columns={COLUMNS}
        rows={rowsOf(2)}
        rowKey={(row) => row.id}
        onOpen={vi.fn()}
        rowMenu={() => [{ id: "verbs", items: [{ id: "archive", label: "Archive it" }] }]}
        onRowAction={onRowAction}
        copyId={(row) => row.id}
        menuOpenRow="r_0001"
      />,
    );
    const menu = screen.getByRole("menu", { name: "Actions of r_0001" });
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual([expect.stringMatching(/^Open/), "Archive it", "Copy id"]);
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Archive it" }));
    expect(onRowAction).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: "r_0001" }), "archive");
  });
});

describe("a long list", () => {
  it("draws every row of a short page and only the rows in view of a long one", () => {
    const { rerender } = render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(WINDOW_FROM)} rowKey={(row) => row.id} />);
    expect(screen.getAllByRole("row")).toHaveLength(WINDOW_FROM + 1);
    rerender(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(3000)} rowKey={(row) => row.id} />);
    const drawn = screen.getAllByRole("row").length;
    expect(drawn).toBeGreaterThan(10);
    expect(drawn).toBeLessThan(60);
    expect(screen.getByRole("table", { name: "Rows" })).toHaveAttribute("aria-rowcount", "3001");
    expect(screen.getByRole("region", { name: "Rows" })).toHaveAttribute("tabindex", "0");
  });

  it("draws the rows of the place it was scrolled to, keeping each at its own index", () => {
    render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(3000)} rowKey={(row) => row.id} />);
    const region = screen.getByRole("region", { name: "Rows" });
    expect(screen.queryByText("name 2000")).not.toBeInTheDocument();
    fireEvent.scroll(region, { target: { scrollTop: 2000 * ROW_HEIGHT } });
    expect(screen.getByText("name 2000")).toBeInTheDocument();
    expect(screen.queryByText("name 0")).not.toBeInTheDocument();
    expect(screen.getAllByRole("row").length).toBeLessThan(60);
    expect(screen.getByText("name 2000").closest("tr")).toHaveAttribute("aria-rowindex", "2002");
  });

  it("can be asked to window a short list", () => {
    render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(40)} rowKey={(row) => row.id} windowed />);
    expect(screen.getAllByRole("row").length).toBeLessThan(41);
  });
});

describe("the footer", () => {
  it("says which rows are drawn of how many, pages with Previous and Next and sizes the page", () => {
    const onPage = vi.fn();
    const onPageSize = vi.fn();
    render(
      <DataTable
        label="Rows"
        columns={COLUMNS}
        rows={rowsOf(20)}
        rowKey={(row) => row.id}
        footer={{ page: 2, pageSize: 20, pageSizes: [10, 20, 0], total: 42, onPage, onPageSize }}
      />,
    );
    expect(screen.getByText("Rows 21 to 40 of 42")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(onPage).toHaveBeenLastCalledWith(1);
    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(onPage).toHaveBeenLastCalledWith(3);
    fireEvent.click(screen.getByRole("button", { name: /per page/ }));
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "All" }));
    expect(onPageSize).toHaveBeenCalledExactlyOnceWith(0);
  });

  it("turns Previous off on the first page and Next off on the last", () => {
    const { rerender } = render(
      <DataTable label="Rows" columns={COLUMNS} rows={rowsOf(10)} rowKey={(row) => row.id} footer={{ page: 1, pageSize: 10, pageSizes: [10], total: 25, onPage: vi.fn(), onPageSize: vi.fn() }} />,
    );
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    rerender(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(5)} rowKey={(row) => row.id} footer={{ page: 3, pageSize: 10, pageSizes: [10], total: 25, onPage: vi.fn(), onPageSize: vi.fn() }} />);
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
  });
});

describe("hidden columns", () => {
  it("drops the columns of the highest priority number first, the rightmost of them first, and never a priority 1", () => {
    // 200 + 80 + 200 + 300 = 780.
    expect(fitColumns(COLUMNS, null, 2000, 0)).toEqual({ shown: ["name", "value", "note", "extra"], noRoom: [] });
    expect(fitColumns(COLUMNS, null, 700, 0)).toEqual({ shown: ["name", "value", "note"], noRoom: ["extra"] });
    expect(fitColumns(COLUMNS, null, 300, 0)).toEqual({ shown: ["name", "value"], noRoom: ["note", "extra"] });
    expect(fitColumns(COLUMNS, null, 50, 0).shown).toEqual(["name", "value"]);
  });

  it("counts the fixed columns against the room, and draws every column when the width is not known", () => {
    expect(fitColumns(COLUMNS, null, 500, 0).shown).toEqual(["name", "value", "note"]);
    expect(fitColumns(COLUMNS, null, 500, 100).shown).toEqual(["name", "value"]);
    expect(fitColumns(COLUMNS, null, 0, 0).shown).toEqual(["name", "value", "note", "extra"]);
  });

  it("draws only the columns the viewer chose, and reports what has no room", () => {
    expect(fitColumns(COLUMNS, ["extra"], 2000, 0)).toEqual({ shown: ["name", "value", "extra"], noRoom: [] });
    render(<DataTable label="Rows" columns={COLUMNS} rows={rowsOf(2)} rowKey={(row) => row.id} choice={{ wanted: ["name"], noRoom: [], toggle: vi.fn(), reset: vi.fn(), reportNoRoom: vi.fn() }} />);
    expect(screen.queryByRole("columnheader", { name: /^Note/ })).not.toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^Name/ })).toBeInTheDocument();
  });
});

describe("the columns the viewer chose", () => {
  beforeEach(() => window.localStorage.clear());

  it("starts with the defaults, keeps a choice in the browser and goes back to the defaults", () => {
    const all = ["name", "value", "note", "extra"];
    const { result } = renderHook(() => useColumnChoice("test-list"));
    expect(result.current.wanted).toBeNull();
    act(() => result.current.toggle("extra", all));
    expect(result.current.wanted).toEqual(["name", "value", "note"]);
    expect(JSON.parse(window.localStorage.getItem("vth.cols.test-list") ?? "null")).toEqual(["name", "value", "note"]);
    act(() => result.current.toggle("extra", all));
    expect(result.current.wanted).toEqual(all);
    const again = renderHook(() => useColumnChoice("test-list"));
    expect(again.result.current.wanted).toEqual(all);
    act(() => result.current.reset());
    expect(result.current.wanted).toBeNull();
    expect(window.localStorage.getItem("vth.cols.test-list")).toBeNull();
  });

  it("ignores a stored value that is not a list of ids", () => {
    window.localStorage.setItem("vth.cols.test-list", '{"a":1}');
    const { result } = renderHook(() => useColumnChoice("test-list"));
    expect(result.current.wanted).toBeNull();
  });
});

describe("the first draw, before the frame is measured", () => {
  const widthDesc = Object.getOwnPropertyDescriptor(window, "innerWidth");
  const matchMedia = window.matchMedia;
  const rect = HTMLElement.prototype.getBoundingClientRect;

  afterEach(() => {
    if (widthDesc) {
      Object.defineProperty(window, "innerWidth", widthDesc);
    }
    window.matchMedia = matchMedia;
    HTMLElement.prototype.getBoundingClientRect = rect;
  });

  /** A phone's browser: a touch screen 360 wide that widens the page to whatever overflows it, so the window's width
   * (read by useViewportWidth) is that of the columns drawn when they are wider than the screen. */
  function phone() {
    window.matchMedia = ((query: string) => ({
      matches: query.includes("pointer: coarse") || query.includes("hover: none"),
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    })) as typeof window.matchMedia;
    Object.defineProperty(window, "innerWidth", {
      configurable: true,
      get: () => Math.max(360, [...document.querySelectorAll("col")].reduce((sum, col) => sum + (Number.parseInt(col.style.width, 10) || 0), 0)),
    });
    HTMLElement.prototype.getBoundingClientRect = function () {
      return { x: 0, y: 0, top: 0, left: 0, right: 360, bottom: 600, width: 360, height: 600, toJSON: () => ({}) };
    };
  }

  const WIDE: DataColumn<Row>[] = [
    ...COLUMNS,
    { id: "more", label: "More", priority: 3, width: 300, render: () => <CellText>more</CellText> },
    { id: "most", label: "Most", priority: 3, width: 300, render: () => <CellText>most</CellText> },
  ];

  function Screen() {
    // As the gallery does: the PC's workspace from 1 024 px, the app's view below it.
    const width = useViewportWidth();
    return width >= 1024 ? <p>PC</p> : <DataTable label="Rows" columns={WIDE} rows={rowsOf(3)} rowKey={(row) => row.id} />;
  }

  it("does not draw every column first: a phone's browser would widen the page, swap the screen for the PC's and back, without end", () => {
    phone();
    expect(() => render(<Screen />)).not.toThrow();
    expect(screen.queryByText("PC")).not.toBeInTheDocument();
    // Measured at 360 px: the columns that never go are drawn and the rest have no room.
    expect(screen.getByRole("columnheader", { name: "Name" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Extra" })).not.toBeInTheDocument();
  });

  it("draws every column when the frame has no width to measure (a test, a hidden frame)", () => {
    render(<DataTable label="Rows" columns={WIDE} rows={rowsOf(3)} rowKey={(row) => row.id} />);
    expect(screen.getByRole("columnheader", { name: "Most" })).toBeInTheDocument();
  });
});
