import { useEffect, useMemo, useState } from "react";
import { BackHandler } from "react-native";
import type { Transport } from "../../api/transport";
import { useOpenAddress } from "../app-shell/AppShell";
import { APP_PLACES } from "../app-shell/places";
import { BesideList, useBeside } from "../shared/BesideList";
import { OnComputer } from "../shared/OnComputer";
import { useActive } from "../shared/active";
import { AppSchedules } from "./AppSchedules";
import { ScheduleDetail } from "./ScheduleDetail";
import { splitKey } from "./appSchedules";
import { createSchedulesClient } from "./client";

// Schedules over the paired computer. The address says what is open: `/agents/schedules`, one schedule at
// `?schedule=<agent>:<id>`, and New schedule at `?add=1`, for one agent with `&agent=<id>`.

export interface SchedulesAddress {
  schedule?: string | undefined;
  add?: string | undefined;
  agent?: string | undefined;
}

const LIST = APP_PLACES.schedules.address;

export function SchedulesScreen({ address }: { address: SchedulesAddress }) {
  return <OnComputer place="schedules">{(transport) => <SchedulesPlace transport={transport} address={address} />}</OnComputer>;
}

function SchedulesPlace({ transport, address }: { transport: Transport | null; address: SchedulesAddress }) {
  const navigate = useOpenAddress();
  const beside = useBeside();
  // The client of the computer the page was opened on, for as long as the page is there.
  const client = useMemo(() => createSchedulesClient(transport), [transport]);
  const [changes, setChanges] = useState(0);
  const [switched, setSwitched] = useState(0);
  const open = splitKey(address.schedule);
  const current = open ? address.schedule : undefined;
  const { add, agent = "" } = address;
  const adding = useMemo(() => (add === "1" ? { agent } : null), [add, agent]);
  // Android's own Back does what the button in the header does.
  const covers = useActive() && open !== null && !beside;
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
        <AppSchedules
          client={client}
          current={current}
          adding={adding}
          changes={changes}
          onOpen={navigate}
          onAdd={() => navigate(`${LIST}?add=1`)}
          onClose={() => navigate(LIST)}
          onSwitched={(key) => {
            if (key === current) {
              setSwitched((count) => count + 1);
            }
          }}
        />
      }
      detail={
        open ? (
          <ScheduleDetail
            key={current}
            client={client}
            agent={open.agent}
            id={open.id}
            navigate={navigate}
            onBack={beside ? undefined : () => navigate(LIST)}
            switched={switched}
            onChanged={() => setChanges((count) => count + 1)}
          />
        ) : undefined
      }
      hint={{ icon: "calendar", title: "No schedule is open", text: "Tap one to see its runs and its task here." }}
    />
  );
}
