import React from "react";
import { act, cleanup, fireEvent, render, waitFor } from "@testing-library/react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import ConnectorsRoute from "../../../../app/(tabs)/connectors";
import * as providerModule from "../../../connection/provider";
import type { ConnectorAccount } from "../../../api/types";
import { listAccounts } from "../../connectors/api";
import { ACCOUNT } from "../../connectors/__tests__/fixtures";

jest.mock("expo-router", () => ({ useLocalSearchParams: jest.fn(), useRouter: jest.fn() }));
jest.mock("../../../connection/provider", () => ({
  ...jest.requireActual("../../../connection/provider"),
  useConnection: jest.fn(),
}));
jest.mock("../../connectors/api", () => ({
  ...jest.requireActual("../../connectors/api"),
  listAccounts: jest.fn(),
}));
jest.mock("../../connectors/ConnectorsScreen", () => {
  const { Text: T } = jest.requireActual("react-native");
  return { ConnectorsScreen: () => <T testID="connectors-list-stub">list</T> };
});
jest.mock("../../connectors/AccountDetail", () => {
  const { Text: T, TouchableOpacity: Touch } = jest.requireActual("react-native");
  return {
    AccountDetail: ({ account, onBack }: { account: { key: string }; onBack: () => void }) => (
      <Touch testID="account-detail-stub" onPress={onBack}>
        <T>{account.key}</T>
      </Touch>
    ),
  };
});

const OTHER: ConnectorAccount = { ...ACCOUNT, key: "binance:main", connector: "binance" };
const setParams = jest.fn();
const transport = { run: jest.fn(), stream: jest.fn() };

function route(account?: string | string[]) {
  (useLocalSearchParams as jest.Mock).mockReturnValue(account === undefined ? {} : { account });
}

describe("the connectors route opens the account named by the `account` parameter (Spec 30 section 14.9)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useRouter as jest.Mock).mockReturnValue({ setParams });
    (providerModule.useConnection as jest.Mock).mockReturnValue({ transport, state: "connected" });
    (listAccounts as jest.Mock).mockResolvedValue([ACCOUNT, OTHER]);
  });
  afterEach(async () => {
    await cleanup();
  });

  it("shows the list when there is no parameter, and asks the PC for nothing", async () => {
    route();
    const { getByTestId, queryByTestId } = await render(<ConnectorsRoute />);
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
    expect(queryByTestId("account-detail-stub")).toBeNull();
    expect(listAccounts).not.toHaveBeenCalled();
  });

  it("finds the key in listAccounts and opens its account pane", async () => {
    route("binance:main");
    const { findByTestId, queryByTestId } = await render(<ConnectorsRoute />);
    const detail = await findByTestId("account-detail-stub");
    expect(detail).toHaveTextContent("binance:main");
    expect(queryByTestId("connectors-list-stub")).toBeNull();
    expect(listAccounts).toHaveBeenCalledWith(transport);
  });

  it("leaves the list open for a key the PC does not list", async () => {
    route("nobody:here");
    const { getByTestId, queryByTestId } = await render(<ConnectorsRoute />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());
    await act(async () => {});
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
    expect(queryByTestId("account-detail-stub")).toBeNull();
  });

  it("leaves the list open when the accounts cannot be read", async () => {
    (listAccounts as jest.Mock).mockRejectedValue(new Error("down"));
    route("binance:main");
    const { getByTestId } = await render(<ConnectorsRoute />);
    await waitFor(() => expect(listAccounts).toHaveBeenCalled());
    await act(async () => {});
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
  });

  it("clears the parameter once it has been used, so the same alert opens it again", async () => {
    route("fake:main");
    const { findByTestId } = await render(<ConnectorsRoute />);
    await findByTestId("account-detail-stub");
    expect(setParams).toHaveBeenCalledWith({ account: undefined });
  });

  it("goes back from the pane to the list", async () => {
    route("fake:main");
    const { findByTestId, getByTestId, queryByTestId } = await render(<ConnectorsRoute />);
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

  it("does not ask without a transport", async () => {
    (providerModule.useConnection as jest.Mock).mockReturnValue({ transport: null, state: "unpaired" });
    route("fake:main");
    const { getByTestId } = await render(<ConnectorsRoute />);
    await act(async () => {});
    expect(listAccounts).not.toHaveBeenCalled();
    expect(getByTestId("connectors-list-stub")).toBeTruthy();
  });
});
