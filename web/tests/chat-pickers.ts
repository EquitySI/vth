import { fireEvent, screen, within } from "@testing-library/react";

// For the Chat tests: the composer's harness menu and its model popover (UX11-39), whose chip is named by its words.

export const modelChip = (): HTMLElement => screen.getByTitle("Model and reasoning level");

/** The model popover, opened from its chip. */
export function openModels(): HTMLElement {
  if (modelChip().getAttribute("aria-expanded") !== "true") {
    fireEvent.click(modelChip());
  }
  return screen.getByRole("dialog", { name: "Model and reasoning level" });
}

const closeModels = () => fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });

/** Picks a harness in the menu titled "Switch harness for this chat". */
export function switchHarness(name: string): void {
  fireEvent.click(screen.getByRole("button", { name: /^Harness: / }));
  fireEvent.click(within(screen.getByRole("menu", { name: "Switch harness for this chat" })).getByRole("menuitemradio", { name: new RegExp(name, "i") }));
}

/** Picks the harness, then a model by its name in the popover; a model with levels leaves Effort open, Escape closes it. */
export function pickEngine(harness: string, modelName: string): void {
  switchHarness(harness);
  fireEvent.click(within(openModels()).getByText(modelName));
  if (modelChip().getAttribute("aria-expanded") === "true") {
    closeModels();
  }
}

/** The words of the popover's Effort levels; none when the model has none. */
export function effortLevels(): string[] {
  const group = within(openModels()).queryByRole("radiogroup");
  const words = group ? within(group).getAllByRole("radio").map((radio) => radio.textContent ?? "") : [];
  closeModels();
  return words;
}
