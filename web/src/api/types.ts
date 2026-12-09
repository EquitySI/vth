/** The data shapes the UI reads from `vth` commands (the `data` of each envelope).
 *
 * Maintained by hand, one file per area (`alphas-types.ts`, `runs-types.ts`, ...): this file joins their schemas
 * into `components`. Add a field there when a command's `data` gains one; the CLI schemas are named
 * `vt.<group>.<name>.v1` and only grow within a version.
 */

import type { SettingsSchemas } from "./settings-types";
import type { AlphasSchemas } from "./alphas-types";
import type { RunsSchemas } from "./runs-types";
import type { DatasetsSchemas } from "./datasets-types";
import type { ProfilesSchemas } from "./profiles-types";

export interface components {
    schemas: SettingsSchemas &
        AlphasSchemas &
        RunsSchemas &
        DatasetsSchemas &
        ProfilesSchemas;
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
