import { GroupList, Icon, Screen, type GroupRow, type IconName } from "../../design/primitives";
import { useOpenAddress } from "./AppShell";

// A tab that opens the screens of today until its own view is ported (Research: NEXT-54, Live: NEXT-52, Bots: NEXT-56):
// the large title with the PC under it, and the screens as a grouped list.

export interface TabScreen {
  title: string;
  /** The design's address, which `routeOfAddress` makes a route. */
  address: string;
  icon: IconName;
  note: string;
}

export function TabList({ title, label, screens }: { title: string; label: string; screens: readonly TabScreen[] }) {
  const open = useOpenAddress();
  const rows: GroupRow[] = screens.map((screen) => ({
    id: screen.address,
    lead: <Icon name={screen.icon} size={20} />,
    title: screen.title,
    second: screen.note,
    onPress: () => open(screen.address),
    openLabel: `Open ${screen.title}`,
  }));
  return (
    <Screen title={title} large host views>
      <GroupList label={label} rows={rows} />
    </Screen>
  );
}
