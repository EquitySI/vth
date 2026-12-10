import { useNavigate } from "react-router-dom";
import { examplesApi } from "../api/examples";
import { GenerateExamples } from "../screens/generate-examples/GenerateExamples";
import { showJobs } from "../screens/overview/showJobs";

/** Generate examples (S-35, `/examples`): the question, the progress of each step and the result. */
export function Examples() {
  const navigate = useNavigate();
  return <GenerateExamples api={examplesApi} now={() => new Date().toISOString()} onOpen={navigate} onShowJobs={showJobs} />;
}
