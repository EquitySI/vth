import { fireEvent, screen, within } from "@testing-library/react-native";

type ReactTestInstance = ReturnType<typeof screen.getByRole>;

// For tests: a Select is a button that opens a list of options in a sheet.

/** The control of a Select by its label. */
export function selectControl(label: string): ReactTestInstance {
  const found = screen.getAllByRole("combobox", { name: label })[0];
  if (!found) {
    throw new Error(`no Select is labelled ${label}`);
  }
  return found;
}

/** Opens a Select and returns the names of its options, in order. */
export async function openOptions(label: string): Promise<string[]> {
  if (screen.queryAllByRole("combobox", { name: label, expanded: true }).length === 0) {
    await fireEvent.press(selectControl(label));
  }
  return screen.getAllByRole("option").map((option) => String(option.props["aria-label"] ?? option.props.accessibilityLabel ?? ""));
}

/** Opens a Select and picks the option with this label. */
export async function pickValue(label: string, option: string): Promise<void> {
  await openOptions(label);
  const entry = screen.getAllByRole("option").find((candidate) => within(candidate).queryByText(option) !== null);
  if (!entry) {
    throw new Error(`${label} has no option ${option}`);
  }
  await fireEvent.press(entry);
}
