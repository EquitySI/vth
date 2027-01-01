-- Version 9: the execution profile that a person picked for an account (Spec 44 section 12). One row
-- for each account with a choice; an account without a row follows none. The SHA-256 is that of the
-- stored file at the choice, so a version that is stored again with other content does not count.
CREATE TABLE execution_profile_choices (
  account TEXT PRIMARY KEY,
  profile TEXT NOT NULL,
  version TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  picked_at TEXT NOT NULL
);
