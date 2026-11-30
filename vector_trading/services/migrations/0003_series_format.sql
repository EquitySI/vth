-- Version 3 (Spec 12 section 5.3). It only adds: no table, column or row of version 2 is
-- dropped, renamed, rewritten or moved. A series stored before it keeps its zlib JSON payload
-- with format NULL, read as 'json+zlib'.

ALTER TABLE run_series ADD COLUMN format TEXT;
ALTER TABLE run_series ADD COLUMN chart BLOB;
