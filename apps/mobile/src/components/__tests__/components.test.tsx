import React from "react";
import { render, fireEvent } from "@testing-library/react-native";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { Button } from "../Button";
import { Banner } from "../Banner";

// Feature screens & cards

async function withTheme(component: React.ReactElement) {
  return await render(<ThemeProvider>{component}</ThemeProvider>);
}

describe("UI Components (Spec 30 Section 6.2 & 6.12)", () => {
  describe("Button", () => {
    it("renders title and responds to press", async () => {
      const onPress = jest.fn();
      const { getByText } = await withTheme(
        <Button title="Click Me" onPress={onPress} />
      );

      fireEvent.press(getByText("Click Me"));
      expect(onPress).toHaveBeenCalledTimes(1);
    });

    it("has minimum touch target of 44x44 and proper accessibilityLabel", async () => {
      const { getByRole } = await withTheme(
        <Button title="Touch Target" onPress={() => {}} />
      );

      const btn = getByRole("button");
      expect(btn.props.accessibilityLabel).toBe("Touch Target");
      const flatStyle = Object.assign({}, ...[btn.props.style].flat().filter(Boolean));
      expect(flatStyle.minHeight).toBeGreaterThanOrEqual(44);
      expect(flatStyle.minWidth).toBeGreaterThanOrEqual(44);
    });

    it("handles disabled and loading states", async () => {
      const onPress = jest.fn();
      const { getByLabelText } = await withTheme(
        <Button title="Submit" onPress={onPress} loading disabled />
      );

      expect(getByLabelText("Loading")).toBeTruthy();
    });
  });

  describe("Banner", () => {
    it("renders banner message and action button", async () => {
      const onAction = jest.fn();
      const { getByText } = await withTheme(
        <Banner
          message="No network on this phone"
          type="warning"
          actionLabel="Retry"
          onAction={onAction}
        />
      );

      expect(getByText("No network on this phone")).toBeTruthy();
      fireEvent.press(getByText("Retry"));
      expect(onAction).toHaveBeenCalledTimes(1);
    });
  });
});
