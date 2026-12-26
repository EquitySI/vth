import { useEffect, useRef, useState } from "react";
import type { BotTemplateInfo } from "../../api/types";
import { nowIso } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { TeamView, initialTeamUi, type TeamUi } from "./TeamView";
import type { AgentsClient } from "./client";
import { hireTeam, planOf, rolesOf } from "./team";

// The container of Build your team: the roles of the computer, and the hiring of the picked ones. Its sheet cannot be closed
// while an agent is being made; when the page is left all the same, nothing more is asked for.

export interface TeamProps {
  client: Pick<AgentsClient, "templates" | "roster" | "hire">;
  /** The sheet of the hiring is open, or not any more. */
  onHiring: (open: boolean) => void;
  onBlank: () => void;
}

export function Team({ client, onHiring, onBlank }: TeamProps) {
  const roles = useResource(
    async (signal) => {
      const [templates, roster] = await Promise.all([client.templates(signal), client.roster(signal)]);
      return rolesOf(templates, roster);
    },
    { now: nowIso },
  );
  const [ui, setUi] = useState<TeamUi>(initialTeamUi);
  /** The roles of the sheet: one that is hired leaves the list of the open ones, not the sheet. */
  const [asked, setAsked] = useState<readonly BotTemplateInfo[]>([]);
  const gone = useRef(false);
  const working = useRef(false);
  useEffect(() => {
    gone.current = false;
    return () => void (gone.current = true);
  }, []);

  const put = (hire: TeamUi["hire"]) => {
    if (!gone.current) {
      setUi((now) => ({ ...now, hire }));
    }
  };
  const hire = async () => {
    if (working.current || !ui.hire) {
      return;
    }
    working.current = true;
    const { plan } = ui.hire;
    put({ plan, phase: "hiring" });
    const end = await hireTeam(plan, { roster: () => client.roster(), hire: client.hire }, (now) => put({ plan: now, phase: "hiring" }), () => gone.current);
    working.current = false;
    put({ plan: end, phase: "ended" });
  };

  return (
    <TeamView
      state={roles.state}
      asked={asked}
      ui={ui}
      handlers={{
        onRetry: roles.retry,
        onPicking: (on) => setUi((now) => ({ ...now, picked: on ? [] : null })),
        onPick: (id) => setUi((now) => ({ ...now, picked: now.picked?.includes(id) ? now.picked.filter((one) => one !== id) : [...(now.picked ?? []), id] })),
        onAsk: (ids) => {
          const picked = (roles.state.data?.open ?? []).filter((role) => ids.includes(role.id));
          setAsked(picked);
          setUi((now) => ({ ...now, hire: { plan: planOf(picked), phase: "ask" } }));
          onHiring(true);
        },
        onHire: hire,
        onClose: () => {
          setUi(initialTeamUi);
          roles.refresh();
          onHiring(false);
        },
        onBlank,
      }}
    />
  );
}
