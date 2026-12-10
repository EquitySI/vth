import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { isDesktop } from "../api/desktop";
import { UpdatingMark } from "../design/primitives";
import { setupApi } from "../screens/setup/api";
import { Setup as SetupScreen } from "../screens/setup/Setup";
import { SetupUnavailable } from "../screens/setup/SetupUnavailable";
import { UpdatesCard } from "../screens/setup/UpdatesCard";

const now = () => new Date().toISOString();

/** Setup (S-32, Spec 16 section 18.29, `/setup`): which `vth` program the desktop app runs and where its data lives. It
 * calls the desktop app's own commands, so a browser gets the page that says where Setup is. Under the choice sits the
 * update check, as before. */
export function Setup() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const extra = <UpdatesCard />;
  return (
    <>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      {isDesktop() ? (
        <SetupScreen
          api={setupApi}
          now={now}
          onOpen={() => navigate("/")}
          extra={extra}
          // The program or the home changed: every other page reads again what it showed.
          onSaved={() => void qc.invalidateQueries()}
        />
      ) : (
        <SetupUnavailable onHome={() => navigate("/")} extra={extra} />
      )}
    </>
  );
}
