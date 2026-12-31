import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PROVIDER_IDS } from "../contract/providers";
import { providerCatalog } from "../../../tests/fixtures/providers";
import { ProviderSelect } from ".";

afterEach(cleanup);

function Host({ onChange = () => undefined, value = "claude" as string | null }: { onChange?: (id: string | null) => void; value?: string | null }) {
  const [current, setCurrent] = useState(value);
  return (
    <>
      <ProviderSelect label="Harness" value={current} providers={providerCatalog()} defaultLabel="Chat default" onChange={(id) => { setCurrent(id); onChange(id); }} />
      <button type="button">Elsewhere</button>
    </>
  );
}

const trigger = () => screen.getByRole("button", { name: /Harness/ });

describe("the harness choice of an agent", () => {
  it("lists the chat default and the nine harnesses, each with its state", () => {
    render(<Host />);
    fireEvent.click(trigger());
    const options = within(screen.getByRole("listbox", { name: "Harness" })).getAllByRole("option");
    expect(options).toHaveLength(1 + PROVIDER_IDS.length);
    expect(within(options[1] as HTMLElement).getByText("Needs login")).toBeInTheDocument();
    expect(within(options[5] as HTMLElement).getByText("Not installed")).toBeInTheDocument();
    expect(screen.getAllByText("Ready").length).toBeGreaterThanOrEqual(6);
  });

  it("picks a ready harness with the pointer and gives the focus back", () => {
    const onChange = vi.fn();
    render(<Host onChange={onChange} />);
    fireEvent.click(trigger());
    fireEvent.click(screen.getByRole("option", { name: /^codex/ }));
    expect(onChange).toHaveBeenCalledWith("codex");
    expect(trigger()).toHaveFocus();
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("does not pick one that is not installed or needs a sign-in", () => {
    const onChange = vi.fn();
    render(<Host onChange={onChange} />);
    fireEvent.click(trigger());
    fireEvent.click(screen.getByRole("option", { name: /^grok/ }));
    fireEvent.click(screen.getByRole("option", { name: /^devin/ }));
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("option", { name: /^grok/ })).toHaveAttribute("aria-disabled", "true");
  });

  it("shows a harness that no row lists under its own name", () => {
    render(<Host value="demo-harness" />);
    expect(trigger()).toHaveAccessibleName(/demo-harness/);
    expect(trigger()).not.toHaveTextContent(/claude|Chat default/);
  });

  it("closes on Escape and on a press outside and the focus goes back to the trigger", async () => {
    render(<Host />);
    act(() => trigger().focus());
    fireEvent.click(trigger());
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(trigger()).toHaveFocus();
    fireEvent.click(trigger());
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("listbox")).toBeNull();
    await waitFor(() => expect(trigger()).toHaveFocus());
  });

  it("walks only the harnesses that are ready with the arrow keys", () => {
    render(<Host />);
    fireEvent.click(trigger());
    const current = document.activeElement as HTMLElement;
    fireEvent.keyDown(current, { key: "ArrowDown" });
    expect((document.activeElement as HTMLElement).getAttribute("aria-disabled")).toBeNull();
  });
});
