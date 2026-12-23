import { useNavigate } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { useAddressState } from "../components/workspace/useAddressState";
import { DownloadData } from "../screens/download-data/DownloadData";
import { placementWiring } from "../screens/workers/placement/wiring";

const now = () => new Date().toISOString();

/** Download data (S-14, Spec 16 section 18.14): the symbols of a list into a dataset, `?dataset=<id>` picks it. */
export function Download() {
  const navigate = useNavigate();
  const [address, setAddress] = useAddressState({ dataset: "" });
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      <DownloadData
        now={now}
        dataset={address.dataset}
        onDataset={(dataset) => setAddress({ dataset }, { replace: true })}
        navigate={(to) => navigate(to)}
        placement={placementWiring(navigate)}
      />
    </>
  );
}
