import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { Button, Dialog, TextField } from ".";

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

afterEach(cleanup);

describe("a dialog and the focus", () => {
  it("keeps the cursor in a field while it is typed in, and gives the focus back when it closes", () => {
    render(<Opener />);
    const opener = screen.getByRole("button", { name: "Rename" });
    opener.focus();
    fireEvent.click(opener);
    expect(screen.getByRole("dialog")).toHaveFocus();
    const field = screen.getByRole("textbox", { name: "Name" });
    field.focus();
    fireEvent.change(field, { target: { value: "a" } });
    fireEvent.change(field, { target: { value: "ab" } });
    expect(field).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });
});
