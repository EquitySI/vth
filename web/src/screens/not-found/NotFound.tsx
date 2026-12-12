import { useNavigate } from "react-router-dom";
import { useI18n } from "../../lib/i18n";
import { NotFoundView } from "./NotFoundView";

const HOME = "/";

/** The screen of an address no route matches (the catch-all route). */
export function NotFound() {
  const { t } = useI18n();
  const navigate = useNavigate();
  return (
    <NotFoundView
      kind="missing"
      title={t("notFound.title")}
      line={t("notFound.line")}
      text={t("notFound.text")}
      homeLabel={t("notFound.home")}
      href={HOME}
      onHome={() => navigate(HOME)}
    />
  );
}

/** The `errorElement` of the routes: a screen that threw shows this, never the error or its stack. */
export function RouteError() {
  const { t } = useI18n();
  const navigate = useNavigate();
  return (
    <NotFoundView
      kind="error"
      title={t("routeError.title")}
      line={t("routeError.line")}
      text={t("routeError.text")}
      homeLabel={t("notFound.home")}
      href={HOME}
      onHome={() => navigate(HOME)}
    />
  );
}
