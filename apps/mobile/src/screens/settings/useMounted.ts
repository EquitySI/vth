import { useEffect, useRef } from "react";

/** False once the screen is gone: a check or an install that outlives it must not set state. */
export function useMountedRef() {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  return mounted;
}
