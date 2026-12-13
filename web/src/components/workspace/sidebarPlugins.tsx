import { useState } from "react";
import { jsPluginAddress } from "../../api/plugins";
import { SidebarLink, SidebarSection } from "../../design/primitives";
import { useJsPlugins } from "../../plugins/useJsPlugins";
import { pathOf } from "../../screens/workspace/places";

/** The Plugins group of the sidebar (Spec 41 section 8.5): the item Plugins (`/plugins`) and one child for each
 *  installed JS plugin, opening `/plugins/js/<name>`. It shows only when a JS plugin is installed; with none, Plugins
 *  stays in the system menu as before. */
export function SidebarPlugins({ address, link }: { address: string; link: (to: string) => { href: string; onPress: () => void } }) {
  const plugins = useJsPlugins();
  const [open, setOpen] = useState(true);
  const items = (plugins.data ?? []).filter((item) => item.status === "ok");
  if (items.length === 0) return null;
  const path = pathOf(address);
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
