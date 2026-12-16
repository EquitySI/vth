import { useCallback } from "react";
import { translate, useLang, type Translate } from "../../i18n";
import { fill } from "../../i18n/translate";
import { VIEW_VI } from "./strings";

/** The host's own words inside a worker plugin's view. A view is drawn under `translate="no"` (the plugin's text is data
 *  and is never translated), so each of the host's words is asked for here, by the part that writes it: the view's catalog
 *  (`./strings`) first, then the app's. The values put into a template are written as they are: they are numbers, times
 *  or the plugin's own text, never looked up. */
export function useT(): Translate {
  const { lang } = useLang();
  return useCallback<Translate>(
    (text, ...values) => {
      if (lang === "en") return values.length === 0 ? text : fill(text, values);
      const own = Object.hasOwn(VIEW_VI, text) ? VIEW_VI[text] : undefined;
      if (values.length === 0) return own ?? translate(text, lang);
      return fill(own ?? text, values);
    },
    [lang],
  );
}
