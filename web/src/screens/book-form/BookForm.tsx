import { useEffect, useReducer, useRef } from "react";
import { ApiError } from "../../design/contract/common";
import type { BookApi, BookConfig } from "../../design/contract/overview";
import { useResource } from "../shared/resource";
import { BookFormView } from "./BookFormView";
import { blankForm, bookReducer, canCheck, canStart, configOf, formOf, initialModel, localProblems, serialize } from "./book";

// S-36: the Book backtest form. It loads the pickers, keeps what the person typed, checks it with the
// engine (`--validate`, which computes nothing) and starts the book as a job (Spec 16 section 18.33).

export interface BookFormProps {
  api: BookApi;
  /** The time of the data, from the mock clock. */
  now: () => string;
  /** The book the form opens with; none is a blank form. */
  initialBook: BookConfig | null;
  /** The profile a blank form puts on its first leg: "Backtest with this profile" of S-16 names it. */
  initialProfile?: string | null | undefined;
  /** Counts the times the window came back: the pickers are read again, keeping what is on the screen, so a dataset
   * downloaded meanwhile is there. */
  reread?: number | undefined;
  /** Go to an address of the app. */
  onOpen: (address: string) => void;
}

function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.view.message : "Cannot reach the PC.";
}

export function BookForm({ api, now, initialBook, initialProfile, reread = 0, onOpen }: BookFormProps) {
  const choices = useResource((signal) => api.choices(signal), { now });
  const [model, dispatch] = useReducer(bookReducer, undefined, () =>
    initialModel(initialBook ? formOf(initialBook) : blankForm({ profiles: [], datasets: [], alphas: [] })),
  );
  const running = useRef<AbortController | null>(null);
  // A second press while the first is on its way starts nothing, even before the form is drawn again.
  const starting = useRef(false);
  useEffect(() => () => running.current?.abort(), []);

  // Once the pickers are here, a blank form takes the profile it was asked for and that profile's currency,
  // or the currency of the first profile.
  const profiles = choices.state.data?.profiles;
  const asked = profiles?.find((profile) => profile.valid && profile.id === initialProfile);
  const askedId = asked?.id;
  const currency = asked?.currency ?? profiles?.[0]?.currency;
  const placed = useRef(false);
  useEffect(() => {
    // Only the first answer sets the blank form: a later read leaves what the person chose.
    if (initialBook !== null || currency === undefined || placed.current) {
      return;
    }
    placed.current = true;
    dispatch({ type: "book", patch: { currency } });
    if (askedId !== undefined) {
      dispatch({ type: "leg", index: 0, patch: { profile: askedId } });
    }
  }, [initialBook, currency, askedId]);

  const { refresh } = choices;
  const seen = useRef(reread);
  useEffect(() => {
    if (reread !== seen.current) {
      seen.current = reread;
      refresh();
    }
  }, [reread, refresh]);

  const onCheck = () => {
    const form = model.form;
    if (!canCheck(form)) {
      return;
    }
    const taken = serialize(form);
    const local = localProblems(form);
    if (local.length > 0) {
      dispatch({ type: "checked", result: { ok: false, problems: local }, for: taken });
      return;
    }
    running.current?.abort();
    const controller = new AbortController();
    running.current = controller;
    dispatch({ type: "checking" });
    api.check(configOf(form), controller.signal).then(
      (result) => {
        if (!controller.signal.aborted) {
          dispatch({ type: "checked", result, for: taken });
        }
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          dispatch({ type: "checkFailed", message: `The check could not run. ${messageOf(error)}`, for: taken });
        }
      },
    );
  };

  const onStart = () => {
    if (starting.current || !canStart(model)) {
      return;
    }
    starting.current = true;
    const controller = new AbortController();
    running.current = controller;
    dispatch({ type: "starting" });
    api.start(configOf(model.form), controller.signal).then(
      (started) => onOpen(`/research/runs/${started.run_id}`),
      (error: unknown) => {
        starting.current = false;
        if (!controller.signal.aborted) {
          dispatch({ type: "startFailed", message: messageOf(error) });
        }
      },
    );
  };

  return (
    <BookFormView
      choices={choices.state}
      model={model}
      onBook={(patch) => dispatch({ type: "book", patch })}
      onLeg={(index, patch) => dispatch({ type: "leg", index, patch })}
      onAddLeg={() => dispatch({ type: "addLeg" })}
      onRemoveLeg={(index) => dispatch({ type: "removeLeg", index })}
      onCheck={onCheck}
      onStart={onStart}
      onRetry={choices.retry}
      onOpen={onOpen}
    />
  );
}
