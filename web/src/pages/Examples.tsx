import { useNavigate } from "react-router-dom";
import { examplesApi } from "../api/examples";
import { UpdatingMark } from "../design/primitives";
import { GenerateExamples } from "../screens/generate-examples/GenerateExamples";
import { showJobs } from "../screens/overview/showJobs";

/** Generate examples (S-35, `/examples`): the question, the progress of each step and the result. The page's status line
 * (the "Updating" pill and its "Still working..." announcement) is drawn here, as on every page. */
export function Examples() {
  const navigate = useNavigate();
  return (
    <>
      <UpdatingMark />
      <GenerateExamples api={examplesApi} now={() => new Date().toISOString()} onOpen={navigate} onShowJobs={showJobs} />
    </>
  );
}
