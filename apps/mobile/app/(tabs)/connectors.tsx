import React, { useEffect, useState } from "react";
import { BackHandler } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import type { ConnectorAccount } from "../../src/api/types";
import { useConnection } from "../../src/connection/provider";
import { AccountDetail } from "../../src/features/connectors/AccountDetail";
import { ConnectorsScreen } from "../../src/features/connectors/ConnectorsScreen";
import { listAccounts } from "../../src/features/connectors/api";

export default function ConnectorsRoute() {
  const [selected, setSelected] = useState<ConnectorAccount | null>(null);
  const params = useLocalSearchParams<{ account?: string | string[] }>();
  const router = useRouter();
  const { transport } = useConnection();
  const wanted = Array.isArray(params.account) ? params.account[0] : params.account;

  // An alert's link opens the account pane of its key (Spec 30 section 14.9): the key is looked up
  // in the PC's accounts, and one the PC does not list leaves the list open. The parameter is
  // cleared once used, so the next alert for the same account opens it again.
  useEffect(() => {
    if (!wanted || !transport) return;
    let cancelled = false;
    listAccounts(transport)
      .then((accounts) => {
        if (cancelled) return;
        const found = accounts.find((account) => account.key === wanted);
        if (found) setSelected(found);
        router.setParams({ account: undefined });
      })
      .catch(() => {
        // The list stays open; its own load shows the failure.
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, transport]);

  useEffect(() => {
    if (!selected) return;
    const subscription = BackHandler.addEventListener(
      "hardwareBackPress",
      () => {
        setSelected(null);
        return true;
      }
    );
    return () => {
      subscription.remove();
    };
  }, [selected]);

  if (selected) {
    return (
      <AccountDetail account={selected} onBack={() => setSelected(null)} />
    );
  }
  return <ConnectorsScreen onOpenAccount={setSelected} />;
}
