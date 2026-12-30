-- Version 8: what a person chose with an assignment (Spec 40 section 10.6). It only adds columns.
-- run_mode: 'paper' or 'live'; symbols_json: a JSON list of the chosen symbols. NULL in both is a row
-- from before, or one without a choice: it runs live, on every symbol of its version.
ALTER TABLE account_assignments ADD COLUMN run_mode TEXT;
ALTER TABLE account_assignments ADD COLUMN symbols_json TEXT;
