import { useState } from "react";
import { jsPluginAddress } from "../../api/plugins";
import { SidebarLink, SidebarSection } from "../../design/primitives";
import { useJsPlugins } from "../../plugins/useJsPlugins";
import { pathOf } from "../../screens/workspace/places";

/** The Plugins item of the sidebar, under Schedules (Spec 41 section 8.5): the item Plugins (`/plugins`) and, once a JS
 *  plugin is installed, one child for each, opening `/plugins/js/<name>`. The System menu keeps its own Plugins entry. */
export function SidebarPlugins({ address, link }: { address: string; link: (to: string) => { href: string; onPress: () => void } }) {
  const plugins = useJsPlugins();
  const [open, setOpen] = useState(true);
  const items = (plugins.data ?? []).filter((item) => item.status === "ok");
  const path = pathOf(address);
  if (items.length === 0) {
    return <SidebarLink icon="puzzle" label="Plugins" current={path === "/plugins" ? "page" : false} {...link("/plugins")} />;
  }
  return (
    <SidebarSection icon="puzzle" title="Plugins" open={open} onToggle={() => setOpen(!open)}>
      <SidebarLink label="All plugins" current={path === "/plugins" ? "page" : false} {...link("/plugins")} />
      {items.map((item) => {
        const to = jsPluginAddress(item.name);
        return <SidebarLink key={item.name} label={item.title} current={path === to ? "page" : false} {...link(to)} />;
      })}
    </SidebarSection>
  );
}
