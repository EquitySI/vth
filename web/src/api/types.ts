/** The data shapes the UI reads from `vth` commands (the `data` of each envelope).
 *
 * Maintained by hand. The first version was generated from the REST routes' OpenAPI document,
 * which the UI no longer uses (Spec 28, WEB-03). Add a field here when a command's `data` gains
 * one; the CLI schemas are named `vt.<group>.<name>.v1` and only grow within a version.
 */

export interface components {
    schemas: {
        /** AlphaModel */
        AlphaModel: {
            /** Data */
            data: {
                [key: string]: unknown;
            } | null;
            /**
             * Description
             * @default
             */
            description: string;
            /** Error */
            error: string | null;
            /** File */
            file: string | null;
            /** Name */
            name: string;
            /** Params */
            params: components["schemas"]["ParamModel"][];
            /** Source Hash */
            source_hash: string | null;
        };
        /** AlphaPreview */
        AlphaPreview: {
            /** Name */
            name: string;
            /** Source */
            source: string;
        };
        /** AlphaSource */
        AlphaSource: {
            /** Etag */
            etag: string;
            /** Name */
            name: string;
            /** Path */
            path: string;
            /** Source */
            source: string;
        };
        /** BacktestRequest */
        BacktestRequest: {
            /** Alpha */
            alpha?: string | null;
            /** Config */
            config?: {
                [key: string]: unknown;
            };
            /**
             * Dataset
             * @description blank: the alpha's data recipe is built from the OHLCV store
             */
            dataset?: string | null;
            /** Params */
            params?: {
                [key: string]: unknown;
            };
            /**
             * Profile
             * @default binance_spot
             */
            profile?: string;
            range?: components["schemas"]["DateRange"] | null;
            /** Risk */
            risk?: {
                [key: string]: unknown;
            };
            /**
             * Save
             * @default true
             */
            save?: boolean;
            /** Source */
            source?: string | null;
        };
        /** Body_upload_api_v1_datasets_upload_post */
        Body_upload_api_v1_datasets_upload_post: {
            /** Dataset Id */
            dataset_id: string;
            /** File */
            file: string;
        };
        /** CompareRequest */
        CompareRequest: {
            /**
             * Max Points
             * @default 1500
             */
            max_points?: number;
            /** Run Ids */
            run_ids: string[];
        };
        /** CompletionItem */
        CompletionItem: {
            /**
             * Deprecated
             * @default false
             */
            deprecated: boolean;
            /**
             * Detail
             * @default
             */
            detail: string;
            /**
             * Documentation
             * @default
             */
            documentation: string;
            /** Insert Text */
            insert_text: string;
            /**
             * Insert Text Format
             * @default plain
             */
            insert_text_format: string;
            /** Kind */
            kind: string;
            /** Label */
            label: string;
            /**
             * Sort Text
             * @default
             */
            sort_text: string;
        };
        /** CompletionRequest */
        CompletionRequest: {
            /** Column */
            column: number;
            /** Dataset */
            dataset?: string | null;
            /**
             * Kind
             * @default complete
             */
            kind?: string;
            /** Line */
            line: number;
            /** Source */
            source: string;
            /** Trigger */
            trigger?: string | null;
        };
        /** CompletionResponse */
        CompletionResponse: {
            /** Active Parameter */
            active_parameter: number | null;
            /** Contents */
            contents: string | null;
            /**
             * Elapsed Ms
             * @default 0
             */
            elapsed_ms: number;
            /**
             * Incomplete
             * @default false
             */
            incomplete: boolean;
            /** Items */
            items: components["schemas"]["CompletionItem"][];
            /** Signatures */
            signatures: {
                [key: string]: unknown;
            }[] | null;
        };
        /** DatasetModel */
        DatasetModel: {
            /** End */
            end: string | null;
            /** File */
            file: string;
            /** Fingerprint */
            fingerprint: string | null;
            /** Id */
            id: string;
            /** Interval */
            interval: string | null;
            /**
             * Live
             * @default false
             */
            live: boolean;
            /** Market */
            market: string | null;
            /** Modified */
            modified: string | null;
            /** Problems */
            problems: string[];
            /**
             * Refreshable
             * @default false
             */
            refreshable: boolean;
            /** Rows */
            rows: number | null;
            /** Size Bytes */
            size_bytes: number | null;
            /** Source */
            source: string | null;
            /** Start */
            start: string | null;
            /** Symbols */
            symbols: string[];
            /**
             * Valid
             * @default true
             */
            valid: boolean;
        };
        /** DateRange */
        DateRange: {
            /** From */
            from?: string | null;
            /** Symbols */
            symbols?: string[] | null;
            /** To */
            to?: string | null;
        };
        /** DownloadRequestModel */
        DownloadRequestModel: {
            /** Dataset Id */
            dataset_id: string;
            /** End */
            end?: string | null;
            /**
             * Interval
             * @default 1d
             */
            interval?: string;
            /**
             * Live
             * @description keep the dataset current with a realtime feed once the download ends
             * @default true
             */
            live?: boolean;
            /** Market */
            market: string;
            /**
             * Mode
             * @description 'replace' or 'merge' (upsert on symbol, datetime)
             * @default replace
             */
            mode?: string;
            /**
             * Scale
             * @description multiplies prices (VN30 futures: 100000)
             */
            scale?: number | null;
            /** Source */
            source: string;
            /**
             * Start
             * @description YYYY-MM-DD or ISO datetime (UTC)
             */
            start?: string | null;
            /** Symbols */
            symbols: string[];
        };
        /** DownloadStarted */
        DownloadStarted: {
            /** Dataset Id */
            dataset_id: string;
            /** Job Id */
            job_id: string;
        };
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
        /** FilterModel */
        FilterModel: {
            /** Column */
            column: string;
            /** Op */
            op: string;
            /** Value */
            value?: unknown;
        };
        /** GroupModel */
        GroupModel: {
            /** Count */
            count: number | null;
            /** Id */
            id: string;
            /** Name */
            name: string;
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
        /** LibraryRow */
        LibraryRow: {
            /** Best Sharpe */
            best_sharpe: number | null;
            /** Data */
            data: {
                [key: string]: unknown;
            } | null;
            /** Datasets */
            datasets: string[];
            /**
             * Description
             * @default
             */
            description: string;
            /** Error */
            error: string | null;
            /** File */
            file: string | null;
            last_run: components["schemas"]["RunBrief"] | null;
            /** Metrics */
            metrics: {
                [key: string]: number | null;
            } | null;
            /**
             * Metrics Run
             * @description the run the metrics are from
             */
            metrics_run: string | null;
            /** Modified */
            modified: string | null;
            /** Name */
            name: string;
            /** Params */
            params: components["schemas"]["ParamModel"][];
            /** Profiles */
            profiles: string[];
            /** Runs */
            runs: number;
            /** Source Hash */
            source_hash: string | null;
            /** Succeeded */
            succeeded: number;
        };
        /** LiveStatus */
        LiveStatus: {
            /** Dataset Id */
            dataset_id: string;
            /** Job Id */
            job_id: string | null;
            /** Running */
            running: boolean;
        };
        /** MarketModel */
        MarketModel: {
            /** Currency */
            currency: string;
            /** Default Scale */
            default_scale: number | null;
            /** Description */
            description: string;
            /** Domestic */
            domestic: boolean;
            /** Id */
            id: string;
            /** Intervals */
            intervals: string[];
            /** Kind */
            kind: string;
            /** Name */
            name: string;
            /** Profile */
            profile: string | null;
            /**
             * Suffix
             * @default
             */
            suffix: string;
            /** Timezone */
            timezone: string;
            /** Tradable */
            tradable: boolean;
        };
        /** MergeRequest */
        MergeRequest: {
            /** Columns */
            columns?: string[] | null;
            /** Datasets */
            datasets: string[];
            /** End */
            end?: string | null;
            /**
             * How
             * @default outer
             */
            how?: string;
            /** Keys */
            keys?: string[];
            /**
             * Limit
             * @default 50
             */
            limit?: number;
            /**
             * Mode
             * @description 'union' stacks rows, 'join' adds columns
             * @default union
             */
            mode?: string;
            /**
             * Prefer
             * @default last
             */
            prefer?: string;
            /** Save As */
            save_as?: string | null;
            /** Start */
            start?: string | null;
            /** Symbols */
            symbols?: string[] | null;
        };
        /** MergeResult */
        MergeResult: {
            /** Columns */
            columns: string[];
            /** Conflicts */
            conflicts: number;
            /** Dtypes */
            dtypes: string[];
            /** Rows */
            rows: unknown[][];
            saved: components["schemas"]["DatasetModel"] | null;
            /** Summary */
            summary: {
                [key: string]: unknown;
            };
            /** Total */
            total: number;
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
        /** NewAlpha */
        NewAlpha: {
            /**
             * Data
             * @description the data recipe the alpha's df is built from (see the Alpha data block)
             */
            data?: {
                [key: string]: unknown;
            } | null;
            /** Description */
            description?: string | null;
            /**
             * Name
             * @description blank: a readable random name is chosen
             */
            name?: string | null;
            /**
             * Template
             * @default blank
             */
            template?: string;
        };
        /** OhlcvCatalog */
        OhlcvCatalog: {
            /** Intervals */
            intervals: components["schemas"]["OhlcvCount"][];
            /** Markets */
            markets: components["schemas"]["OhlcvCount"][];
            /** Rows */
            rows: number;
            /** Series */
            series: components["schemas"]["OhlcvSeries"][];
            /** Sources */
            sources: components["schemas"]["OhlcvCount"][];
        };
        /** OhlcvCount */
        OhlcvCount: {
            /** Instruments */
            instruments: number;
            /** Rows */
            rows: number;
            /** Value */
            value: string;
        };
        /** OhlcvDeleteResult */
        OhlcvDeleteResult: {
            /** Removed */
            removed: number;
        };
        /** OhlcvPanelRequest */
        OhlcvPanelRequest: {
            /**
             * Align To
             * @description the instrument whose bar ends are the clock; the others are stamped on it with their latest closed bar
             */
            align_to?: string | null;
            /** End */
            end?: string | null;
            /** Filters */
            filters?: components["schemas"]["FilterModel"][];
            /**
             * Instruments
             * @description exact panel names: BTCUSDT is spot only, BTCUSDT.PERP the perpetual
             */
            instruments?: string[] | null;
            /**
             * Interval
             * @description for a panel: its bar size; finer stored bars are resampled up to it
             */
            interval?: string | null;
            /**
             * Limit
             * @default 50
             */
            limit?: number;
            /** Markets */
            markets?: string[] | null;
            /**
             * Read At
             * @description for a panel: instrument to the stored bar size to read it at
             */
            read_at?: {
                [key: string]: string;
            } | null;
            /** Save As */
            save_as?: string | null;
            /** Sources */
            sources?: string[] | null;
            /** Start */
            start?: string | null;
            /**
             * Symbols
             * @description vendor symbols (BTCUSDT matches every market) or instruments (BTCUSDT.PERP)
             */
            symbols?: string[] | null;
            /** Tolerance Hours */
            tolerance_hours?: number | null;
        };
        /** OhlcvPanelResult */
        OhlcvPanelResult: {
            /** Columns */
            columns: string[];
            /** Dtypes */
            dtypes: string[];
            /** Instruments */
            instruments: components["schemas"]["PanelInstrument"][];
            /** Interval */
            interval: string;
            /** Rows */
            rows: unknown[][];
            saved: components["schemas"]["DatasetModel"] | null;
            /** Total */
            total: number;
        };
        /** OhlcvQueryRequest */
        OhlcvQueryRequest: {
            /** Columns */
            columns?: string[] | null;
            /**
             * Descending
             * @default false
             */
            descending?: boolean;
            /** End */
            end?: string | null;
            /** Filters */
            filters?: components["schemas"]["FilterModel"][];
            /**
             * Instruments
             * @description exact panel names: BTCUSDT is spot only, BTCUSDT.PERP the perpetual
             */
            instruments?: string[] | null;
            /**
             * Interval
             * @description for a panel: its bar size; finer stored bars are resampled up to it
             */
            interval?: string | null;
            /**
             * Limit
             * @default 100
             */
            limit?: number;
            /** Markets */
            markets?: string[] | null;
            /**
             * Offset
             * @default 0
             */
            offset?: number;
            /**
             * Read At
             * @description for a panel: instrument to the stored bar size to read it at
             */
            read_at?: {
                [key: string]: string;
            } | null;
            /** Sort */
            sort?: string | null;
            /** Sources */
            sources?: string[] | null;
            /** Start */
            start?: string | null;
            /**
             * Symbols
             * @description vendor symbols (BTCUSDT matches every market) or instruments (BTCUSDT.PERP)
             */
            symbols?: string[] | null;
        };
        /**
         * OhlcvSelection
         * @description Which bars of the store: every field narrows the selection.
         */
        OhlcvSelection: {
            /** End */
            end?: string | null;
            /** Filters */
            filters?: components["schemas"]["FilterModel"][];
            /**
             * Instruments
             * @description exact panel names: BTCUSDT is spot only, BTCUSDT.PERP the perpetual
             */
            instruments?: string[] | null;
            /**
             * Interval
             * @description for a panel: its bar size; finer stored bars are resampled up to it
             */
            interval?: string | null;
            /** Markets */
            markets?: string[] | null;
            /**
             * Read At
             * @description for a panel: instrument to the stored bar size to read it at
             */
            read_at?: {
                [key: string]: string;
            } | null;
            /** Sources */
            sources?: string[] | null;
            /** Start */
            start?: string | null;
            /**
             * Symbols
             * @description vendor symbols (BTCUSDT matches every market) or instruments (BTCUSDT.PERP)
             */
            symbols?: string[] | null;
        };
        /** OhlcvSeries */
        OhlcvSeries: {
            /** First */
            first: string;
            /** Instrument */
            instrument: string;
            /** Interval */
            interval: string;
            /** Last */
            last: string;
            /** Last Close */
            last_close: number | null;
            /** Market */
            market: string;
            /** Rows */
            rows: number;
            /** Scale */
            scale: number | null;
            /** Source */
            source: string;
            /** Symbol */
            symbol: string;
        };
        /** OhlcvSyncResult */
        OhlcvSyncResult: {
            /** Datasets */
            datasets: string[];
            /** Rows Added */
            rows_added: number;
        };
        /** OptimizationResults */
        OptimizationResults: {
            /** Objective */
            objective: string;
            /** Page */
            page: number;
            /** Page Size */
            page_size: number;
            /** Steps */
            steps: {
                [key: string]: unknown;
            }[];
            /** Total */
            total: number;
        };
        /** OptimizePreview */
        OptimizePreview: {
            /** Alpha */
            alpha: string;
            /** Combinations */
            combinations: number;
            /** Problem */
            problem: string | null;
            /** Sample */
            sample: {
                [key: string]: unknown;
            }[];
        };
        /** OptimizeRequest */
        OptimizeRequest: {
            /** Alpha */
            alpha?: string | null;
            /** Config */
            config?: {
                [key: string]: unknown;
            };
            /**
             * Constraint
             * @description e.g. 'fast < slow'
             */
            constraint?: string | null;
            /**
             * Dataset
             * @description blank: the alpha's data recipe is built from the OHLCV store
             */
            dataset?: string | null;
            /**
             * Grid
             * @description parameter -> list of values, or a spec such as '8..16:2' or '[1,2,3]'
             */
            grid?: {
                [key: string]: unknown;
            };
            /**
             * Max Combos
             * @default 5000
             */
            max_combos?: number;
            /**
             * Min Trades
             * @default 0
             */
            min_trades?: number;
            /**
             * No Split
             * @default false
             */
            no_split?: boolean;
            /**
             * Objective
             * @default sharpe_ratio
             */
            objective?: string;
            /**
             * Profile
             * @default binance_spot
             */
            profile?: string;
            range?: components["schemas"]["DateRange"] | null;
            /** Risk */
            risk?: {
                [key: string]: unknown;
            };
            /** Source */
            source?: string | null;
            /**
             * Test Frac
             * @default 0.3
             */
            test_frac?: number;
            /** Test Start */
            test_start?: string | null;
        };
        /** PanelInstrument */
        PanelInstrument: {
            /** Clock */
            clock: boolean;
            /** First */
            first: string;
            /** Instrument */
            instrument: string;
            /** Last */
            last: string;
            /** Market */
            market: string;
            /** Panel Rows */
            panel_rows: number | null;
            /**
             * Read At
             * @description the stored bar size it was read at
             */
            read_at: string;
            /**
             * Resampled
             * @description true when read_at is finer than the panel's bar size
             */
            resampled: boolean;
            /** Rows */
            rows: number;
            /** Source */
            source: string;
            /**
             * Stamped
             * @description true when read_at is coarser: its latest closed bar is stamped on the clock
             * @default false
             */
            stamped: boolean;
        };
        /** ParamModel */
        ParamModel: {
            /** Choices */
            choices: unknown[] | null;
            /** Default */
            default: unknown;
            /** Name */
            name: string;
            /** Type */
            type: string;
        };
        /** PoolCurve */
        PoolCurve: {
            /** Annual Return */
            annual_return: number | null;
            /** Curve */
            curve: (number | null)[];
            /** Days */
            days: number;
            /** End */
            end: string | null;
            /** Mdd */
            mdd: number;
            /** Sharpe */
            sharpe: number | null;
            /** Start */
            start: string | null;
            /** Total Return */
            total_return: number;
        };
        /** PoolMember */
        PoolMember: {
            /** Alpha */
            alpha: string;
            /** Days */
            days: number;
            /** Mean Abs Corr */
            mean_abs_corr: number | null;
            /** Run */
            run: string;
            /** Sharpe */
            sharpe: number | null;
            /** Total Return */
            total_return: number;
        };
        /** PoolRequest */
        PoolRequest: {
            /** Alphas */
            alphas: string[];
            /**
             * Runs
             * @description alpha to run id; default is the latest successful backtest
             */
            runs?: {
                [key: string]: string;
            } | null;
            /**
             * Suggest
             * @default true
             */
            suggest?: boolean;
        };
        /** PoolResult */
        PoolResult: {
            /** Alphas */
            alphas: string[];
            /**
             * Candidates
             * @default 0
             */
            candidates: number;
            /** Counts */
            counts: number[][];
            /** Curves */
            curves: {
                [key: string]: (number | null)[];
            };
            /** Dates */
            dates: string[];
            /** Matrix */
            matrix: (number | null)[][];
            /** Members */
            members: components["schemas"]["PoolMember"][];
            /** Missing */
            missing: string[];
            pool: components["schemas"]["PoolCurve"];
            /** Runs */
            runs: {
                [key: string]: string;
            };
            /** Suggestions */
            suggestions: components["schemas"]["PoolSuggestion"][];
        };
        /** PoolSuggestion */
        PoolSuggestion: {
            /** Alpha */
            alpha: string;
            /** Max Corr */
            max_corr: number | null;
            /** Mean Abs Corr */
            mean_abs_corr: number | null;
            /** Pool Corr */
            pool_corr: number | null;
            /** Run */
            run: string;
            /** Sharpe */
            sharpe: number | null;
            /** Total Return */
            total_return: number | null;
        };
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
        /** QueryRequest */
        QueryRequest: {
            /** Columns */
            columns?: string[] | null;
            /**
             * Descending
             * @default false
             */
            descending?: boolean;
            /** End */
            end?: string | null;
            /** Filters */
            filters?: components["schemas"]["FilterModel"][];
            /**
             * Limit
             * @default 100
             */
            limit?: number;
            /**
             * Offset
             * @default 0
             */
            offset?: number;
            /** Sort */
            sort?: string | null;
            /** Start */
            start?: string | null;
            /** Symbols */
            symbols?: string[] | null;
        };
        /** QueryResult */
        QueryResult: {
            /** Columns */
            columns: string[];
            /** Dtypes */
            dtypes: string[];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /** Rows */
            rows: unknown[][];
            /** Total */
            total: number;
        };
        /** QuoteModel */
        QuoteModel: {
            /** At */
            at: string | null;
            /** Change Pct */
            change_pct: number;
            /** Price */
            price: number;
            /** Session */
            session: string;
            /** Symbol */
            symbol: string;
            /** Volume */
            volume: number;
        };
        /** RunBrief */
        RunBrief: {
            /** Created */
            created: string;
            /** Dataset */
            dataset: string | null;
            /** Id */
            id: string;
            /** Profile */
            profile: string | null;
            /** State */
            state: string;
        };
        /** RunList */
        RunList: {
            /** Page */
            page: number;
            /** Page Size */
            page_size: number;
            /** Runs */
            runs: components["schemas"]["RunModel"][];
            /** Total */
            total: number;
        };
        /** RunModel */
        RunModel: {
            /** Alpha */
            alpha: string | null;
            /** Created */
            created: string;
            /** Dataset */
            dataset: string | null;
            /** Dataset Fingerprint */
            dataset_fingerprint: string | null;
            /** Diagnostics */
            diagnostics: {
                [key: string]: unknown;
            } | null;
            /** Duration Ms */
            duration_ms: number | null;
            /** Error */
            error: string | null;
            /** Events */
            events: unknown[] | null;
            /** Id */
            id: string;
            /** Kind */
            kind: string;
            /** Metrics */
            metrics: {
                [key: string]: unknown;
            } | null;
            /** Profile */
            profile: string | null;
            /** Request */
            request: {
                [key: string]: unknown;
            };
            /** Source Hash */
            source_hash: string | null;
            /** State */
            state: string;
        };
        /** SampleRequest */
        SampleRequest: {
            /**
             * Bars
             * @default 1500
             */
            bars?: number;
            /**
             * Dataset Id
             * @default sample_panel
             */
            dataset_id?: string;
            /**
             * Interval
             * @default 60m
             */
            interval?: string;
            /**
             * Seed
             * @default 7
             */
            seed?: number;
            /**
             * Symbols
             * @default 5
             */
            symbols?: number;
        };
        /** SaveResult */
        SaveResult: {
            /** Diagnostics */
            diagnostics: {
                [key: string]: unknown;
            }[];
            /** Etag */
            etag: string;
            /** Import Error */
            import_error: string | null;
            /** Name */
            name: string;
        };
        /** SaveSource */
        SaveSource: {
            /** Source */
            source: string;
        };
        /** SourceModel */
        SourceModel: {
            /** Description */
            description: string;
            /** Id */
            id: string;
            /** Markets */
            markets: components["schemas"]["MarketModel"][];
            /** Name */
            name: string;
            /** Notes */
            notes: string[];
        };
        /** SuggestedName */
        SuggestedName: {
            /** Name */
            name: string;
        };
        /** SymbolModel */
        SymbolModel: {
            /** Exchange */
            exchange: string;
            /** Kind */
            kind: string;
            /** Name */
            name: string;
            /** Symbol */
            symbol: string;
            /** Tradable */
            tradable: boolean;
        };
        /** ValidateRequest */
        ValidateRequest: {
            /** Dataset */
            dataset?: string | null;
            /** Source */
            source: string;
        };
        /** ValidateResponse */
        ValidateResponse: {
            /** Diagnostics */
            diagnostics: {
                [key: string]: unknown;
            }[];
        };
        /** ValueCount */
        ValueCount: {
            /** Count */
            count: number;
            /** Value */
            value: unknown;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
