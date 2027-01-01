-- Version 10: the execution profile that a person chose with an assignment (Spec 40 section 10.7).
-- It only adds a column. A JSON object with the id, the version and the SHA-256 of the file at that
-- time, or with the id "none". NULL in a row from before, or one without a choice: the account's
-- own choice counts there (Spec 44 section 12).
ALTER TABLE account_assignments ADD COLUMN execution_profile_json TEXT;
