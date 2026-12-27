import { useKnownName } from "../pair/useKnownName";
import { usePairing } from "../pair/usePairing";
import { PairSheetView } from "./PairSheetView";

// The pair sheet at work, over Computers.

export function PairSheet({ link, onUse, onClose }: { link?: string | undefined; onUse: (id: string) => void; onClose: () => void }) {
  const { dispatch, pair, cancel, ...pairing } = usePairing(link);
  const { target, paired } = pairing.state;
  return (
    <PairSheetView
      {...pairing}
      known={useKnownName(target)}
      onChange={dispatch}
      onPair={pair}
      onCancel={cancel}
      onUse={() => {
        if (paired) {
          onUse(paired.id);
        }
      }}
      onClose={onClose}
    />
  );
}
