import { placementApi } from "../../../api/nodes";
import { copyText } from "../clipboard";
import type { PlacementWiring } from "./usePlacement";

/** "Run on" of a form against the main: the workers from `nodes list` and `nodes ready`, a job opened at /jobs/ID. */
export function placementWiring(navigate: (address: string) => void): PlacementWiring {
  return { api: placementApi, onOpenJob: (id) => navigate(`/jobs/${id}`), copy: copyText };
}
