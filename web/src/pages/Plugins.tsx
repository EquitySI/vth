import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate, useOutlet } from "react-router-dom";
import { pluginsApi } from "../api/plugins";
import { UpdatingMark } from "../design/primitives";
import { JsPluginsPanel } from "../plugins/JsPluginsPanel";
import { jsPluginKeys } from "../plugins/useJsPlugins";
import { copyText } from "../screens/connections/copyText";
import { pluginsAddress, readPluginsAddress } from "../screens/plugins/address";
import { catalogFilter, rowCover } from "../screens/plugins/Catalog";
import { Detail } from "../screens/plugins/Detail";
import { Plugins as PluginsScreen } from "../screens/plugins/Plugins";

const now = () => new Date().toISOString();

/** Plugins (S-27, Spec 41 sections 15 to 17, `/plugins`): the community catalog with one-click changes for JS plugins.
 * The address is the view (`?tab=`, the filters, `?item=` for a detail, `?show=yanked`, `?change=`); a JS plugin's own tab is the child route
 * `/plugins/<owner>/<name>`. Phones and tablets never reach this page (COM-10): the router sends them Home. */
export function Plugins() {
  const outlet = useOutlet();
  const location = useLocation();
  const navigate = useNavigate();
  const client = useQueryClient();
  if (outlet) {
    return outlet;
  }
  const address = readPluginsAddress(new URLSearchParams(location.search));
  const go = (to: string, options?: { replace?: boolean }) => void navigate(to, options);
  const item = address.item;
  return (
    <>
      {/* A read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <PluginsScreen
        api={pluginsApi}
        now={now}
        copy={copyText}
        address={address}
        navigate={go}
        onChanged={() => void client.invalidateQueries({ queryKey: jsPluginKeys.list })}
        others={(listed) => <JsPluginsPanel exclude={listed} />}
        filter={catalogFilter(address.filters, (filters) => go(pluginsAddress({ ...address, filters }), { replace: true }))}
        list={{ cover: rowCover, onDetail: (one) => go(pluginsAddress({ ...address, change: null, item: one.id, version: null })) }}
        detail={
          item === null
            ? undefined
            : (context) => (
                <Detail
                  key={item}
                  context={context}
                  api={pluginsApi}
                  id={item}
                  version={address.version}
                  now={now}
                  onBack={() => go(pluginsAddress({ ...address, item: null, version: null, change: null }))}
                  onVersion={(version) => go(pluginsAddress({ ...address, version, change: null }), { replace: true })}
                />
              )
        }
      />
    </>
  );
}
