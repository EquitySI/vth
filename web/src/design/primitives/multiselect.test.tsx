import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { MultiSelect } from ".";
import { WINDOW } from "./multiselect";

afterEach(cleanup);

const SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "ADAUSDT"].map((value) => ({ value, label: value }));
const unit = { one: "symbol", other: "symbols" };

function Host({ options = SYMBOLS, start = [] as string[] }: { options?: typeof SYMBOLS; start?: string[] }) {
  const [values, setValues] = useState(start);
  return (
    <>
      <MultiSelect label="Symbols" unit={unit} options={options} values={values} onChange={setValues} placeholder="All symbols" />
      <button type="button">After</button>
      <output data-testid="picked">{values.join(",")}</output>
    </>
  );
}

const trigger = () => screen.getByRole("button", { name: /Symbols$/ });
const open = () => {
  act(() => trigger().focus());
  fireEvent.click(trigger());
};
const picked = () => screen.getByTestId("picked").textContent;

describe("MultiSelect", () => {
  it("stays open while options are picked and says how many", () => {
    render(<Host />);
    expect(trigger().textContent).toContain("All symbols");
    open();
    const list = screen.getByRole("listbox");
    fireEvent.click(within(list).getByText("ETHUSDT"));
    fireEvent.click(within(list).getByText("BTCUSDT"));
    fireEvent.click(within(list).getByText("SOLUSDT"));
    expect(screen.queryByRole("listbox")).not.toBeNull();
    expect(picked()).toBe("ETHUSDT,BTCUSDT,SOLUSDT");
    expect(trigger().textContent).toContain("3 symbols");
    expect(within(screen.getByRole("listbox")).getAllByRole("option", { selected: true })).toHaveLength(3);
  });

  it("draws three chips and +n, and a chip's x takes its symbol off", () => {
    render(<Host start={["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT"]} />);
    const chips = screen.getByRole("list", { name: /Picked/ });
    expect(within(chips).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["BTCUSDT", "ETHUSDT", "SOLUSDT", "+2"]);
    fireEvent.click(screen.getByRole("button", { name: "Remove ETHUSDT" }));
    expect(picked()).toBe("BTCUSDT,SOLUSDT,XRPUSDT,BNBUSDT");
  });

  it("is driven by the keyboard: arrows move, Space toggles, Escape closes and the focus returns to the trigger", () => {
    render(<Host />);
    open();
    const search = screen.getByRole("combobox", { name: /Search symbols/ });
    expect(document.activeElement).toBe(search);
    fireEvent.keyDown(search, { key: "ArrowDown" });
    fireEvent.keyDown(search, { key: " " });
    fireEvent.keyDown(search, { key: "ArrowDown" });
    fireEvent.keyDown(search, { key: "Enter" });
    expect(picked()).toBe("ETHUSDT,SOLUSDT");
    expect(screen.queryByRole("listbox")).not.toBeNull();
    fireEvent.keyDown(search, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(document.activeElement).toBe(trigger());
  });

  it("closes on a press outside and gives the focus back", async () => {
    render(<Host />);
    open();
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("listbox")).toBeNull();
    await act(() => new Promise((done) => setTimeout(done, 5)));
    expect(document.activeElement).toBe(trigger());
  });

  it("Tab leaves the popup from the search box and closes it", () => {
    render(<Host />);
    open();
    fireEvent.keyDown(screen.getByRole("combobox", { name: /Search symbols/ }), { key: "Tab" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(document.activeElement).toBe(trigger());
  });

  it("searches, selects what was found, and clears", () => {
    render(<Host />);
    open();
    fireEvent.change(screen.getByRole("combobox", { name: /Search symbols/ }), { target: { value: "usdt" } });
    expect(screen.getAllByRole("option")).toHaveLength(6);
    fireEvent.change(screen.getByRole("combobox", { name: /Search symbols/ }), { target: { value: "s" } });
    fireEvent.click(screen.getByRole("button", { name: "Select all" }));
    expect(picked()).toBe("BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,BNBUSDT,ADAUSDT");
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(picked()).toBe("");
    fireEvent.change(screen.getByRole("combobox", { name: /Search symbols/ }), { target: { value: "zzz" } });
    expect(screen.getByText("No match")).not.toBeNull();
  });

  it("never draws more than a window of a long list", () => {
    const many = Array.from({ length: 40_000 }, (_, i) => ({ value: `SYM${i}`, label: `SYM${i}` }));
    render(<Host options={many} />);
    open();
    expect(screen.getAllByRole("option")).toHaveLength(WINDOW);
    expect(screen.getByText(/Showing 50 of 40,000/)).not.toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: /Search symbols/ }), { target: { value: "SYM39999" } });
    expect(screen.getAllByRole("option")).toHaveLength(1);
  });
});
