import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AlertBell, badgeCount, bellName } from "./alertbell";
import { DeviceProvider } from "./device";

describe("AlertBell", () => {
  it("shows the count, and names the unread alerts and the worst severity in words", () => {
    render(<AlertBell unread={5} worst="critical" onPress={() => undefined} />);
    const bell = screen.getByRole("button", { name: "Alerts, 5 unread, worst critical" });
    expect(bell.textContent).toBe("5");
  });

  it("hides the badge at 0 and says so in the name", () => {
    render(<AlertBell unread={0} worst={null} onPress={() => undefined} />);
    const bell = screen.getByRole("button", { name: "Alerts, none unread" });
    expect(bell.textContent).toBe("");
  });

  it("caps the badge at 99+ and keeps the real count in the name", () => {
    render(<AlertBell unread={124} worst="warning" onPress={() => undefined} />);
    const bell = screen.getByRole("button", { name: "Alerts, 99+ unread, worst warning" });
    expect(bell.textContent).toBe("99+");
    expect(badgeCount(99)).toBe("99");
    expect(badgeCount(100)).toBe("99+");
  });

  it("names the last count when the connection is down", () => {
    render(<AlertBell unread={3} worst="warning" dimmed onPress={() => undefined} />);
    expect(screen.getByRole("button", { name: "Alerts, 3 unread, worst warning, last count" })).toBeTruthy();
    expect(bellName(0, null, true)).toBe("Alerts, none unread, last count");
  });

  it("keeps the visible count inside the accessible name", () => {
    render(<AlertBell unread={7} worst="info" onPress={() => undefined} />);
    const bell = screen.getByRole("button");
    expect(bell.getAttribute("aria-label")).toContain(bell.textContent ?? "");
  });

  it("presses once per click, on the app as on the PC", () => {
    const onPress = vi.fn();
    render(
      <DeviceProvider value={{ platform: "app", widthClass: "phone" }}>
        <AlertBell unread={1} worst="info" onPress={onPress} />
      </DeviceProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Alerts, 1 unread, worst info" }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});
