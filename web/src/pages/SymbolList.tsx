import { useMemo } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { startRefresh } from "../api/datasets";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { SymbolList as SymbolListScreen } from "../screens/symbol-list/SymbolList";
import { createUniverseApi, datasetStates } from "../screens/symbol-list/client";

const now = () => new Date().toISOString();

/** Refresh a dataset by its list as a job of the tray (`data refresh ID`); it settles when the job ends. */
const refresh = (dataset: string): Promise<void> =>
  new Promise((resolve, reject) => {
    startRefresh(dataset, (job) => (job.state === "failed" ? reject(new Error(job.error?.message ?? `The refresh of ${dataset} failed.`)) : resolve()));
  });

/** A broker market's symbol list (S-48, `/research/datasets/lists/<market>`, Spec 16 section 18.44): the list with the state of its two
 * datasets, edited with `data markets set`, `reset` and `find`. `q` is the search of the list, in the address. */
export function SymbolList() {
  const { market = "" } = useParams();
  const api = useMemo(() => createUniverseApi(), []);
  const [address, setAddress] = useAddressState({ q: "" });
  const navigate = useNavigate();
  return (
    <>
      <UpdatingMark />
      <SymbolListScreen
        key={market}
        api={api}
        states={datasetStates}
        now={now}
        market={market}
        search={address.q}
        onSearch={(q) => setAddress({ q }, { replace: true })}
        navigate={(to) => navigate(to)}
        onRefresh={refresh}
      />
    </>
  );
}
