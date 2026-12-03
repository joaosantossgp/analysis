-- A cvm_financials.db written by CVMAnalytics v0.31.0 (schema version 2): CVM data only in the tables of that
-- schema (financial_reports, qa_logs, ...) plus analyst work. Made on 2026-12-03 (#728) by running the v0.31.0
-- tag's own code (init_db_tables, ExcelMappingRepository, ModelResolver, RefreshJobRepository) on an empty file
-- and dumping it (sqlite3 iterdump). Loaded by tests/financial_rows.py::load_v0_31_0_database. Do not edit.
BEGIN TRANSACTION;
CREATE TABLE accounts (
        id               INTEGER PRIMARY KEY,
        statement        TEXT NOT NULL CHECK (statement IN ('BPA', 'BPP', 'DRE', 'DFC')),
        cd_conta         TEXT NOT NULL,
        description      TEXT NOT NULL,
        description_norm TEXT NOT NULL,
        UNIQUE (statement, cd_conta, description)
    ) STRICT;
CREATE TABLE app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
INSERT INTO "app_settings" VALUES('data_update_start_year','2018','x');
INSERT INTO "app_settings" VALUES('refresh_worker_status','"idle"','x');
CREATE TABLE b3_classification_refresh_log (
            started_at  TEXT NOT NULL,
            finished_at TEXT NOT NULL,
            requested   INTEGER NOT NULL,
            succeeded   INTEGER NOT NULL,
            not_listed  INTEGER NOT NULL,
            failed      INTEGER NOT NULL,
            errors      TEXT
        );
INSERT INTO "b3_classification_refresh_log" VALUES('a','b',2,1,0,1,NULL);
CREATE TABLE companies (
            cd_cvm          INTEGER PRIMARY KEY,
            company_name    TEXT NOT NULL,
            nome_comercial  TEXT,
            cnpj            TEXT,
            setor_cvm       TEXT,
            gics_sector     TEXT,
            gics_sector_slug TEXT,
            gics_industry_group TEXT,
            gics_industry   TEXT,
            gics_sub_industry TEXT,
            company_type    TEXT NOT NULL DEFAULT 'comercial',
            ticker_b3       TEXT,
            coverage_rank   INTEGER,
            is_active       INTEGER NOT NULL DEFAULT 1,
            updated_at      TEXT NOT NULL
        , gics_sub_industry_code TEXT, classification_origin TEXT);
INSERT INTO "companies" VALUES(1234,'MAPPING CO',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'comercial',NULL,NULL,1,'x',NULL,NULL);
INSERT INTO "companies" VALUES(5678,'OTHER CO',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'comercial',NULL,NULL,1,'x',NULL,NULL);
CREATE TABLE company_b3_classification (
            cd_cvm             INTEGER PRIMARY KEY,
            b3_sector          TEXT,
            b3_subsector       TEXT,
            b3_segment         TEXT,
            raw_classification TEXT,
            source_url         TEXT NOT NULL,
            fetched_at         TEXT NOT NULL
        );
INSERT INTO "company_b3_classification" VALUES(1234,'Utilidade Pública','Energia Elétrica','Energia Elétrica','raw','https://b3','2026-11-01');
CREATE TABLE company_classification_curated (
            cd_cvm              INTEGER PRIMARY KEY,
            sub_industry_code   TEXT,
            unclassified_reason TEXT,
            basis               TEXT,
            confidence          TEXT,
            rationale           TEXT,
            evidence_url        TEXT,
            review_status       TEXT,
            reviewer            TEXT,
            review_date         TEXT,
            proposed_by         TEXT,
            gics_version        TEXT,
            dataset_sha256      TEXT NOT NULL,
            loaded_at           TEXT NOT NULL
        );
INSERT INTO "company_classification_curated" VALUES(1234,'55105010',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'sha','2026-11-01');
CREATE TABLE company_classification_user (
            cd_cvm               INTEGER PRIMARY KEY,
            sub_industry_code    TEXT NOT NULL,
            curated_code_at_edit TEXT,
            edited_at            TEXT NOT NULL
        );
INSERT INTO "company_classification_user" VALUES(5678,'55105010',NULL,'2026-11-02');
CREATE TABLE company_financial_directory_mart (
            cd_cvm INTEGER PRIMARY KEY,
            company_name TEXT,
            ticker_b3 TEXT,
            gics_sector TEXT,
            company_type TEXT,
            has_financial_data INTEGER NOT NULL DEFAULT 0,
            financial_row_count INTEGER NOT NULL DEFAULT 0,
            first_year INTEGER,
            latest_year INTEGER,
            latest_period_label TEXT,
            latest_period_type TEXT,
            complete_period_count INTEGER NOT NULL DEFAULT 0,
            rebuilt_at TEXT NOT NULL,
            build_version TEXT NOT NULL
        );
CREATE TABLE company_financial_period_mart (
            cd_cvm INTEGER NOT NULL,
            report_year INTEGER NOT NULL,
            period_label TEXT NOT NULL,
            period_type TEXT NOT NULL,
            quarter INTEGER,
            has_bpa INTEGER NOT NULL DEFAULT 0,
            has_bpp INTEGER NOT NULL DEFAULT 0,
            has_dre INTEGER NOT NULL DEFAULT 0,
            has_dfc INTEGER NOT NULL DEFAULT 0,
            is_complete_standard_period INTEGER NOT NULL DEFAULT 0,
            source_row_count INTEGER NOT NULL DEFAULT 0,
            first_source_report_id INTEGER,
            last_source_report_id INTEGER,
            rebuilt_at TEXT NOT NULL,
            build_version TEXT NOT NULL,
            PRIMARY KEY (cd_cvm, report_year, period_label)
        );
CREATE TABLE company_kpi_account_mart (
            cd_cvm INTEGER NOT NULL,
            report_year INTEGER NOT NULL,
            period_label TEXT NOT NULL,
            statement_type TEXT NOT NULL,
            cd_conta TEXT NOT NULL,
            value REAL,
            source_row_count INTEGER NOT NULL DEFAULT 0,
            first_source_report_id INTEGER,
            last_source_report_id INTEGER,
            rebuilt_at TEXT NOT NULL,
            build_version TEXT NOT NULL,
            PRIMARY KEY (cd_cvm, report_year, period_label, statement_type, cd_conta)
        );
CREATE TABLE company_refresh_status (
                cd_cvm INTEGER PRIMARY KEY,
                company_name TEXT,
                source_scope TEXT NOT NULL DEFAULT 'local',
                last_attempt_at TEXT,
                last_success_at TEXT,
                last_status TEXT,
                last_error TEXT,
                last_start_year INTEGER,
                last_end_year INTEGER,
                last_rows_inserted INTEGER,
                updated_at TEXT,
                job_id TEXT,
                stage TEXT,
                queue_position INTEGER,
                progress_current INTEGER,
                progress_total INTEGER,
                progress_message TEXT,
                started_at TEXT,
                heartbeat_at TEXT,
                finished_at TEXT,
                read_model_updated_at TEXT
            , ignored INTEGER NOT NULL DEFAULT 0, ignored_at TEXT, ignored_reason TEXT);
INSERT INTO "company_refresh_status" VALUES(1234,'MAPPING CO','on_demand','2026-12-03T13:12:24.249174+00:00','2026-12-03T13:12:24.252934+00:00','success',NULL,2024,2024,3,'2026-12-03T13:12:24.253912+00:00','ccb9eb4b19364a1aa36de2d08dbf72f8',NULL,NULL,1,1,'done','2026-12-03T13:12:24.251594+00:00','2026-12-03T13:12:24.252934+00:00','2026-12-03T13:12:24.252934+00:00','2026-12-03T13:12:24.252934+00:00',0,NULL,NULL);
INSERT INTO "company_refresh_status" VALUES(9512,'DELISTED CO','local',NULL,NULL,NULL,NULL,NULL,NULL,NULL,'x',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,1,'2026-10-01','Delisted');
CREATE TABLE company_universe (
                cd_cvm INTEGER NOT NULL,
                ticker TEXT,
                company_name TEXT NOT NULL,
                market_cap REAL,
                market_cap_rank INTEGER,
                source TEXT NOT NULL,
                source_date TEXT,
                selected_preset TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (selected_preset, cd_cvm)
            );
INSERT INTO "company_universe" VALUES(1234,'MAPP3','MAPPING CO',1500000000.0,1,'yahoo','2026-11-01','all','x','x');
CREATE TABLE company_views (
            cd_cvm         INTEGER PRIMARY KEY REFERENCES companies(cd_cvm) ON DELETE CASCADE,
            view_count     INTEGER NOT NULL DEFAULT 0,
            last_viewed_at TEXT NOT NULL
        );
INSERT INTO "company_views" VALUES(1234,7,'2026-11-02');
CREATE TABLE coverage_capacity_scenarios (
                id TEXT PRIMARY KEY,
                universe_id TEXT NOT NULL,
                name TEXT NOT NULL,
                available_hours REAL NOT NULL,
                tier_weights_json TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (universe_id) REFERENCES coverage_universes(id) ON DELETE CASCADE
            );
INSERT INTO "coverage_capacity_scenarios" VALUES('s1','u1','Base',40.0,'{}',1);
CREATE TABLE coverage_checklists (
                universe_id TEXT NOT NULL,
                cd_cvm INTEGER NOT NULL,
                item_key TEXT NOT NULL,
                is_completed INTEGER NOT NULL DEFAULT 0,
                completed_at TEXT,
                comments TEXT,
                PRIMARY KEY (universe_id, cd_cvm, item_key),
                FOREIGN KEY (universe_id, cd_cvm) REFERENCES universe_companies(universe_id, cd_cvm) ON DELETE CASCADE
            );
INSERT INTO "coverage_checklists" VALUES('u1',1234,'model',1,'x','done');
CREATE TABLE coverage_decision_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                universe_id TEXT NOT NULL,
                cd_cvm INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                previous_value TEXT,
                new_value TEXT,
                rationale TEXT NOT NULL,
                author TEXT,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (universe_id) REFERENCES coverage_universes(id) ON DELETE CASCADE
            );
INSERT INTO "coverage_decision_history" VALUES(1,'u1',1234,'tier',NULL,'core','why',NULL,'x');
CREATE TABLE coverage_universes (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                purpose TEXT,
                analysis_type TEXT NOT NULL,
                benchmark TEXT,
                status TEXT NOT NULL,
                assumptions_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
INSERT INTO "coverage_universes" VALUES('u1','Utilities','Long book','fundamental',NULL,'active','{"wacc": 0.11}','x','x');
CREATE TABLE data_update_runs (
        id              INTEGER PRIMARY KEY,
        kind            TEXT NOT NULL CHECK (kind IN ('company_import')),
        source_scope    TEXT,
        start_year      INTEGER,
        end_year        INTEGER,
        state           TEXT NOT NULL CHECK (state IN ('running', 'succeeded', 'failed')),
        requested_at    TEXT NOT NULL,
        started_at      TEXT,
        finished_at     TEXT,
        error_message   TEXT,
        companies_total INTEGER,
        companies_done  INTEGER
    ) STRICT;
CREATE TABLE excel_mapping_aliases (
                target_id TEXT NOT NULL,
                normalized_phrase TEXT NOT NULL,
                match_type TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'global',
                PRIMARY KEY (target_id, normalized_phrase)
            );
INSERT INTO "excel_mapping_aliases" VALUES('DRE:3.01','receita liquida','positive','global');
INSERT INTO "excel_mapping_aliases" VALUES('DRE:3.01','receita financeira','negative','global');
CREATE TABLE excel_mapping_company_defaults (
                cd_cvm INTEGER PRIMARY KEY,
                preset_id TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
INSERT INTO "excel_mapping_company_defaults" VALUES(1234,'user:87b4798fd952462b8c6fbbac3e188e55','2026-12-03T13:12:24.247673+00:00');
CREATE TABLE excel_mapping_entries (
                preset_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                target_label TEXT NOT NULL,
                group_name TEXT NOT NULL,
                statement_type TEXT NOT NULL,
                display_order INTEGER NOT NULL,
                indent_level INTEGER NOT NULL DEFAULT 0,
                required INTEGER NOT NULL DEFAULT 0,
                operation TEXT NOT NULL,
                is_subtotal INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (preset_id, target_id)
            );
INSERT INTO "excel_mapping_entries" VALUES('user:87b4798fd952462b8c6fbbac3e188e55','DRE:3.01','Net revenue','Income Statement','DRE',0,0,1,'sum_with_sign',0);
INSERT INTO "excel_mapping_entries" VALUES('user:87b4798fd952462b8c6fbbac3e188e55','BPA:1','Total assets','Balance Sheet','BPA',1,0,0,'direct',1);
INSERT INTO "excel_mapping_entries" VALUES('user:b18fb758286047438c4ee708a6a407fe','DRE:3.01','Net revenue','Income Statement','DRE',0,0,1,'sum_with_sign',0);
INSERT INTO "excel_mapping_entries" VALUES('user:b18fb758286047438c4ee708a6a407fe','BPA:1','Total assets','Balance Sheet','BPA',1,0,0,'direct',1);
CREATE TABLE excel_mapping_overrides (
                company_id INTEGER NOT NULL,
                target_id TEXT NOT NULL,
                period_label TEXT NOT NULL,
                source_code TEXT NOT NULL,
                source_desc TEXT,
                sign INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (company_id, target_id, period_label)
            );
INSERT INTO "excel_mapping_overrides" VALUES(1234,'DRE:3.01','2024','3.03','label',1,'2026-12-03T13:12:24.248090');
INSERT INTO "excel_mapping_overrides" VALUES(1234,'DRE:3.01','3Q24','3.05','label',-1,'2026-12-03T13:12:24.248340');
INSERT INTO "excel_mapping_overrides" VALUES(1234,'DRE:3.01','GLOBAL','3.01','label',1,'2026-12-03T13:12:24.248504');
INSERT INTO "excel_mapping_overrides" VALUES(5678,'BPA:1','1Q25','1.01',NULL,1,'2026-12-03T13:12:24.248640');
CREATE TABLE excel_mapping_presets (
                preset_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                origin TEXT NOT NULL,
                default_mapping_version TEXT NOT NULL,
                sector_tags TEXT NOT NULL DEFAULT '[]',
                notes TEXT,
                validation_status TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
INSERT INTO "excel_mapping_presets" VALUES('user:87b4798fd952462b8c6fbbac3e188e55','First',NULL,'user','model-mapping-v1','["Utilities"]','analyst note',NULL,'2026-12-03T13:12:24.243991+00:00','2026-12-03T13:12:24.243991+00:00');
INSERT INTO "excel_mapping_presets" VALUES('user:b18fb758286047438c4ee708a6a407fe','Second',NULL,'user','model-mapping-v1','["Utilities"]','analyst note',NULL,'2026-12-03T13:12:24.246194+00:00','2026-12-03T13:12:24.246194+00:00');
CREATE TABLE excel_mapping_sources (
                preset_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                statement_type TEXT NOT NULL,
                line_id_base TEXT NOT NULL,
                cd_conta TEXT,
                label_snapshot TEXT,
                sign INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (preset_id, target_id, position)
            );
INSERT INTO "excel_mapping_sources" VALUES('user:87b4798fd952462b8c6fbbac3e188e55','DRE:3.01',0,'DRE','3.01','3.01','Receita',1);
INSERT INTO "excel_mapping_sources" VALUES('user:87b4798fd952462b8c6fbbac3e188e55','DRE:3.01',1,'DRE','3.02','3.02','Custo',-1);
INSERT INTO "excel_mapping_sources" VALUES('user:87b4798fd952462b8c6fbbac3e188e55','BPA:1',0,'BPA','1',NULL,NULL,1);
INSERT INTO "excel_mapping_sources" VALUES('user:b18fb758286047438c4ee708a6a407fe','DRE:3.01',0,'DRE','3.01','3.01','Receita',1);
INSERT INTO "excel_mapping_sources" VALUES('user:b18fb758286047438c4ee708a6a407fe','DRE:3.01',1,'DRE','3.02','3.02','Custo',1);
INSERT INTO "excel_mapping_sources" VALUES('user:b18fb758286047438c4ee708a6a407fe','BPA:1',0,'BPA','1',NULL,NULL,1);
CREATE TABLE financial_mart_builds (
            mart_name TEXT PRIMARY KEY,
            build_version TEXT NOT NULL,
            rebuilt_at TEXT NOT NULL,
            source_table TEXT NOT NULL,
            source_row_count INTEGER,
            source_max_report_id INTEGER,
            source_min_year INTEGER,
            source_max_year INTEGER,
            row_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            error_message TEXT,
            metadata_json TEXT
        );
CREATE TABLE financial_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            "COMPANY_NAME" TEXT,
            "CD_CVM" INTEGER,
            "COMPANY_TYPE" TEXT,
            "STATEMENT_TYPE" TEXT,
            "REPORT_YEAR" INTEGER,
            "PERIOD_LABEL" TEXT,
            "LINE_ID_BASE" TEXT,
            "CD_CONTA" TEXT,
            "DS_CONTA" TEXT,
            "STANDARD_NAME" TEXT,
            "QA_CONFLICT" BOOLEAN,
            "VL_CONTA" REAL,
            UNIQUE("CD_CVM", "STATEMENT_TYPE", "PERIOD_LABEL", "LINE_ID_BASE")
        );
INSERT INTO "financial_reports" VALUES(1,'MAPPING CO',1234,'comercial','DRE',2024,'2024','3.01','3.01','Receita','Receita Liquida',0,100.0);
INSERT INTO "financial_reports" VALUES(2,'MAPPING CO',1234,'comercial','DRE',2024,'3Q24','3.01','3.01','Receita','Receita Liquida',0,70.0);
INSERT INTO "financial_reports" VALUES(3,'MAPPING CO',1234,'comercial','BPA',2024,'2024','1','1','Ativo Total','Ativo Total',0,900.0);
CREATE TABLE financial_source_observations (
            observation_id TEXT PRIMARY KEY,
            cd_cvm INTEGER NOT NULL,
            statement_type TEXT NOT NULL,
            report_year INTEGER,
            payload_json TEXT NOT NULL,
            imported_at TEXT NOT NULL
        );
INSERT INTO "financial_source_observations" VALUES('ab',1234,'DRE',2024,'{"VL_CONTA": 100.0}','x');
CREATE TABLE financial_value_inputs (
        value_id       INTEGER NOT NULL REFERENCES financial_values (id) ON DELETE CASCADE,
        position       INTEGER NOT NULL,
        observation_id INTEGER NOT NULL REFERENCES source_observations (id),
        PRIMARY KEY (value_id, position)
    ) STRICT, WITHOUT ROWID;
CREATE TABLE financial_value_lineage (
            cd_cvm INTEGER NOT NULL,
            statement_type TEXT NOT NULL,
            report_year INTEGER NOT NULL,
            period_label TEXT NOT NULL,
            line_id_base TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            PRIMARY KEY(cd_cvm, statement_type, period_label, line_id_base)
        );
INSERT INTO "financial_value_lineage" VALUES(1234,'DRE',2024,'2024','3.01','{"status": "reported"}');
CREATE TABLE financial_values (
        id                    INTEGER PRIMARY KEY,
        cd_cvm                INTEGER NOT NULL REFERENCES companies (cd_cvm),
        basis                 TEXT NOT NULL CHECK (basis IN ('consolidated', 'individual')),
        statement             TEXT NOT NULL CHECK (statement IN ('BPA', 'BPP', 'DRE', 'DFC')),
        fiscal_year           INTEGER NOT NULL,
        period                TEXT NOT NULL CHECK (period IN ('Q1', 'Q2', 'Q3', 'Q4', 'FY')),
        line_id               TEXT NOT NULL,
        account_id            INTEGER NOT NULL REFERENCES accounts (id),
        standard_name         TEXT,
        value                 REAL,
        unit                  TEXT,
        status                TEXT NOT NULL CHECK (status IN ('reported', 'calculated', 'unavailable')),
        formula               TEXT,
        source_observation_id INTEGER REFERENCES source_observations (id),
        import_run_id         INTEGER NOT NULL REFERENCES data_update_runs (id),
        UNIQUE (cd_cvm, basis, statement, fiscal_year, period, line_id),
        CHECK ((status = 'unavailable') = (value IS NULL)),
        CHECK ((status = 'reported') = (source_observation_id IS NOT NULL)),
        CHECK ((status = 'calculated') = (formula IS NOT NULL)),
        CHECK (status = 'unavailable' OR unit IS NOT NULL)
    ) STRICT;
CREATE TABLE gics_sub_industries (
        code                TEXT PRIMARY KEY,
        name                TEXT NOT NULL,
        industry_code       TEXT NOT NULL,
        industry_name       TEXT NOT NULL,
        industry_group_code TEXT NOT NULL,
        industry_group_name TEXT NOT NULL,
        sector_code         TEXT NOT NULL,
        sector_name         TEXT NOT NULL,
        sector_slug         TEXT NOT NULL,
        gics_version        TEXT NOT NULL
    ) STRICT;
INSERT INTO "gics_sub_industries" VALUES('55105010','Renewable Electricity','551050','Independent Power','5510','Utilities','55','Utilities','utilities','2023');
CREATE TABLE market_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cd_cvm INTEGER NOT NULL,
                ticker TEXT NOT NULL,
                date TEXT NOT NULL,
                open REAL,
                high REAL,
                low REAL,
                close REAL,
                adjusted_close REAL,
                volume REAL,
                dividend REAL DEFAULT 0.0,
                split_ratio REAL DEFAULT 1.0,
                source TEXT,
                provider_status TEXT,
                downloaded_at TEXT,
                UNIQUE(cd_cvm, ticker, date)
            );
INSERT INTO "market_history" VALUES(1,1234,'MAPP3','2026-11-01',NULL,NULL,NULL,10.25,NULL,NULL,0.0,1.0,NULL,NULL,NULL);
CREATE TABLE qa_event_inputs (
        event_id       INTEGER NOT NULL REFERENCES qa_events (id) ON DELETE CASCADE,
        position       INTEGER NOT NULL,
        observation_id INTEGER NOT NULL REFERENCES source_observations (id),
        PRIMARY KEY (event_id, position)
    ) STRICT, WITHOUT ROWID;
CREATE TABLE qa_event_periods (
        event_id      INTEGER NOT NULL REFERENCES qa_events (id) ON DELETE CASCADE,
        fiscal_year   INTEGER NOT NULL,
        period        TEXT NOT NULL CHECK (period IN ('Q1', 'Q2', 'Q3', 'Q4', 'FY')),
        missing_input TEXT,
        PRIMARY KEY (event_id, fiscal_year, period)
    ) STRICT, WITHOUT ROWID;
CREATE TABLE qa_events (
        id            INTEGER PRIMARY KEY,
        cd_cvm        INTEGER NOT NULL REFERENCES companies (cd_cvm),
        basis         TEXT NOT NULL CHECK (basis IN ('consolidated', 'individual')),
        statement     TEXT NOT NULL CHECK (statement IN ('BPA', 'BPP', 'DRE', 'DFC')),
        type          TEXT NOT NULL CHECK (type IN (
            'ACCOUNT_IDENTITY_AMBIGUOUS', 'UNIT_UNAVAILABLE', 'SOURCE_OBSERVATION_AMBIGUOUS',
            'MISSING_OBSERVATION', 'NON_ADDITIVE_PERIOD', 'MISSING_PREDECESSOR', 'DFC_VALIDATION_FAILED')),
        line_id       TEXT,
        account_id    INTEGER REFERENCES accounts (id),
        unit          TEXT,
        expected      REAL,
        actual        REAL,
        difference    REAL,
        import_run_id INTEGER NOT NULL REFERENCES data_update_runs (id)
    ) STRICT;
CREATE TABLE qa_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            "COMPANY_NAME" TEXT,
            "CD_CVM" INTEGER,
            "ERROR_TYPE" TEXT,
            "STATEMENT_TYPE" TEXT,
            "PERIOD" TEXT,
            "LINE_ID_BASE" TEXT,
            "CD_CONTA" TEXT,
            "DESCRIPTION" TEXT,
            "ACTION" TEXT
        , "REPORT_YEAR" INTEGER, "DETAILS_JSON" TEXT);
INSERT INTO "qa_logs" VALUES(1,'MAPPING CO',1234,'MISSING_OBSERVATION','DRE','1Q24',NULL,NULL,NULL,NULL,2024,'{}');
CREATE TABLE refresh_job_enqueue_counter (
                counter_key TEXT PRIMARY KEY,
                last_value BIGINT NOT NULL
            );
INSERT INTO "refresh_job_enqueue_counter" VALUES('refresh_jobs',1);
CREATE TABLE refresh_jobs (
                id TEXT PRIMARY KEY,
                cd_cvm INTEGER NOT NULL,
                company_name TEXT,
                source_scope TEXT NOT NULL DEFAULT 'on_demand',
                start_year INTEGER NOT NULL,
                end_year INTEGER NOT NULL,
                state TEXT NOT NULL,
                stage TEXT,
                requested_at TEXT NOT NULL,
                enqueue_sequence BIGINT NOT NULL DEFAULT 0,
                started_at TEXT,
                heartbeat_at TEXT,
                finished_at TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                worker_id TEXT,
                error_message TEXT,
                progress_current INTEGER,
                progress_total INTEGER,
                progress_message TEXT,
                baseline_read_model_fingerprint TEXT,
                baseline_readable_years_count INTEGER,
                baseline_latest_readable_year INTEGER
            );
INSERT INTO "refresh_jobs" VALUES('ccb9eb4b19364a1aa36de2d08dbf72f8',1234,'MAPPING CO','on_demand',2024,2024,'success',NULL,'2026-12-03T13:12:24.249174+00:00',1,'2026-12-03T13:12:24.251594+00:00','2026-12-03T13:12:24.252934+00:00','2026-12-03T13:12:24.252934+00:00',1,'w1',NULL,1,1,'done','5aa92cf282294df3a672bd11e9355e7d5b0d4ffdb8f8c596bfd592fa711600cb',1,2024);
CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL);
INSERT INTO "schema_migrations" VALUES(1,'baseline','2026-12-03T13:12:24+00:00');
INSERT INTO "schema_migrations" VALUES(2,'financial_tables','2026-12-03T13:12:24+00:00');
CREATE TABLE source_files (
        id                           INTEGER PRIMARY KEY,
        filing_kind                  TEXT NOT NULL CHECK (filing_kind IN ('DFP', 'ITR')),
        fiscal_year                  INTEGER NOT NULL,
        member_name                  TEXT NOT NULL,
        zip_name                     TEXT NOT NULL,
        source_url                   TEXT NOT NULL,
        zip_sha256                   TEXT NOT NULL,
        zip_size_bytes               INTEGER NOT NULL,
        downloaded_at                TEXT NOT NULL,
        downloaded_at_is_import_time INTEGER NOT NULL CHECK (downloaded_at_is_import_time IN (0, 1)),
        UNIQUE (member_name, zip_sha256)
    ) STRICT;
CREATE TABLE source_observations (
        id                INTEGER PRIMARY KEY,
        content_hash      BLOB NOT NULL UNIQUE CHECK (length(content_hash) = 32),
        cd_cvm            INTEGER NOT NULL REFERENCES companies (cd_cvm),
        source_file_id    INTEGER NOT NULL REFERENCES source_files (id),
        account_id        INTEGER NOT NULL REFERENCES accounts (id),
        basis             TEXT NOT NULL CHECK (basis IN ('consolidated', 'individual')),
        filing_version    INTEGER NOT NULL,
        reference_date    TEXT NOT NULL,
        period_start      TEXT,
        period_end        TEXT NOT NULL,
        fiscal_year       INTEGER NOT NULL,
        raw_value         TEXT NOT NULL,
        value             REAL,
        currency          TEXT,
        scale             TEXT,
        group_label       TEXT,
        is_fixed          INTEGER CHECK (is_fixed IN (0, 1)),
        first_imported_at TEXT NOT NULL
    ) STRICT;
CREATE TABLE universe_companies (
                universe_id TEXT NOT NULL,
                cd_cvm INTEGER NOT NULL,
                tier TEXT NOT NULL,
                manual_score_override REAL,
                owner_analyst TEXT,
                holding_pct REAL DEFAULT 0.0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (universe_id, cd_cvm),
                FOREIGN KEY (universe_id) REFERENCES coverage_universes(id) ON DELETE CASCADE
            );
INSERT INTO "universe_companies" VALUES('u1',1234,'core',NULL,'analyst',0.0,'x');
CREATE INDEX idx_financial_sources_company_year
        ON financial_source_observations(cd_cvm, report_year, statement_type)
    ;
CREATE INDEX idx_crs_status
            ON company_refresh_status(last_status)
            ;
CREATE INDEX idx_crs_job_id
            ON company_refresh_status(job_id)
            ;
CREATE INDEX idx_refresh_jobs_state_requested_at
            ON refresh_jobs(state, requested_at)
            ;
CREATE INDEX idx_refresh_jobs_state_requested_at_sequence
            ON refresh_jobs(state, requested_at, enqueue_sequence, id)
            ;
CREATE UNIQUE INDEX idx_refresh_jobs_active_cd_cvm
            ON refresh_jobs(cd_cvm)
            WHERE state IN ('queued', 'running')
            ;
CREATE INDEX idx_company_universe_preset_rank
            ON company_universe(selected_preset, market_cap_rank)
            ;
CREATE INDEX idx_excel_mapping_presets_name
            ON excel_mapping_presets(name)
            ;
CREATE INDEX idx_excel_mapping_sources_line
            ON excel_mapping_sources(statement_type, line_id_base)
            ;
CREATE INDEX idx_excel_mapping_overrides_company
            ON excel_mapping_overrides(company_id)
            ;
CREATE INDEX idx_excel_mapping_aliases_target
            ON excel_mapping_aliases(target_id)
            ;
CREATE INDEX idx_market_history_cd_cvm_date ON market_history(cd_cvm, date);
CREATE INDEX idx_market_history_ticker_date ON market_history(ticker, date);
CREATE INDEX idx_cfpm_company_year ON company_financial_period_mart(cd_cvm, report_year);
CREATE INDEX idx_cfpm_complete ON company_financial_period_mart(cd_cvm, is_complete_standard_period, report_year);
CREATE INDEX idx_cfdm_latest ON company_financial_directory_mart(latest_year, latest_period_label);
CREATE INDEX idx_ckam_company_year ON company_kpi_account_mart(cd_cvm, report_year);
CREATE INDEX idx_ckam_account_period ON company_kpi_account_mart(cd_conta, period_label);
CREATE INDEX idx_company_views_count ON company_views(view_count DESC);
CREATE INDEX idx_fr_cd_cvm_stmt_year ON financial_reports("CD_CVM", "STATEMENT_TYPE", "REPORT_YEAR");
CREATE INDEX idx_fr_cvm_year ON financial_reports("CD_CVM", "REPORT_YEAR", "PERIOD_LABEL");
CREATE INDEX idx_companies_ticker ON companies(ticker_b3);
CREATE INDEX idx_qa_logs_scope ON qa_logs("CD_CVM", "STATEMENT_TYPE", "REPORT_YEAR");
CREATE INDEX idx_fr_year_period ON financial_reports("REPORT_YEAR", "PERIOD_LABEL");
CREATE INDEX idx_source_observations_company ON source_observations (cd_cvm, fiscal_year, account_id);
CREATE INDEX idx_financial_values_period ON financial_values (cd_cvm, basis, fiscal_year, period);
CREATE INDEX idx_qa_events_scope ON qa_events (cd_cvm, basis, statement);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('market_history',1);
INSERT INTO "sqlite_sequence" VALUES('coverage_decision_history',1);
INSERT INTO "sqlite_sequence" VALUES('financial_reports',3);
INSERT INTO "sqlite_sequence" VALUES('qa_logs',1);
COMMIT;
PRAGMA user_version = 2;
