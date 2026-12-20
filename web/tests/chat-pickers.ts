import { fireEvent, screen, within } from "@testing-library/react";
import { pickValue } from "../src/design/primitives/testing";

// For the Chat tests: the composer's Harness select and its model popover (UX11-39), whose chip is named by its words.

export const modelChip = (): HTMLElement => screen.getByTitle("Model and reasoning level");

/** The model popover, opened from its chip. */
export function openModels(): HTMLElement {
  if (modelChip().getAttribute("aria-expanded") !== "true") {
    fireEvent.click(modelChip());
  }
  return screen.getByRole("dialog", { name: "Model and reasoning level" });
}

const closeModels = () => fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });

/** Picks the harness, then a model by its name in the popover; a model with levels leaves Effort open, Escape closes it. */
export function pickEngine(harness: string, modelName: string): void {
  pickValue("Harness", harness);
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
