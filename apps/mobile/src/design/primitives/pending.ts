import { useRef, useState } from "react";

// A press that answers later: a handler that returns its promise keeps its control working until it settles, so the
// control shows it and takes no second press. A handler that returns nothing changes nothing here.

function isThenable(value: unknown): value is PromiseLike<unknown> {
  return typeof value === "object" && value !== null && "then" in value && typeof value.then === "function";
}

export function usePending(): [boolean, (result: unknown) => void] {
  const [pending, setPending] = useState(false);
  const running = useRef(0);
  const track = (result: unknown) => {
    if (!isThenable(result)) {
      return;
    }
    running.current += 1;
    setPending(true);
    const done = () => {
      running.current -= 1;
      setPending(running.current > 0);
    };
    result.then(done, done);
  };
  return [pending, track];
}
