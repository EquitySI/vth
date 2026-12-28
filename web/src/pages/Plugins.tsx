import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Navigate, useLocation, useNavigate, useOutlet, useParams } from "react-router-dom";
import { jsPluginAddress, pluginKindOf, pluginsApi, readCatalog } from "../api/plugins";
import { UpdatingMark } from "../design/primitives";
import { JsPluginPage } from "../plugins/JsPluginPage";
import { JsPluginsPanel } from "../plugins/JsPluginsPanel";
import { ChromeLoading } from "../plugins/TabChrome";
import { jsPluginKeys, useJsPlugins } from "../plugins/useJsPlugins";
import { copyText } from "../screens/connections/copyText";
import { movedPluginsAddress, PLUGINS_PATH, pluginsAddress, readPluginsAddress } from "../screens/plugins/address";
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

/** `/plugins/<owner>/<name>`: a plugin's own page. A page plugin runs there in its tab. A plugin of another kind (a
 * dataset, a connector, a profile, an execution) has no tab: its page is its catalog detail, at the same address, with
 * what it asks for, its versions and its changes. An id nobody knows is the tab's "not installed". */
export function PluginPage() {
  const { owner = "", name = "" } = useParams();
  const id = `${owner}/${name}`;
  const { search } = useLocation();
  const navigate = useNavigate();
  const client = useQueryClient();
  const pages = useJsPlugins();
  const notPage = pages.data !== undefined && !pages.data.some((row) => row.id === id);
  // A package's id in the catalog has a dot: the plugin `acme/vn-stock` is the entry `acme.vn-stock`.
  const catalog = useQuery({ queryKey: ["plugins", "catalog", "all"], queryFn: ({ signal }) => readCatalog(signal), enabled: notPage, retry: false, refetchOnWindowFocus: false, staleTime: 15_000 });
  if (notPage && catalog.isPending) {
    return <ChromeLoading id={id} />;
  }
  const entry = notPage ? catalog.data?.entries.find((item) => (item.id === id || item.id === `${owner}.${name}`) && pluginKindOf(item) !== "page") : undefined;
  if (!entry) {
    return <JsPluginPage />;
  }
  const here = jsPluginAddress(id);
  const query = new URLSearchParams(search);
  query.set("item", entry.id);
  // The detail's own steps (a version, a change) stay on this address; every other one leaves it.
  const go = (to: string, options?: { replace?: boolean }) => {
    const [path, rest = ""] = to.split("?");
    const next = new URLSearchParams(rest);
    if (path !== PLUGINS_PATH || next.get("item") !== entry.id) {
      void navigate(to, options);
      return;
    }
    next.delete("item");
    void navigate(next.size > 0 ? `${here}?${next}` : here, options);
  };
  return <PluginsPage pathname={PLUGINS_PATH} search={`?${query}`} navigate={go} onChanged={() => void client.invalidateQueries({ queryKey: jsPluginKeys.list })} />;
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
