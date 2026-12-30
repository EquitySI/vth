-- Version 7: who saved a source of an alpha (Spec 40 section 8.2). It only adds a column.
-- 'user', 'device:<id>' or 'bot:<id>'; NULL when nobody saved it through the app: a row from before,
-- a file written by hand, a source a run kept.
ALTER TABLE alpha_sources ADD COLUMN saved_by TEXT;
