import { useState } from "react";
import { jsPluginAddress } from "../../api/plugins";
import { SidebarLink, SidebarSection } from "../../design/primitives";
import { usePluginsAvailable } from "../../plugins/available";
import { useJsPlugins } from "../../plugins/useJsPlugins";
import { pathOf } from "../../screens/workspace/places";

/** The Plugins item of the sidebar, under Schedules (Spec 41 section 8.5): the item Plugins (`/plugins`) and, once a JS
 *  plugin is installed, one child for each, labelled and opening by its id: `<owner>/<name>`, `/plugins/<owner>/<name>`. The System menu keeps its own Plugins entry.
 *  It is drawn on the PC only (`pluginsAvailable`). */
export function SidebarPlugins(props: SidebarPluginsProps) {
  // A phone and a tablet have no Plugins item, and read no plugin list.
  return usePluginsAvailable() ? <PluginsItem {...props} /> : null;
}

interface SidebarPluginsProps {
  address: string;
  link: (to: string) => { href: string; onPress: () => void };
}

function PluginsItem({ address, link }: SidebarPluginsProps) {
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
        const to = jsPluginAddress(item.id);
        return <SidebarLink key={item.id} label={item.id} current={path === to ? "page" : false} {...link(to)} />;
      })}
    </SidebarSection>
  );
}
