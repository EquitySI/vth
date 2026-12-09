import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { ToastStack, type ToastItem } from "./toast";

afterEach(cleanup);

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
  it("draws nothing without a toast", () => {
    const { container } = render(<ToastStack label="New alerts" toasts={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("is a named section with a polite live region, the severity in the title's words", () => {
    render(<ToastStack label="New alerts" toasts={[toast("al_1050"), toast("al_1049", { tone: "warning", icon: "alert", title: "Warning: al_1049" })]} />);
    const section = screen.getByRole("region", { name: "New alerts" });
    expect(within(section).getByRole("status")).toBeInTheDocument();
    expect(within(section).getByText("Critical: al_1050")).toBeInTheDocument();
    expect(within(section).getByText("Warning: al_1049")).toBeInTheDocument();
  });

  it("names Open and Dismiss after the toast they belong to, visible words first", () => {
    const onAction = vi.fn();
    const onDismiss = vi.fn();
    render(<ToastStack label="New alerts" toasts={[toast("al_1050", { onAction, onDismiss })]} />);
    fireEvent.click(screen.getByRole("button", { name: "Open Critical: al_1050" }));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss Critical: al_1050" }));
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });

  it("says and N more under the toasts", () => {
    render(<ToastStack label="New alerts" toasts={[toast("al_1050")]} more="and 1 more" />);
    expect(screen.getByText("and 1 more")).toBeInTheDocument();
  });
});
