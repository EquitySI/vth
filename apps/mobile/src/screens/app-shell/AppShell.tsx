import { useCallback, useEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "expo-router";
import { useConnection } from "../../connection/provider";
import { UpdatingMark } from "../../design/primitives";
import { NowProvider } from "../shared/clock";
import { AppShellView } from "./AppShellView";
import { useLink } from "./ConnectionNotice";
import { useComputers } from "./computers";
import { appAddressOf } from "./places";

// The app's shell wired to the app: the open route, the paired computer and the clock. AppShellView draws it.

/** Open an address in the app: a place, a page under it, or the same page under the app's name for it. */
export function useOpenAddress(): (address: string) => void {
  const router = useRouter();
  return useCallback((address: string) => router.navigate(appAddressOf(address) as never), [router]);
}

/** The time the screens measure "ago" against: the clock, moved on once a minute. It makes no request. */
function useMinuteClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function AppShell({ children }: { children: ReactNode }) {
  const { state: computers, current, opening } = useComputers();
  const { open, reload } = useConnection();
  return (
    <AppShellView
      address={usePathname()}
      onOpen={useOpenAddress()}
      link={useLink()}
      computers={computers}
      current={current}
      opening={opening}
      onComputer={(id) => void open(id)}
      onComputersRetry={() => void reload()}
    >
      <NowProvider now={useMinuteClock()}>
        <UpdatingMark />
        {children}
      </NowProvider>
    </AppShellView>
  );
}
