import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { datasetsApi } from "../api/datasets";
import { clearDataCache, dataSettingsView, setDataSettings } from "../api/settings";
import { useJobs } from "../api/jobs";
import { useAddressState } from "../components/workspace/useAddressState";
import { UpdatingMark } from "../design/primitives";
import { Datasets as DatasetsScreen } from "../screens/datasets/Datasets";
import { cleanView, LIST_DEFAULTS } from "../screens/datasets/list";
import { pluginInstallApi } from "../screens/shared/PluginInstalls";

/** The `source` of a dataset downloaded from several sources or markets (its legs). */
export const COMPOSITE = "composite";

const now = () => new Date().toISOString();

const storage = { dataSettings: dataSettingsView, setDataSettings, clearDataCache };

/** Datasets (S-12, Spec 16 section 18.12): every dataset file and every broker market at `1m` and `1d` in one list, read with
 * `data list --all`. The filters, the sort and the Storage panel (`?panel=storage`) are in the address (13.2). */
export function Datasets() {
  const [address, setAddress] = useAddressState(LIST_DEFAULTS);
  const view = useMemo(() => cleanView(address), [address]);
  const jobs = useJobs();
  const navigate = useNavigate();
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <DatasetsScreen api={datasetsApi} jobs={jobs} now={now} view={view} onView={(change, options) => setAddress(change, options)} navigate={(to) => navigate(to)} storage={storage} installs={pluginInstallApi} />
    </>
  );
}
