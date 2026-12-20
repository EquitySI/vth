import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { datasetExploreApi, datasetsApi } from "../api/datasets";
import { useJobs } from "../api/jobs";
import { UpdatingMark } from "../design/primitives";
import { DatasetDetail } from "../screens/dataset-detail/DatasetDetail";

const now = () => new Date().toISOString();

/** One dataset (S-13, Spec 16 section 18.13): its venue and bar size, and its rows in three views, Table, Chart and SQL.
 * The view and its inputs are in the address (13.2): `/research/datasets/<id>?view=sql&sql=...`. A dataset that is not downloaded
 * opens on "Not downloaded yet". */
export function DatasetView() {
  const { id = "" } = useParams();
  const [query] = useSearchParams();
  const navigate = useNavigate();
  const jobs = useJobs();
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <DatasetDetail key={id} api={datasetExploreApi} actions={datasetsApi} jobs={jobs} now={now} id={id} query={query} navigate={(to, options) => navigate(to, options)} />
    </>
  );
}
