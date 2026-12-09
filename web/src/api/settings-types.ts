/** The types of the `settings` calls (`settings.ts`) and the schemas of their data. */
import type { components } from "./types";

/** The `settings` schemas of the `vth` commands' `data`; `types.ts` joins every area's into `components`. */
export interface SettingsSchemas {
    /** ErrorBody */
    ErrorBody: {
        /** Details */
        details: {
            [key: string]: unknown;
        };
        /** Kind */
        kind: string;
        /** Message */
        message: string;
        /** Problems */
        problems: string[];
        /** Request Id */
        request_id: string | null;
    };
    /** ErrorResponse */
    ErrorResponse: {
        error: components["schemas"]["ErrorBody"];
    };
    /** Health */
    Health: {
        /** Api Versions */
        api_versions: string[];
        /** Engine Version */
        engine_version: string;
        /** Python */
        python: string;
        /** Service */
        service: string;
        /** Status */
        status: string;
        /** Version */
        version: string;
    };
    /** JobModel */
    JobModel: {
        /** Error */
        error: {
            [key: string]: unknown;
        } | null;
        /** Finished */
        finished: string | null;
        /** Id */
        id: string;
        /** Kind */
        kind: string;
        /** Label */
        label: string;
        /** Progress */
        progress: number;
        /** Result */
        result: {
            [key: string]: unknown;
        } | null;
        /** Started */
        started: string | null;
        /** State */
        state: string;
    };
    /** JobStarted */
    JobStarted: {
        /** Job Id */
        job_id: string;
        /** Run Id */
        run_id: string | null;
    };
    /** Meta */
    Meta: {
        /** Alphas Dir */
        alphas_dir: string;
        /** Data Dir */
        data_dir: string;
        /** Db Path */
        db_path: string;
        /** Max Jobs */
        max_jobs: number;
        /** Profiles Dir */
        profiles_dir: string;
    };
}

/** `pip_wheel` can install itself; `editable_git` is a developer checkout; `frozen_sidecar` ships with the app. */
export type InstallMode = "pip_wheel" | "editable_git" | "frozen_sidecar";

export interface UpdateCheck {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  install_mode: InstallMode;
  release_url: string | null;
  published_at: string | null;
  notes: string;
}

export interface UpdateOutcome {
  updated: boolean;
  version: string;
  restart_required: boolean;
  install_mode: InstallMode;
  message: string;
}
