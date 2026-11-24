import React, { useEffect, useState } from "react";
import { BackHandler } from "react-native";
import type { ConnectorAccount } from "../../src/api/types";
import { AccountDetail } from "../../src/features/connectors/AccountDetail";
import { ConnectorsScreen } from "../../src/features/connectors/ConnectorsScreen";

export default function ConnectorsRoute() {
  const [selected, setSelected] = useState<ConnectorAccount | null>(null);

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
