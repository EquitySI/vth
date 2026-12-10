// The import form (Spec 16 section 18.14, Spec 27 section 10.4): a Parquet or CSV file, the id it gets, and the venue the
// person states. `--source` and `--market` go together or not at all; left empty, the dataset is listed with "Unknown
// venue".

export interface ImportDraft {
  id: string;
  source: string;
  market: string;
}

/** The id a file name makes: the name without its type, with the characters an id lacks turned into `_`. */
export const idOfFile = (name: string): string => name.replace(/\.[^.]+$/, "").replace(/[^A-Za-z0-9_.-]/g, "_");

export interface ImportErrors {
  file?: string;
  id?: string;
  venue?: string;
}

const ID = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

export function importErrors(draft: ImportDraft, hasFile: boolean): ImportErrors {
  const errors: ImportErrors = {};
  if (!hasFile) {
    errors.file = "Pick a .parquet or .csv file.";
  }
  if (!ID.test(draft.id.trim())) {
    errors.id = "Use letters, digits, _, . and -, and start with a letter or a digit.";
  }
  if ((draft.source.trim() === "") !== (draft.market.trim() === "")) {
    errors.venue = "Give the source and the market together, or leave both empty.";
  }
  return errors;
}

/** What the command takes for the venue: both, or none. */
export function venueOf(draft: ImportDraft): { source?: string; market?: string } {
  const source = draft.source.trim();
  const market = draft.market.trim();
  return source !== "" && market !== "" ? { source, market } : {};
}
