import { fireEvent, screen, within } from "@testing-library/react";

// For tests: a Select is a button that opens a list, not a browser select.

/** The control of a Select by its label, within a dialog when given. */
export function selectControl(label: string, scope?: HTMLElement): HTMLElement {
  // The open list carries the same label, so take the button.
  const found = (scope ? within(scope) : screen).getAllByLabelText(label).find((entry) => entry.tagName === "BUTTON");
  if (!found) {
    throw new Error(`no Select is labelled ${label}`);
  }
  return found;
}

/** Opens a Select and returns its options. */
export function openOptions(label: string, scope?: HTMLElement): HTMLElement[] {
  const control = selectControl(label, scope);
  if (control.getAttribute("aria-expanded") !== "true") {
    fireEvent.click(control);
  }
  const list = document.getElementById(control.getAttribute("aria-controls") ?? "");
  return list ? within(list).getAllByRole("option") : [];
}

/** Opens a Select and picks the option with this value. */
export function pickValue(label: string, value: string, scope?: HTMLElement): void {
  const option = openOptions(label, scope).find((entry) => entry.getAttribute("data-value") === value);
  if (!option) {
    throw new Error(`${label} has no option ${value}`);
  }
  fireEvent.click(option);
}
