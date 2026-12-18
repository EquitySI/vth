import { useNavigate } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { DownloadData } from "../screens/download-data/DownloadData";
import { placementWiring } from "../screens/workers/placement/wiring";

export { type BatchRow, batchLegs, batchProblems, batchRequest, panelName, templateName } from "../screens/download-data/batch";

/** Download new data (S-14, Spec 16 section 18.14): the form of a venue that is no broker market. A broker market is downloaded
 * by its id from the dataset list. */
export function Download() {
  const navigate = useNavigate();
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <DownloadData navigate={(to) => navigate(to)} placement={placementWiring(navigate)} />
    </>
  );
}
