import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { UpdatingMark } from "../design/primitives";
import { BookForm as BookFormScreen } from "../screens/book-form/BookForm";
import { createBookApi } from "../screens/book-form/client";
import { appAddress } from "../screens/runs/links";

const nowIso = () => new Date().toISOString();

/** Book backtest (S-36, `/research/runs/book`): the design's form over `backtest --book-json`. "Backtest with this profile" of
 * Profiles opens it with `?profile=ID`, which becomes the first leg's profile. */
export function BookForm() {
  const api = useMemo(() => createBookApi(), []);
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [reread, setReread] = useState(0);
  // The window comes back, perhaps after a download elsewhere: the pickers are read again.
  useEffect(() => {
    const back = () => {
      if (document.visibilityState === "visible") {
        setReread((count) => count + 1);
      }
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  return (
    <>
      <UpdatingMark />
      <BookFormScreen api={api} now={nowIso} initialBook={null} initialProfile={params.get("profile")} reread={reread} onOpen={(to) => navigate(appAddress(to))} />
    </>
  );
}
