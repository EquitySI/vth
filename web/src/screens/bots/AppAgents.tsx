import type { ReactNode } from "react";
import { ListDetail, PaneProvider, Text, useDevice } from "../../design/primitives";

/** The agents below 1024 px (design agents and agent-page): the list, or the agent's page, on a phone; both side by side on a tablet. */
export function AppAgents({ list, detail }: { list: ReactNode; detail?: ReactNode }) {
  const { widthClass } = useDevice();
  const phone = widthClass === "phone";
  return <ListDetail widthClass={widthClass} list={phone ? list : <PaneProvider focused={detail === undefined}>{list}</PaneProvider>} detail={detail} placeholder={<Text tone="muted">Choose an agent.</Text>} />;
}
