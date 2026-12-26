import React, { useEffect, useState } from "react";
import { BackHandler } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { AccountDetail } from "../../src/screens/account-detail/AccountDetail";
import { useNamedComputer } from "../../src/screens/app-shell/computers";
import { Connectors } from "../../src/screens/connectors/Connectors";
import { InTabs } from "../../src/screens/shared/routeChrome";
import { useLiveApi } from "../../src/screens/trading-shared/useLiveApi";

// Accounts (S-18) and the detail of one account (S-19), two views of one route: `?account=KEY` opens the detail.
export default function ConnectorsRoute() {
  const [selected, setSelected] = useState<string | null>(null);
  const params = useLocalSearchParams<{ account?: string | string[] }>();
  const router = useRouter();
  const api = useLiveApi();
  const computer = useNamedComputer();
  const wanted = Array.isArray(params.account) ? params.account[0] : params.account;

  // A link opens the account of its key (Spec 30 section 14.9): the key is looked up in the PC's accounts, and one the PC
  // does not list leaves the list open. The parameter is cleared once used, so the next link for the same account opens it
  // again.
  useEffect(() => {
    if (!wanted || !api) return;
    let cancelled = false;
    api
      .accounts()
      .then((accounts) => {
        if (cancelled) return;
        if (accounts.some((account) => account.key === wanted)) setSelected(wanted);
        router.setParams({ account: undefined });
      })
      .catch(() => {
        // The list stays open; its own load shows the failure.
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, api]);

  useEffect(() => {
    if (!selected) return;
    const subscription = BackHandler.addEventListener("hardwareBackPress", () => {
      setSelected(null);
      return true;
    });
    return () => subscription.remove();
  }, [selected]);

  return (
    <InTabs>
      {selected ? <AccountDetail api={api} accountKey={selected} computer={computer} onBack={() => setSelected(null)} /> : <Connectors api={api} onOpenAccount={setSelected} />}
    </InTabs>
  );
}
