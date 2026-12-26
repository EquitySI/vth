import { useCallback, useEffect, useState } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";
import * as Linking from "expo-linking";
import { useConnection } from "../../connection/provider";
import type { PairAction } from "../../features/pair/state";
import { unpairedNotice } from "../app-shell/computers";
import { PairView } from "./PairView";
import { usePairing } from "./usePairing";
import { useKnownName } from "./useKnownName";

// S-30: Pair with a PC. The page of a device with no usable computer, and where a pairing link opens. `usePairing` holds its
// state and sends the confirmed request once.

const PAIR_LINK = /^vtpair:\/\//i;

export function Pair() {
  const router = useRouter();
  const params = useLocalSearchParams<{ link?: string }>();
  const { computers, computer, open } = useConnection();
  const { dispatch, pair, cancel: _cancel, ...pairing } = usePairing(params.link);
  const known = useKnownName(pairing.state.target);
  // Said until the person goes on with a new pairing; a link that opens does not take it away.
  const [reasonGone, setReasonGone] = useState(false);

  const handleIncomingLink = useCallback((url: string) => dispatch({ type: "link", url }), [dispatch]);
  // The link that started the app is read each time this page opens, also after a revoke.
  useEffect(() => {
    void Linking.getInitialURL().then((url) => {
      // A link opened later comes through the route, and is the one the person means.
      if (url && !params.link && PAIR_LINK.test(url)) {
        handleIncomingLink(url);
      }
    });
    const subscription = Linking.addEventListener("url", (event) => {
      if (event.url && PAIR_LINK.test(event.url)) {
        handleIncomingLink(event.url);
      }
    });
    return () => subscription.remove();
  }, [params.link, handleIncomingLink]);

  const onChange = (action: PairAction) => {
    if (action.type === "next") {
      setReasonGone(true);
    }
    dispatch(action);
  };
  const home = () => router.replace("/(tabs)");
  const { paired } = pairing.state;
  const usable = computers.some((row) => row.link !== null);

  return (
    <PairView
      {...pairing}
      reason={reasonGone ? null : unpairedNotice(computers)}
      known={known}
      onChange={onChange}
      onPair={pair}
      onHome={() => {
        // A link was opened while the app is on another computer: the Feed is that of the new one.
        if (paired && paired.id !== computer) {
          void open(paired.id);
        }
        home();
      }}
      onBack={usable && paired === null ? home : undefined}
    />
  );
}
