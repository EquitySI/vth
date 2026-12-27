import { useRef, useState } from "react";
import { useConnection } from "../../connection/provider";
import type { Computer } from "../../design/contract/computers";
import { COMPUTERS_ADDRESS, PAIR_ADDRESS, computerAddress, computerOf, useComputers } from "../app-shell/computers";
import { BesideList, useBeside } from "../shared/BesideList";
import { ComputerGone, ComputerPage, type ComputerAsk } from "./ComputerPage";
import { ComputersList } from "./ComputersList";
import { PairSheet } from "./PairSheet";

// The paired computers (`/computers`), one of them (`/computers/<id>`) and pairing one more (`?pair=1`). A landscape tablet has
// the page of the one the app is on beside the list until another is chosen.

export interface ComputersScreenProps {
  /** The one the address names. */
  id?: string | undefined;
  pairing?: boolean | undefined;
  /** The pairing link that opened the sheet. */
  link?: string | undefined;
  navigate: (address: string, how?: { replace?: boolean | undefined }) => void;
}

const messageOf = (error: unknown): string => (error instanceof Error && error.message ? error.message : "Try again.");

interface OneComputerProps {
  computer: Computer;
  /** The app is on it. */
  current: boolean;
  /** It is being tried. */
  trying: boolean;
  navigate: ComputersScreenProps["navigate"];
}

/** The page of one computer at work. Its question is its own: opening another computer drops it. */
function OneComputer({ computer, current, trying, navigate }: OneComputerProps) {
  const { computers, open, forget, rename } = useConnection();
  const [ask, setAsk] = useState<ComputerAsk | null>(null);
  // One press, one change: the ref is ahead of what is drawn.
  const busy = useRef(false);
  const own = computers.find((row) => row.id === computer.id);

  const run = (asked: ComputerAsk, work: () => Promise<void>, done?: () => void) => {
    if (busy.current) {
      return;
    }
    busy.current = true;
    setAsk({ ...asked, busy: true, problem: null });
    work().then(
      () => {
        busy.current = false;
        setAsk(null);
        done?.();
      },
      (error: unknown) => {
        busy.current = false;
        setAsk({ ...asked, busy: false, problem: messageOf(error) });
      },
    );
  };

  return (
    <ComputerPage
      computer={computer}
      current={current}
      trying={trying}
      last={!computers.some((row) => row.id !== computer.id && row.link !== null)}
      ask={ask}
      onUse={() => void open(computer.id)}
      onPair={() => navigate(PAIR_ADDRESS)}
      onRename={() => setAsk({ what: "rename", name: own ? computerOf(own).name : computer.name, busy: false, problem: null })}
      onName={(name) => setAsk({ what: "rename", name, busy: false, problem: null })}
      onSave={() => {
        if (ask?.what === "rename") {
          run(ask, () => rename(computer.id, ask.name.trim()));
        }
      }}
      onForget={() => setAsk({ what: "forget", busy: false, problem: null })}
      onForgetYes={() => {
        if (ask) {
          run(ask, () => forget(computer.id), () => navigate(COMPUTERS_ADDRESS, { replace: true }));
        }
      }}
      onClose={() => setAsk(null)}
      onBack={() => navigate(COMPUTERS_ADDRESS)}
    />
  );
}

export function ComputersScreen({ id, pairing = false, link, navigate }: ComputersScreenProps) {
  const { open, reload } = useConnection();
  const { state, current, opening } = useComputers();
  const beside = useBeside();
  const rowOf = (wanted: string | null) => state.data?.find((row) => row.id === wanted);
  const computer = id === undefined ? undefined : rowOf(id);
  const first = rowOf(current);
  const page = (row: Computer) => <OneComputer key={row.id} computer={row} current={row.id === current} trying={row.id === opening} navigate={navigate} />;

  return (
    <>
      <BesideList
        list={
          <ComputersList
            state={state}
            current={current}
            opening={opening}
            open={(id === undefined && beside ? first : computer)?.id ?? null}
            onOpen={(next) => navigate(computerAddress(next))}
            onPair={() => navigate(PAIR_ADDRESS)}
            onRetry={() => void reload()}
            onBack={() => navigate("/settings")}
          />
        }
        detail={
          computer ? page(computer) : id !== undefined ? <ComputerGone onBack={() => navigate(COMPUTERS_ADDRESS)} /> : undefined
        }
        first={first ? page(first) : undefined}
        hint={{ icon: "laptop", title: "Computers", text: "The computer you choose opens here." }}
      />
      {pairing ? (
        <PairSheet
          link={link}
          onUse={(next) => {
            void open(next);
            // The list stays mounted under the page of the computer, at the address it has: the sheet leaves that first.
            navigate(COMPUTERS_ADDRESS, { replace: true });
            navigate(computerAddress(next));
          }}
          onClose={() => navigate(COMPUTERS_ADDRESS, { replace: true })}
        />
      ) : null}
    </>
  );
}
