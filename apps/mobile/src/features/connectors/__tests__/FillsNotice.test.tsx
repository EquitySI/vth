import React from "react";
import { act, render } from "@testing-library/react-native";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport } from "../../../api/transport";
import type { ConnectorFill } from "../../../api/types";
import { FillsNotice } from "../FillsNotice";
import { FILL } from "./fixtures";

let mockIsFocused = true;
jest.mock("expo-router", () => ({
  useRouter: () => ({ push: jest.fn(), back: jest.fn() }),
  useIsFocused: () => mockIsFocused,
}));

function page(fills: ConnectorFill[], cursor: string | null) {
  return {
    ok: true,
    schema: "vt.connectors.fills.v1",
    data: { key: "fake:main", fills, cursor },
  };
}

describe("FillsNotice (Spec 33 section 5.4, Spec 30 section 6.8)", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    mockIsFocused = true;
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it("polls the fills cursor and raises exactly one banner for one new fill", async () => {
    const run = jest
      .fn()
      .mockResolvedValueOnce(page([], "c1"))
      .mockResolvedValueOnce(page([FILL], "c2"))
      .mockResolvedValueOnce(page([], "c2"));
    const transport = { run, stream: jest.fn() } as unknown as Transport;
    const onFills = jest.fn();

    const { getAllByTestId, getByText, queryByTestId } = await render(
      <ThemeProvider>
        <FillsNotice
          transport={transport}
          accountKey="fake:main"
          onFills={onFills}
        />
      </ThemeProvider>
    );

    await act(async () => {
      await jest.advanceTimersByTimeAsync(0);
    });
    expect(run).toHaveBeenCalledTimes(1);
    expect(run.mock.calls[0][0]).toEqual([
      "connectors",
      "fills",
      "--json",
      "--",
      "fake:main",
    ]);
    expect(queryByTestId("connectors-fill-banner")).toBeNull();

    await act(async () => {
      await jest.advanceTimersByTimeAsync(5000);
    });
    expect(run).toHaveBeenCalledTimes(2);
    expect(run.mock.calls[1][0]).toEqual([
      "connectors",
      "fills",
      "--since",
      "c1",
      "--json",
      "--",
      "fake:main",
    ]);
    expect(getAllByTestId("connectors-fill-banner")).toHaveLength(1);
    expect(
      getByText(/New fill: BUY 0\.5 ETHUSDT @ 2,000\.00/)
    ).toBeTruthy();
    expect(onFills).toHaveBeenLastCalledWith([FILL]);

    // The next page has no new fills: the banner is not raised again.
    await act(async () => {
      await jest.advanceTimersByTimeAsync(5000);
    });
    expect(run).toHaveBeenCalledTimes(3);
    expect(getAllByTestId("connectors-fill-banner")).toHaveLength(1);
  });

  it("walks to the head of the history without bannering old fills", async () => {
    const run = jest
      .fn()
      .mockResolvedValueOnce(page([FILL], "c1"))
      .mockResolvedValueOnce(page([FILL], "c2"))
      .mockResolvedValueOnce(page([], "c2"))
      .mockResolvedValueOnce(page([FILL], "c3"));
    const transport = { run, stream: jest.fn() } as unknown as Transport;

    const { getAllByTestId, queryByTestId } = await render(
      <ThemeProvider>
        <FillsNotice transport={transport} accountKey="fake:main" />
      </ThemeProvider>
    );

    await act(async () => {
      await jest.advanceTimersByTimeAsync(0);
    });
    expect(run).toHaveBeenCalledTimes(3);
    expect(queryByTestId("connectors-fill-banner")).toBeNull();

    await act(async () => {
      await jest.advanceTimersByTimeAsync(5000);
    });
    expect(run).toHaveBeenCalledTimes(4);
    expect(run.mock.calls[3][0]).toEqual([
      "connectors",
      "fills",
      "--since",
      "c2",
      "--json",
      "--",
      "fake:main",
    ]);
    expect(getAllByTestId("connectors-fill-banner")).toHaveLength(1);
  });

  it("does not poll while the screen is blurred", async () => {
    mockIsFocused = false;
    const run = jest.fn();
    const transport = { run, stream: jest.fn() } as unknown as Transport;

    await render(
      <ThemeProvider>
        <FillsNotice transport={transport} accountKey="fake:main" />
      </ThemeProvider>
    );

    await act(async () => {
      await jest.advanceTimersByTimeAsync(30000);
    });

    expect(run).not.toHaveBeenCalled();
  });
});
