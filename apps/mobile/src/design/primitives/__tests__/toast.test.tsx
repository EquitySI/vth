import { fireEvent, screen, within } from "@testing-library/react-native";
import { ToastStack, type ToastItem } from "../toast";
import { MODES, renderIn } from "./harness";

const toast = (id: string, extra: Partial<ToastItem> = {}): ToastItem => ({
  id,
  tone: "danger",
  icon: "halt",
  title: `Critical: ${id}`,
  text: "The paper loop ended on an error.",
  actionLabel: "Open",
  onAction: () => undefined,
  onDismiss: () => undefined,
  ...extra,
});

describe("ToastStack", () => {
  it("draws nothing without a toast", async () => {
    const view = await renderIn(<ToastStack label="New alerts" toasts={[]} />);
    expect(screen.queryByLabelText("New alerts")).toBeNull();
    expect(view.toJSON()).toBeNull();
  });

  it.each(MODES)("is a named live region in the %s theme, the severity in the title's words", async (mode) => {
    await renderIn(<ToastStack label="New alerts" toasts={[toast("al_1050"), toast("al_1049", { tone: "warning", icon: "alert", title: "Warning: al_1049" })]} />, mode);
    const region = screen.getByLabelText("New alerts");
    expect(region.props.accessibilityLiveRegion).toBe("polite");
    expect(within(region).getByText("Critical: al_1050")).toBeTruthy();
    expect(within(region).getByText("Warning: al_1049")).toBeTruthy();
  });

  it("names Open and Dismiss after the toast they belong to, visible words first", async () => {
    const onAction = jest.fn();
    const onDismiss = jest.fn();
    await renderIn(<ToastStack label="New alerts" toasts={[toast("al_1050", { onAction, onDismiss })]} />);
    await fireEvent.press(screen.getByRole("button", { name: "Open Critical: al_1050" }));
    await fireEvent.press(screen.getByRole("button", { name: "Dismiss Critical: al_1050" }));
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("says and N more under the toasts", async () => {
    await renderIn(<ToastStack label="New alerts" toasts={[toast("al_1050")]} more="and 1 more" />);
    expect(screen.getByText("and 1 more")).toBeTruthy();
  });
});
