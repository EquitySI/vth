import { fireEvent, screen } from "@testing-library/react-native";
import { AlertBell, badgeCount, bellName } from "../alertbell";
import { DeviceProvider } from "../device";
import { MODES, renderIn } from "./harness";

describe("AlertBell", () => {
  it("shows the count, and names the unread alerts and the worst severity in words", async () => {
    await renderIn(<AlertBell unread={5} worst="critical" onPress={() => undefined} />);
    expect(screen.getByRole("button", { name: "Alerts, 5 unread, worst critical" })).toBeTruthy();
    expect(screen.getByText("5", { includeHiddenElements: true })).toBeTruthy();
  });

  it("hides the badge at 0 and says so in the name", async () => {
    await renderIn(<AlertBell unread={0} worst={null} onPress={() => undefined} />);
    expect(screen.getByRole("button", { name: "Alerts, none unread" })).toBeTruthy();
    expect(screen.queryByText("0", { includeHiddenElements: true })).toBeNull();
  });

  it("caps the badge at 99+ and keeps the real count in the name", async () => {
    await renderIn(<AlertBell unread={124} worst="warning" onPress={() => undefined} />);
    expect(screen.getByRole("button", { name: "Alerts, 99+ unread, worst warning" })).toBeTruthy();
    expect(screen.getByText("99+", { includeHiddenElements: true })).toBeTruthy();
    expect(badgeCount(99)).toBe("99");
    expect(badgeCount(100)).toBe("99+");
  });

  it("names the last count when the connection is down", async () => {
    await renderIn(<AlertBell unread={3} worst="warning" dimmed onPress={() => undefined} />);
    expect(screen.getByRole("button", { name: "Alerts, 3 unread, worst warning, last count" })).toBeTruthy();
    expect(bellName(0, null, true)).toBe("Alerts, none unread, last count");
  });

  it.each(MODES)("draws every severity in the %s theme", async (mode) => {
    await renderIn(
      <>
        <AlertBell unread={1} worst="critical" onPress={() => undefined} />
        <AlertBell unread={2} worst="warning" onPress={() => undefined} round />
        <AlertBell unread={3} worst="info" onPress={() => undefined} inline />
      </>,
      mode,
    );
    expect(screen.getAllByRole("button")).toHaveLength(3);
  });

  it("presses once per press", async () => {
    const onPress = jest.fn();
    await renderIn(
      <DeviceProvider value={{ platform: "app", widthClass: "phone" }}>
        <AlertBell unread={1} worst="info" onPress={onPress} />
      </DeviceProvider>,
    );
    await fireEvent.press(screen.getByRole("button", { name: "Alerts, 1 unread, worst info" }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});
