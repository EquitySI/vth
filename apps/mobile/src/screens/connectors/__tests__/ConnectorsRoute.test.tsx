import React from "react";
import { act, cleanup, fireEvent, render, waitFor } from "@testing-library/react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import ConnectorsRoute from "../../../../app/(tabs)/connectors";
import { useLiveApi } from "../../trading-shared/useLiveApi";

jest.mock("expo-router", () => ({ useLocalSearchParams: jest.fn(), useRouter: jest.fn(), Stack: { Screen: () => null } }));
jest.mock("../../trading-shared/useLiveApi", () => ({ useLiveApi: jest.fn() }));
jest.mock("../../app-shell/computers", () => ({ useNamedComputer: () => null }));
jest.mock("../Connectors", () => {
  const { Text: T, TouchableOpacity: Touch } = jest.requireActual("react-native");
  return {
    Connectors: ({ onOpenAccount }: { onOpenAccount: (key: string) => void }) => (
      <Touch testID="connectors-list-stub" onPress={() => onOpenAccount("fake:main")}>
        <T>list</T>
      </Touch>
    ),
  };
});
jest.mock("../../account-detail/AccountDetail", () => {
  const { Text: T, TouchableOpacity: Touch } = jest.requireActual("react-native");
  return {
    AccountDetail: ({ accountKey, onBack }: { accountKey: string; onBack: () => void }) => (
      <Touch testID="account-detail-stub" onPress={onBack}>
        <T>{accountKey}</T>
      </Touch>
    ),
  };
});

// The connectors route opens the account named by the `account` parameter (Spec 30 section 14.9).

const setParams = jest.fn();
const accounts = jest.fn();

function route(account?: string | string[]) {
  (useLocalSearchParams as jest.Mock).mockReturnValue(account === undefined ? {} : { account });
}

beforeEach(() => {
  jest.clearAllMocks();
  (useRouter as jest.Mock).mockReturnValue({ setParams });
  (useLiveApi as jest.Mock).mockReturnValue({ accounts });
  accounts.mockResolvedValue([{ key: "fake:main" }, { key: "binance:main" }]);
});
afterEach(async () => {
  await cleanup();
});

describe("the connectors route", () => {
  it("shows the list when there is no parameter, and asks the PC for nothing", async () => {
    route();
    const { getByTestId, queryByTestId } = await render(<ConnectorsRoute />);
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
    expect(queryByTestId("account-detail-stub")).toBeNull();
    expect(accounts).not.toHaveBeenCalled();
  });

  it("finds the key in the PC's accounts and opens its account", async () => {
    route("binance:main");
    const { findByTestId, queryByTestId } = await render(<ConnectorsRoute />);
    expect(await findByTestId("account-detail-stub")).toHaveTextContent("binance:main");
    expect(queryByTestId("connectors-list-stub")).toBeNull();
  });

  it("leaves the list open for a key the PC does not list", async () => {
    route("nobody:here");
    const { getByTestId, queryByTestId } = await render(<ConnectorsRoute />);
    await waitFor(() => expect(accounts).toHaveBeenCalled());
    await act(async () => {});
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
    expect(queryByTestId("account-detail-stub")).toBeNull();
  });

  it("leaves the list open when the accounts cannot be read", async () => {
    accounts.mockRejectedValue(new Error("down"));
    route("binance:main");
    const { getByTestId } = await render(<ConnectorsRoute />);
    await waitFor(() => expect(accounts).toHaveBeenCalled());
    await act(async () => {});
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
  });

  it("clears the parameter once it has been used, so the same alert opens it again", async () => {
    route("fake:main");
    const { findByTestId } = await render(<ConnectorsRoute />);
    await findByTestId("account-detail-stub");
    expect(setParams).toHaveBeenCalledWith({ account: undefined });
  });

  it("opens an account chosen from the list, and goes back from it to the list", async () => {
    route();
    const { findByTestId, getByTestId, queryByTestId } = await render(<ConnectorsRoute />);
    await fireEvent.press(getByTestId("connectors-list-stub"));
    await fireEvent.press(await findByTestId("account-detail-stub"));
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
    expect(queryByTestId("account-detail-stub")).toBeNull();
  });

  it("takes the first value when the parameter comes as a list", async () => {
    route(["fake:main", "binance:main"]);
    const { findByTestId } = await render(<ConnectorsRoute />);
    expect(await findByTestId("account-detail-stub")).toHaveTextContent("fake:main");
  });

  it("opens the next account when a new alert changes the parameter", async () => {
    route("fake:main");
    const view = await render(<ConnectorsRoute />);
    expect(await view.findByTestId("account-detail-stub")).toHaveTextContent("fake:main");
    route("binance:main");
    await view.rerender(<ConnectorsRoute />);
    await waitFor(() => expect(view.getByTestId("account-detail-stub")).toHaveTextContent("binance:main"));
  });

  it("does not ask without a PC", async () => {
    (useLiveApi as jest.Mock).mockReturnValue(null);
    route("fake:main");
    const { getByTestId } = await render(<ConnectorsRoute />);
    await act(async () => {});
    expect(accounts).not.toHaveBeenCalled();
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
  });
});
