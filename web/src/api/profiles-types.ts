/** The types of the `profiles` calls (`profiles.ts`) and the schemas of their data. */
/** The `profiles` schemas of the `vth` commands' `data`; `types.ts` joins every area's into `components`. */
export interface ProfilesSchemas {
    /** ProfileRow */
    ProfileRow: {
        /** Builtin */
        builtin: boolean;
        /** File */
        file: string;
        /** Id */
        id: string;
        /** Problems */
        problems: string[];
        /** Profile */
        profile: {
            [key: string]: unknown;
        } | null;
        /** Valid */
        valid: boolean;
    };
    /** ProfileYaml */
    ProfileYaml: {
        /** Yaml */
        yaml: string;
    };
}
