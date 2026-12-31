import { BAR_PLACES, isDefaultOrder, orderedTabs, type PlaceId } from "../../design/contract/appPrefs";
import { BottomSheet, Button, ReorderList } from "../../design/primitives";
import { APP_PLACES } from "./places";

// More: every place in one list. A name opens its place; the handle and the two buttons put the places in order. The first
// four are the bar of a phone and the top of a tablet's rail.

export interface PlacesListProps {
  order: readonly PlaceId[];
  /** The bar is on a phone only: a tablet's rail shows every place, the first ones over the line. */
  phone: boolean;
  onOrder: (order: PlaceId[]) => void;
  /** The place of the open address, and what a press of a name opens. Left out in Settings, where a name is only a name. */
  current?: PlaceId | null | undefined;
  onOpen?: ((place: PlaceId) => void) | undefined;
}

/** The places as More and the page Tabs of Settings both draw them. */
export function PlacesList({ order, phone, onOrder, current = null, onOpen }: PlacesListProps) {
  const line = order.length > BAR_PLACES;
  return (
    <ReorderList
      label="Places"
      items={order.map((id) => ({ id, label: APP_PLACES[id].label, icon: APP_PLACES[id].icon, current: id === current }))}
      // A rail has its line, and the two names of it, only when a place is under it.
      split={phone ? { at: BAR_PLACES, above: "In the bar", below: "Under More" } : line ? { at: BAR_PLACES, above: "Over the line", below: "Under the line" } : undefined}
      onOrder={(ids) => onOrder(orderedTabs(ids))}
      onOpen={onOpen ? (id) => onOpen(id as PlaceId) : undefined}
    />
  );
}

/** Puts the first order back; off while the places are in it. */
export function ResetOrder({ order, onReset }: { order: readonly PlaceId[]; onReset: () => void }) {
  return <Button variant="secondary" icon="refresh" label="Reset the order" disabled={isDefaultOrder(order)} onPress={onReset} />;
}

export interface MoreSheetProps extends PlacesListProps {
  onReset: () => void;
  onClose: () => void;
}

export function MoreSheet({ onReset, onClose, ...places }: MoreSheetProps) {
  return (
    <BottomSheet title={places.phone ? "More" : "Arrange"} onClose={onClose} done={onClose} footer={<ResetOrder order={places.order} onReset={onReset} />}>
      <PlacesList {...places} />
    </BottomSheet>
  );
}
