import { fireEvent, screen } from "@testing-library/react-native";
import { useState } from "react";
import { Menu, Select } from "..";
import { openOptions, pickValue, selectControl } from "../testing";
import { renderIn } from "./harness";

const OPTIONS = [
  { value: "a", label: "Alpha", group: "One" },
  { value: "b", label: "Beta", detail: "second", group: "One" },
  { value: "c", label: "Gamma", disabled: true, group: "Two" },
];

function Chooser({ onChange }: { onChange: (value: string) => void }) {
  const [value, setValue] = useState("a");
  return (
    <Select
      label="Kind"
      value={value}
      options={OPTIONS}
      searchable
      onChange={(next) => {
        setValue(next);
        onChange(next);
      }}
    />
  );
}

describe("a Select", () => {
  it("shows its value, opens its options in a sheet and picks one", async () => {
    const onChange = jest.fn();
    await renderIn(<Chooser onChange={onChange} />);
    expect(selectControl("Kind")).toBeTruthy();
    expect(await openOptions("Kind")).toEqual(["Alpha", "Beta", "Gamma"]);
    await pickValue("Kind", "Beta");
    expect(onChange).toHaveBeenCalledWith("b");
    expect(screen.queryAllByRole("option")).toHaveLength(0);
  });

  it("does not pick a disabled option", async () => {
    const onChange = jest.fn();
    await renderIn(<Chooser onChange={onChange} />);
    await openOptions("Kind");
    await fireEvent.press(screen.getByRole("option", { name: "Gamma" }));
    expect(onChange).not.toHaveBeenCalled();
  });

  it("filters its options by what is typed, and closes on the back button", async () => {
    await renderIn(<Chooser onChange={() => undefined} />);
    await openOptions("Kind");
    await fireEvent.changeText(screen.getByLabelText("Search Kind"), "bet");
    expect(screen.getAllByRole("option")).toHaveLength(1);
    await fireEvent(screen.getByTestId("popup-sheet"), "requestClose");
    expect(screen.queryByTestId("popup-sheet")).toBeNull();
  });
});

describe("a Menu", () => {
  it("opens its actions in a sheet, runs the picked one and closes", async () => {
    const onPick = jest.fn();
    await renderIn(<Menu label="Actions" groups={[{ id: "g", items: [{ id: "rename", label: "Rename" }, { id: "gone", label: "Delete", danger: true }] }]} onPick={onPick} />);
    await fireEvent.press(screen.getByRole("button", { name: "Actions" }));
    await fireEvent.press(screen.getByRole("menuitem", { name: "Delete" }));
    expect(onPick).toHaveBeenCalledWith("gone");
    expect(screen.queryByTestId("popup-sheet")).toBeNull();
  });
});
