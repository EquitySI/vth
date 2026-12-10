import { act, fireEvent, screen } from "@testing-library/react-native";
import { useState } from "react";
import { Text } from "react-native";
import { Button, Dialog, TextField } from "..";
import { renderIn } from "./harness";

function Opener() {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  return (
    <>
      <Button label="Rename" onPress={() => setOpen(true)} />
      {open ? (
        <Dialog title="Rename" actions={null} onClose={() => setOpen(false)}>
          <TextField label="Name" value={name} onChange={setName} />
        </Dialog>
      ) : null}
    </>
  );
}

describe("a dialog", () => {
  it("keeps what is typed in a field while it is typed in, and closes on the back button", async () => {
    await renderIn(<Opener />);
    await fireEvent.press(screen.getByRole("button", { name: "Rename" }));
    expect(screen.getByLabelText("Rename")).toBeTruthy();
    const field = screen.getByLabelText("Name");
    await fireEvent.changeText(field, "a");
    await fireEvent.changeText(screen.getByLabelText("Name"), "ab");
    expect(screen.getByLabelText("Name").props.value).toBe("ab");
    await act(async () => screen.getByTestId("dialog").props.onRequestClose());
    expect(screen.queryByTestId("dialog")).toBeNull();
  });

  it("closes on its Close button, and stays while it is not dismissible", async () => {
    const onClose = jest.fn();
    const view = await renderIn(
      <Dialog title="Delete" actions={null} onClose={onClose}>
        <Text>body</Text>
      </Dialog>,
    );
    await fireEvent.press(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await view.unmount();
    const stay = jest.fn();
    await renderIn(
      <Dialog title="Deleting" actions={null} onClose={stay} dismissible={false}>
        <Text>body</Text>
      </Dialog>,
    );
    expect(screen.getByTestId("dialog").props.onRequestClose).toBeUndefined();
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
  });
});
