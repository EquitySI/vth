import { BAR_PLACES, FIRST_PLACE, orderedTabs, type PlaceId } from "../../design/contract/appPrefs";
import { BottomSheet, Button, ReorderList } from "../../design/primitives";
import { APP_PLACES, usePlaceName } from "./places";

// More: every place in one list. A name opens its place; the handle and the two buttons put the places in order. The first
// four are the bar of a phone and the top of a tablet's rail; the Feed is always the first.

export interface MoreSheetProps {
  order: readonly PlaceId[];
  current: PlaceId | null;
  /** The bar is on a phone only: a tablet's rail shows every place, the first ones over the line. */
  phone: boolean;
  onOrder: (order: PlaceId[]) => void;
  onReset: () => void;
  onOpen: (place: PlaceId) => void;
  onClose: () => void;
  /** Drawn as it looks while this place is dragged. */
  dragged?: PlaceId | undefined;
}

export function MoreSheet({ order, current, phone, onOrder, onReset, onOpen, onClose, dragged }: MoreSheetProps) {
  const nameOf = usePlaceName();
  return (
    <BottomSheet
      title={phone ? "More" : "Arrange"}
      onClose={onClose}
      done={onClose}
      footer={<Button variant="secondary" icon="refresh" label="Reset the order" changes onPress={onReset} />}
    >
      <ReorderList
        label="Places"
        items={order.map((id) => ({
          id,
          label: nameOf(id),
          icon: APP_PLACES[id].icon,
          fixed: id === FIRST_PLACE ? "Always first" : undefined,
          current: id === current,
        }))}
        split={{ at: BAR_PLACES, above: phone ? "In the bar" : "Over the line", below: phone ? "Under More" : "Under the line" }}
        onOrder={(ids) => onOrder(orderedTabs(ids))}
        onOpen={(id) => onOpen(id as PlaceId)}
        dragged={dragged}
      />
    </BottomSheet>
  );
}
