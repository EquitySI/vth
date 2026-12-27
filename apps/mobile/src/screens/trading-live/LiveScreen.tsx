import { useEffect, useMemo, useState } from "react";
import { BackHandler } from "react-native";
import { createLiveApi } from "../../api/live";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import { AccountDetail } from "../account-detail/AccountDetail";
import { useOpenAddress } from "../app-shell/AppShell";
import { useNamedComputer } from "../app-shell/computers";
import { APP_PLACES, accountAddress } from "../app-shell/places";
import { BesideList, useBeside } from "../shared/BesideList";
import { OnComputer } from "../shared/OnComputer";
import { useActive } from "../shared/active";
import { TradingLive } from "./TradingLive";

// Live over the paired computer: the accounts, and the open one (`/live?account=<key>`) over the list on a phone and beside
// it on a tablet on its side. The only trading action is Halt; what one side halts, the other reads again.

const LIST = APP_PLACES.live.address;

export function LiveScreen({ account }: { account?: string | undefined }) {
  return <OnComputer place="live">{(transport) => <LivePlace transport={transport} account={account} />}</OnComputer>;
}

function LivePlace({ transport, account }: { transport: Transport | null; account: string | undefined }) {
  const navigate = useOpenAddress();
  const beside = useBeside();
  const deviceName = useConnection().pairing?.deviceName ?? "";
  // The halt goes to the computer the page was opened on, for as long as the page is there.
  const api = useMemo(() => (transport ? createLiveApi(transport, deviceName) : null), [transport, deviceName]);
  const computer = useNamedComputer();
  const [halts, setHalts] = useState({ inList: 0, inAccount: 0 });
  // Android's own Back does what the button in the header does.
  const covers = useActive() && account !== undefined && !beside;
  useEffect(() => {
    if (!covers) {
      return undefined;
    }
    const pressed = BackHandler.addEventListener("hardwareBackPress", () => {
      navigate(LIST);
      return true;
    });
    return () => pressed.remove();
  }, [covers, navigate]);

  return (
    <BesideList
      list={
        <TradingLive
          api={api}
          computer={computer}
          current={account}
          halts={halts.inAccount}
          onOpen={(key) => navigate(accountAddress(key))}
          onHalted={() => setHalts((now) => ({ ...now, inList: now.inList + 1 }))}
        />
      }
      detail={
        account === undefined ? undefined : (
          <AccountDetail
            key={account}
            api={api}
            accountKey={account}
            computer={computer}
            halts={halts.inList}
            onBack={beside ? undefined : () => navigate(LIST)}
            onHalted={() => setHalts((now) => ({ ...now, inAccount: now.inAccount + 1 }))}
          />
        )
      }
      hint={{ icon: "zap", title: "No account is open", text: "Tap one to see its orders, its positions and its health here." }}
    />
  );
}
