import React from "react";
import { act, fireEvent, render, waitFor } from "@testing-library/react-native";
import type { ConnectorAccount } from "../../../api/types";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { ConnectionProvider } from "../../../connection/provider";
import { connectionStore } from "../../../connection/store";
import * as pairingApi from "../../../api/pairing";
import { AccountDetail } from "../AccountDetail";
import {
  ACCOUNT,
  ACCOUNT_HALTED,
  ACCOUNT_SIGNED_OUT,
  FILLS_BASELINE,
  ORDERS,
  PAIRING,
  SNAPSHOT,
  commandFailure,
  forbiddenResponse,
  haltAnswer,
  okResponse,
} from "./fixtures";

jest.mock("../../../connection/store");
jest.mock("../../../api/pairing");

jest.mock("expo-router", () => ({
  useRouter: () => ({ push: jest.fn(), back: jest.fn() }),
  useIsFocused: () => true,
}));

type Reply = Record<string, unknown> | Promise<Record<string, unknown>>;

const REFUSED_WRITES = /^(resume|enable|disable|add|auth|remove|submit|cancel)$/;

describe("AccountDetail: halt from the phone (Spec 30 section 13.2, D-111)", () => {
  let requests: string[][];
  let haltReply: (account: ConnectorAccount, args: string[]) => Reply;
  let snapshotReply: () => Reply;
  let mockFetch: jest.Mock;

  const haltCalls = () => requests.filter((args) => args[0] === "connectors" && args[1] === "halt");

  beforeEach(() => {
    jest.clearAllMocks();
    requests = [];
    snapshotReply = () => okResponse(SNAPSHOT);
    haltReply = (account, args) => okResponse(haltAnswer(account, args[3]));
    (connectionStore.load as jest.Mock).mockResolvedValue(PAIRING);
    (pairingApi.me as jest.Mock).mockResolvedValue({
      device_id: "d_test",
      name: "Phone",
      platform: "android",
      scope: "mobile",
      created: "2026-11-22T00:00:00Z",
      last_seen: "2026-11-22T00:00:00Z",
      server: { name: "workstation", version: "0.1.0", home_label: "trading" },
    });
  });

  const renderDetail = async (account: ConnectorAccount = ACCOUNT) => {
    mockFetch = jest.fn().mockImplementation((_url, opts) => {
      const args: string[] = (opts?.body ? JSON.parse(opts.body) : {}).argv || [];
      requests.push(args);
      if (args[1] === "halt") return Promise.resolve(haltReply(account, args));
      if (args[1] === "account") return Promise.resolve(snapshotReply());
      if (args[1] === "orders") return Promise.resolve(okResponse(ORDERS));
      if (args[1] === "fills") return Promise.resolve(okResponse(FILLS_BASELINE));
      return Promise.resolve(okResponse({}));
    });
    return render(
      <ThemeProvider>
        <ConnectionProvider fetchFn={mockFetch as unknown as typeof fetch}>
          <AccountDetail account={account} onBack={jest.fn()} />
        </ConnectionProvider>
      </ThemeProvider>
    );
  };

  const loaded = async (account: ConnectorAccount = ACCOUNT) => {
    const view = await renderDetail(account);
    await waitFor(() => expect(view.getByTestId("account-detail")).toBeTruthy());
    return view;
  };

  it("shows Halt on an account that is not halted, and the sheet asks first", async () => {
    const { getByTestId, getByText, queryByTestId } = await loaded();

    expect(getByTestId("halt-button")).toBeTruthy();
    expect(queryByTestId("halt-sheet")).toBeNull();

    await fireEvent.press(getByTestId("halt-button"));

    expect(getByTestId("halt-sheet")).toBeTruthy();
    expect(getByText("Halt fake:main?")).toBeTruthy();
    expect(getByText("New orders stop until someone resumes it on the PC.")).toBeTruthy();
    expect(haltCalls()).toEqual([]);
  });

  it("sends nothing when the question is cancelled", async () => {
    const { getByTestId, queryByTestId } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-cancel"));

    expect(queryByTestId("halt-sheet")).toBeNull();
    expect(haltCalls()).toEqual([]);
    expect(getByTestId("halt-button")).toBeTruthy();
  });

  it("sends one call for one confirmation, with the device's name in --reason, and shows the halted badge", async () => {
    const { getByTestId, queryByTestId, getByText } = await loaded();
    expect(getByTestId("account-status")).toHaveTextContent("Authenticated");

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));

    await waitFor(() => expect(getByTestId("account-status")).toHaveTextContent("Halted"));
    expect(haltCalls()).toEqual([
      ["connectors", "halt", "--reason", "halted from Phone", "--", "fake:main"],
    ]);
    expect(queryByTestId("halt-sheet")).toBeNull();
    expect(queryByTestId("halt-button")).toBeNull();
    expect(getByText(/open Accounts at the PC, choose fake:main and press Resume/)).toBeTruthy();
  });

  it("names the paired device in the reason, whatever its name", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue({
      ...PAIRING,
      deviceName: "Kim's iPad",
    });
    const { getByTestId } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));

    await waitFor(() => expect(haltCalls()).toHaveLength(1));
    expect(haltCalls()[0]).toEqual([
      "connectors",
      "halt",
      "--reason",
      "halted from Kim's iPad",
      "--",
      "fake:main",
    ]);
  });

  it("shows Halting... and sends nothing for a second press while the first is on its way", async () => {
    let answer!: (reply: Record<string, unknown>) => void;
    haltReply = () =>
      new Promise((resolve) => {
        answer = resolve;
      });
    const { getByTestId, getAllByText, queryByTestId } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));

    expect(getAllByText("Halting...").length).toBeGreaterThanOrEqual(1);
    // The page's own button is busy too, and the sheet cannot be dismissed.
    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-cancel"));
    expect(getByTestId("halt-sheet")).toBeTruthy();
    expect(haltCalls()).toHaveLength(1);

    await act(async () => {
      answer(okResponse(haltAnswer(ACCOUNT, "halted from Phone")));
    });
    await waitFor(() => expect(getByTestId("account-status")).toHaveTextContent("Halted"));
    expect(queryByTestId("halt-sheet")).toBeNull();
    expect(haltCalls()).toHaveLength(1);
  });

  it("sends one call even when two presses land before the screen draws again", async () => {
    haltReply = () => new Promise(() => undefined);
    const { getByTestId } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    const confirm = getByTestId("halt-sheet-confirm");
    await act(async () => {
      fireEvent.press(confirm);
      fireEvent.press(confirm);
    });

    expect(haltCalls()).toHaveLength(1);
  });

  it("keeps the status and shows the CLI's message when the halt fails", async () => {
    haltReply = () =>
      commandFailure("CONNECTOR_BUSY", "the account file is locked", ["wait and try again"]);
    const { getByTestId, getByText, queryByTestId } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));

    await waitFor(() => expect(getByText("fake:main was not halted")).toBeTruthy());
    expect(getByText("the account file is locked")).toBeTruthy();
    expect(getByText("Code: CONNECTOR_BUSY")).toBeTruthy();
    expect(getByText("wait and try again")).toBeTruthy();
    expect(getByTestId("account-status")).toHaveTextContent("Authenticated");
    expect(getByTestId("halt-button")).toBeTruthy();
    expect(queryByTestId("account-detail-error")).toBeNull();
    expect(haltCalls()).toHaveLength(1);
  });

  it("sends one more call on Try again, and no more than that", async () => {
    let fail = true;
    haltReply = (account, args) =>
      fail ? commandFailure("INTERNAL", "disk full") : okResponse(haltAnswer(account, args[3]));
    const { getByTestId, getByText, queryByTestId } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    await waitFor(() => expect(getByText("disk full")).toBeTruthy());

    fail = false;
    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    await waitFor(() => expect(getByTestId("account-status")).toHaveTextContent("Halted"));
    expect(haltCalls()).toHaveLength(2);
    expect(queryByTestId("halt-sheet")).toBeNull();
  });

  it("keeps the status when the PC cannot be reached", async () => {
    const view = await loaded();
    haltReply = () => {
      throw new Error("Network request failed");
    };

    await fireEvent.press(view.getByTestId("halt-button"));
    await fireEvent.press(view.getByTestId("halt-sheet-confirm"));

    await waitFor(() => expect(view.getByText("fake:main was not halted")).toBeTruthy());
    expect(view.getByText("Network request failed")).toBeTruthy();
    expect(view.getByTestId("account-status")).toHaveTextContent("Authenticated");
  });

  it("shows FORBIDDEN_COMMAND as the scope reports it when the PC still refuses halt", async () => {
    haltReply = () => forbiddenResponse("connectors halt");
    const { getByTestId, getByText } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));

    await waitFor(() => expect(getByText("FORBIDDEN_COMMAND")).toBeTruthy());
    expect(getByText("fake:main was not halted")).toBeTruthy();
    expect(getByTestId("account-status")).toHaveTextContent("Authenticated");
  });

  it("does not call the account halted when the PC's answer does not say so", async () => {
    haltReply = () => okResponse({ ...haltAnswer(ACCOUNT, "x"), account: ACCOUNT });
    const { getByTestId, getByText } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));

    await waitFor(() => expect(getByText("fake:main was not halted")).toBeTruthy());
    expect(getByTestId("account-status")).toHaveTextContent("Authenticated");
    expect(getByTestId("halt-button")).toBeTruthy();
  });

  it("has no Halt button on an account whose halted is true, and no resume button", async () => {
    const { getByTestId, queryByTestId, queryByText } = await loaded(ACCOUNT_HALTED);

    expect(getByTestId("account-status")).toHaveTextContent("Halted");
    expect(queryByTestId("halt-button")).toBeNull();
    expect(queryByTestId("halt-sheet")).toBeNull();
    expect(queryByText(/^Resume$/)).toBeNull();
    expect(getByTestId("account-halted-note")).toBeTruthy();
  });

  it("has Halt on an account that is not signed in", async () => {
    const { getByTestId } = await loaded(ACCOUNT_SIGNED_OUT);

    expect(getByTestId("account-status")).toHaveTextContent("Not authenticated");
    expect(getByTestId("halt-button")).toBeTruthy();
  });

  it("has Halt while the account loads", async () => {
    snapshotReply = () => new Promise(() => undefined);
    const loading = await renderDetail();
    await waitFor(() => expect(loading.getByTestId("account-detail-loading")).toBeTruthy());
    expect(loading.getByTestId("halt-button")).toBeTruthy();
  });

  it("has Halt when the account's read fails, and halts from there", async () => {
    snapshotReply = () => commandFailure("CONNECTOR_AUTH", "sign in at the PC");
    const failed = await renderDetail();
    await waitFor(() => expect(failed.getByTestId("account-detail-error")).toBeTruthy());
    expect(failed.getByTestId("halt-button")).toBeTruthy();

    await fireEvent.press(failed.getByTestId("halt-button"));
    await fireEvent.press(failed.getByTestId("halt-sheet-confirm"));
    await waitFor(() => expect(failed.getByTestId("account-status")).toHaveTextContent("Halted"));
    expect(haltCalls()).toHaveLength(1);
  });

  it("does not send when the phone is not paired, and says so", async () => {
    (connectionStore.load as jest.Mock).mockResolvedValue(null);
    const view = await renderDetail();
    await waitFor(() => expect(connectionStore.load).toHaveBeenCalled());

    await fireEvent.press(view.getByTestId("halt-button"));
    await fireEvent.press(view.getByTestId("halt-sheet-confirm"));

    await waitFor(() => expect(view.getByText("fake:main was not halted")).toBeTruthy());
    expect(view.getByText("This phone is not paired with the PC")).toBeTruthy();
    expect(requests).toEqual([]);
  });

  it("sends no resume, enable, disable, submit or cancel, and shows no button for one", async () => {
    const { getByTestId, getAllByRole } = await loaded();

    await fireEvent.press(getByTestId("halt-button"));
    await fireEvent.press(getByTestId("halt-sheet-confirm"));
    await waitFor(() => expect(getByTestId("account-status")).toHaveTextContent("Halted"));

    expect(requests.filter((args) => args[0] === "connectors" && REFUSED_WRITES.test(args[1]))).toEqual([]);
    const names = getAllByRole("button").map((button) => button.props.accessibilityLabel as string);
    expect(names.filter((name) => /resume|enable|disable|submit/i.test(name))).toEqual([]);
  });
});
