import { BAR_PLACES, DEFAULT_TABS, FIRST_PLACE, orderedTabs } from "../../design/contract/appPrefs";
import { ReorderList, Text, useDevice } from "../../design/primitives";
import { APP_PLACES, usePlaceName } from "../app-shell/places";
import { useAppPrefs } from "../shared/appPrefs";
import { SettingsPage } from "./SettingsPage";

// The order of the places: the same list as the More sheet, for who looks for it in Settings. The bar of a phone, and the
// rail of a tablet, are on the screen beside it and take the new order at once: they are the preview.

export function TabsPage({ onBack }: { onBack: () => void }) {
  const { prefs, change, reset } = useAppPrefs();
  const { widthClass } = useDevice();
  const nameOf = usePlaceName();
  const phone = widthClass === "phone";
  return (
    <SettingsPage title="Tabs" onBack={onBack} reset={{ label: "Reset the order", off: prefs.tabs.every((id, at) => id === DEFAULT_TABS[at]), onPress: () => reset("tabs") }}>
      <Text tone="muted">{phone ? "The bar at the bottom of the screen shows the first four, in this order. It changes as you move them." : "The side rail shows them in this order. It changes as you move them."}</Text>
      <ReorderList
        label="Places"
        items={prefs.tabs.map((id) => ({ id, label: nameOf(id), icon: APP_PLACES[id].icon, fixed: id === FIRST_PLACE ? "Always first" : undefined }))}
        split={{ at: BAR_PLACES, above: phone ? "In the bar" : "Over the line", below: phone ? "Under More" : "Under the line" }}
        onOrder={(ids) => change({ tabs: orderedTabs(ids) })}
      />
    </SettingsPage>
  );
}
