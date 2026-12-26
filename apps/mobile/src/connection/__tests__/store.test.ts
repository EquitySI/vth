import * as SecureStore from "expo-secure-store";
import { ConnectionStore, LIST_KEY, STORAGE_KEY, entryKey } from "../store";
import { pairingWith, secureItems } from "./pcs";

jest.mock("expo-secure-store");

// The store over the device's own secure store (Spec 30 section 6.5). Its rules are in store.rules.test.ts.

const PAIRING = pairingWith("workstation", "192.168.1.10", "secret-token-xyz-123");
const ONLY_HERE = expect.objectContaining({ keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY });

describe("the store of the pairings", () => {
  it("keeps every item for this device alone, readable after the first unlock", async () => {
    const items = secureItems();
    const store = new ConnectionStore();
    expect((await store.open()).computers).toEqual([]);
    await store.add(PAIRING);
    await store.forget(PAIRING.deviceId);
    for (const call of [SecureStore.getItemAsync, SecureStore.setItemAsync, SecureStore.deleteItemAsync] as jest.Mock[]) {
      expect(call).toHaveBeenCalled();
      for (const args of call.mock.calls) {
        expect(args.at(-1)).toEqual(ONLY_HERE);
      }
    }
    expect(Object.keys(items)).toEqual([LIST_KEY]);
  });

  it("moves the one pairing of the app before it knew several computers", async () => {
    const items = secureItems({ [STORAGE_KEY]: JSON.stringify(PAIRING) });
    const kept = await new ConnectionStore().open();
    expect(kept.computers.map((computer) => computer.pairing)).toEqual([PAIRING]);
    expect(Object.keys(items).sort()).toEqual([entryKey(0), LIST_KEY].sort());
  });

  it("names no token in a failure", async () => {
    secureItems();
    const store = new ConnectionStore();
    await store.open();
    (SecureStore.setItemAsync as jest.Mock).mockRejectedValue(new Error(`Keychain refused ${PAIRING.token}`));
    const failure = await store.add(PAIRING).catch((error: unknown) => error);
    expect(failure).toMatchObject({ kind: "SERVER", message: "secure storage failed" });
    expect(JSON.stringify(failure)).not.toContain(PAIRING.token);
  });
});
