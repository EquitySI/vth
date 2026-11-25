import type { Translate } from "../../lib/i18n";

/** The text of a `validateBotId` problem in the current language; a message it does not know stays as it is. */
export function idError(t: Translate, problem: string): string {
  const reserved = /^ID '(.*)' is reserved$/.exec(problem);
  if (reserved) return t("bots.idReserved", { id: reserved[1] ?? "" });
  switch (problem) {
    case "ID is required":
      return t("bots.idRequired");
    case "ID must start with a lowercase letter and contain 2 to 32 lowercase letters, digits, or hyphens":
      return t("bots.idFormat");
    case "ID must not end with a hyphen":
      return t("bots.idTrailingHyphen");
    case "ID must not contain consecutive hyphens":
      return t("bots.idDoubleHyphen");
    default:
      return problem;
  }
}
