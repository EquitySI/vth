import React from "react";
import { render, fireEvent } from "@testing-library/react-native";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { Button } from "../Button";
import { Card } from "../Card";
import { Badge } from "../Badge";
import { ErrorState } from "../ErrorState";
import { Loading } from "../Loading";
import { EmptyState } from "../EmptyState";
import { Placeholder } from "../Placeholder";
import { Banner } from "../Banner";
import { MonoText } from "../MonoText";
import { ConfirmDialog } from "../ConfirmDialog";

// Feature screens & cards
import { RunsScreen } from "../../features/runs/RunsScreen";
import { RunDetailScreen } from "../../features/runs/RunDetailScreen";
import { CompareScreen } from "../../features/runs/CompareScreen";
import { LatestRunsCard } from "../../features/runs/LatestRunsCard";
import { AlphasScreen } from "../../features/alphas/AlphasScreen";
import { AlphaDetailScreen } from "../../features/alphas/AlphaDetailScreen";
import { DatasetsScreen } from "../../features/data/DatasetsScreen";
import { DatasetDetailScreen } from "../../features/data/DatasetDetailScreen";
import { PaperScreen } from "../../features/paper/PaperScreen";
import { PaperSummaryCard } from "../../features/paper/PaperSummaryCard";
import { ChatScreen } from "../../features/chat/ChatScreen";
import { SessionScreen } from "../../features/chat/SessionScreen";
import { Scanner } from "../../features/pair/Scanner";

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

  describe("Card", () => {
    it("renders children with surface styling", async () => {
      const { getByText } = await withTheme(
        <Card>
          <Button title="Inside Card" onPress={() => {}} />
        </Card>
      );
      expect(getByText("Inside Card")).toBeTruthy();
    });
  });

  describe("Badge", () => {
    it("renders badge with label, subtitle, and color styles", async () => {
      const { getByText } = await withTheme(
        <Badge
          label="VPN"
          subtitle="Encrypted by your VPN"
          color="green"
        />
      );
      expect(getByText("VPN")).toBeTruthy();
      expect(getByText("Encrypted by your VPN")).toBeTruthy();
    });
  });

  describe("ErrorState", () => {
    it("displays message and problems verbatim with Retry button", async () => {
      const onRetry = jest.fn();
      const { getByText } = await withTheme(
        <ErrorState
          message="Server connection failed"
          problems={["Timeout on socket", "Network unreachable"]}
          onRetry={onRetry}
        />
      );

      expect(getByText("Server connection failed")).toBeTruthy();
      expect(getByText("• Timeout on socket")).toBeTruthy();
      expect(getByText("• Network unreachable")).toBeTruthy();

      fireEvent.press(getByText("Retry"));
      expect(onRetry).toHaveBeenCalledTimes(1);
    });
  });

  describe("Loading", () => {
    it("displays loading spinner and title", async () => {
      const { getByText, getByTestId } = await withTheme(
        <Loading title="Fetching data..." />
      );
      expect(getByText("Fetching data...")).toBeTruthy();
      expect(getByTestId("loading-indicator")).toBeTruthy();
    });
  });

  describe("EmptyState", () => {
    it("renders title and description", async () => {
      const { getByText } = await withTheme(
        <EmptyState title="No items found" description="Try adjusting your filters" />
      );
      expect(getByText("No items found")).toBeTruthy();
      expect(getByText("Try adjusting your filters")).toBeTruthy();
    });
  });

  describe("Placeholder", () => {
    it("renders placeholder card with title", async () => {
      const { getByText } = await withTheme(<Placeholder title="Runs Screen" />);
      expect(getByText("Runs Screen")).toBeTruthy();
      expect(
        getByText("This screen or card will be implemented in a subsequent issue.")
      ).toBeTruthy();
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

  describe("MonoText", () => {
    it("renders monospace text", async () => {
      const { getByText } = await withTheme(
        <MonoText>SELECT * FROM trades;</MonoText>
      );
      expect(getByText("SELECT * FROM trades;")).toBeTruthy();
    });
  });

  describe("Feature Placeholders Rendering", () => {
    const placeholders = [
      { name: "RunsScreen", component: <RunsScreen /> },
      { name: "RunDetailScreen", component: <RunDetailScreen /> },
      { name: "CompareScreen", component: <CompareScreen /> },
      { name: "LatestRunsCard", component: <LatestRunsCard /> },
      { name: "AlphasScreen", component: <AlphasScreen /> },
      { name: "AlphaDetailScreen", component: <AlphaDetailScreen /> },
      { name: "DatasetsScreen", component: <DatasetsScreen /> },
      { name: "DatasetDetailScreen", component: <DatasetDetailScreen /> },
      { name: "PaperScreen", component: <PaperScreen /> },
      { name: "PaperSummaryCard", component: <PaperSummaryCard /> },
      { name: "ChatScreen", component: <ChatScreen /> },
      { name: "SessionScreen", component: <SessionScreen /> },
      { name: "Scanner", component: <Scanner /> },
    ];

    placeholders.forEach(({ name, component }) => {
      it(`renders placeholder for ${name}`, async () => {
        const { getByText } = await withTheme(component);
        expect(
          getByText("This screen or card will be implemented in a subsequent issue.")
        ).toBeTruthy();
      });
    });
  });

  describe("ConfirmDialog", () => {
    it("renders title, message, and triggers onConfirm / onCancel", async () => {
      const onConfirm = jest.fn();
      const onCancel = jest.fn();

      const screen = await withTheme(
        <ConfirmDialog
          visible={true}
          title="Stop Paper Loop"
          message="Are you sure you want to stop the loop?"
          confirmText="Yes, Stop"
          cancelText="No, Keep Running"
          onConfirm={onConfirm}
          onCancel={onCancel}
        />
      );

      expect(screen.getByText("Stop Paper Loop")).toBeTruthy();
      expect(screen.getByText("Are you sure you want to stop the loop?")).toBeTruthy();

      fireEvent.press(screen.getByText("Yes, Stop"));
      expect(onConfirm).toHaveBeenCalledTimes(1);

      fireEvent.press(screen.getByText("No, Keep Running"));
      expect(onCancel).toHaveBeenCalledTimes(1);
    });
  });
});
