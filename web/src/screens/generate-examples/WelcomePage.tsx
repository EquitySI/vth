import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { exampleFundApi } from "../../api/examples";
import { copyText } from "../connections/copyText";
import { endFirstRun } from "./firstRun";
import { Welcome } from "./Welcome";

const now = () => new Date().toISOString();

/** `/welcome` over the PC's own commands. Home sends an empty home here once (`firstRun.ts`). */
export function WelcomePage() {
  const navigate = useNavigate();
  const queries = useQueryClient();
  return (
    <Welcome api={exampleFundApi} now={now} copy={copyText} onOpen={navigate} onEnded={() => void queries.invalidateQueries()} onFirstRunOver={endFirstRun} />
  );
}
