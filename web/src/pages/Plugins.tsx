import { useQueryClient } from "@tanstack/react-query";
import { Navigate, useLocation, useNavigate, useOutlet } from "react-router-dom";
import { jsPluginAddress, pluginsApi } from "../api/plugins";
import { UpdatingMark } from "../design/primitives";
import { JsPluginsPanel } from "../plugins/JsPluginsPanel";
import { jsPluginKeys } from "../plugins/useJsPlugins";
import { copyText } from "../screens/connections/copyText";
import { movedPluginsAddress, pluginsAddress, readPluginsAddress } from "../screens/plugins/address";
import { rowCover } from "../screens/plugins/Catalog";
import { Detail } from "../screens/plugins/Detail";
import { Plugins as PluginsScreen } from "../screens/plugins/Plugins";

const now = () => new Date().toISOString();

/** Plugins (S-27, Spec 41 sections 15 to 17, UX-07e): `/plugins` lists the JS plugins of this PC with the Create a plugin
 * section (`?create=1`), and `/plugins/marketplace` every entry of the catalog as cards with its filters. The address is
 * the view (the filters, `?item=` for a detail, `?show=yanked`, `?change=`); a JS plugin's own tab is the child route
 * `/plugins/<owner>/<name>`. An address of the old page with tabs (`?tab=`) replaces itself. Phones and tablets never
 * reach this page (COM-10): the router sends them Home. */
export function Plugins() {
  const outlet = useOutlet();
  const location = useLocation();
  const navigate = useNavigate();
  const client = useQueryClient();
  if (outlet) {
    return outlet;
  }
  const moved = movedPluginsAddress(location.pathname, location.search);
  if (moved) {
    return <Navigate to={`${moved}${location.hash}`} replace />;
  }
  return <PluginsPage pathname={location.pathname} search={location.search} navigate={(to, options) => void navigate(to, options)} onChanged={() => void client.invalidateQueries({ queryKey: jsPluginKeys.list })} />;
}

/** The marketplace, `/plugins/marketplace`: the same page over the same catalog, as cards. */
export function Marketplace() {
  const location = useLocation();
  const navigate = useNavigate();
  const client = useQueryClient();
  return <PluginsPage pathname={location.pathname} search={location.search} navigate={(to, options) => void navigate(to, options)} onChanged={() => void client.invalidateQueries({ queryKey: jsPluginKeys.list })} />;
}

function PluginsPage({ pathname, search, navigate, onChanged }: { pathname: string; search: string; navigate: (to: string, options?: { replace?: boolean }) => void; onChanged: () => void }) {
  const address = readPluginsAddress(new URLSearchParams(search), pathname);
  const item = address.item;
  return (
    <>
      {/* A read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <PluginsScreen
        key={address.page}
        api={pluginsApi}
        now={now}
        copy={copyText}
        address={address}
        navigate={navigate}
        onChanged={onChanged}
        others={(listed) => <JsPluginsPanel exclude={listed} />}
        list={{ cover: rowCover, onDetail: (one) => navigate(pluginsAddress({ ...address, change: null, item: one.id, version: null })) }}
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
                  onBack={() => navigate(pluginsAddress({ ...address, item: null, version: null, change: null }))}
                  market={
                    address.page === "market"
                      ? {
                          address,
                          navigate,
                          onToggleYanked: () => navigate(pluginsAddress({ ...address, yanked: !address.yanked }), { replace: true }),
                          onOpen: (one) => navigate(jsPluginAddress(one.id)),
                        }
                      : undefined
                  }
                  onVersion={(version) => navigate(pluginsAddress({ ...address, version, change: null }), { replace: true })}
                />
              )
        }
      />
    </>
  );
}
