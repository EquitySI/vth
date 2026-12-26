import { useEffect, useRef, useCallback } from "react";
import { AppState, type AppStateStatus } from "react-native";
import { useIsFocused } from "expo-router";

export interface PollChainController {
  start: () => void;
  stop: () => void;
  isRunning: () => boolean;
  onFocus: () => void;
  onBlur: () => void;
  onAppStateChange: (status: AppStateStatus) => void;
}

function isStatusActive(status?: string | null): boolean {
  return status !== "background" && status !== "inactive";
}

/**
 * Creates a poll chain using setTimeout so that polling requests never overlap.
 * Spec 30 Section 6.8 & 6.10.8:
 * - Next request is scheduled after the previous finishes.
 * - A slow response delays the next poll.
 * - Stops on blur or when in background.
 * - Resumes on focus.
 */
export function createPollChain(
  action: () => Promise<void> | void,
  intervalMs: number,
  options?: {
    isFocused?: () => boolean;
    isAppActive?: () => boolean;
  }
): PollChainController {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let running = false;
  let inFlight = false;
  let isFocused = options?.isFocused ? options.isFocused() : true;
  let isAppActive = options?.isAppActive
    ? options.isAppActive()
    : isStatusActive(AppState.currentState);

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const scheduleNext = () => {
    clearTimer();
    if (!running || !isFocused || !isAppActive) {
      return;
    }
    timer = setTimeout(() => {
      void run();
    }, intervalMs);
  };

  const run = async () => {
    if (!running || !isFocused || !isAppActive) {
      return;
    }
    if (inFlight) {
      return;
    }

    inFlight = true;
    try {
      await action();
    } catch {
      // Errors handled by caller/state; polling continues
    } finally {
      inFlight = false;
      if (running && isFocused && isAppActive) {
        scheduleNext();
      }
    }
  };

  return {
    start() {
      if (running) return;
      running = true;
      void run();
    },
    stop() {
      running = false;
      clearTimer();
    },
    isRunning() {
      return running;
    },
    onFocus() {
      isFocused = true;
      if (running && isAppActive) {
        clearTimer();
        void run();
      }
    },
    onBlur() {
      isFocused = false;
      clearTimer();
    },
    onAppStateChange(status: AppStateStatus) {
      const wasActive = isAppActive;
      isAppActive = isStatusActive(status);
      if (!isAppActive) {
        clearTimer();
      } else if (!wasActive && isAppActive && running && isFocused) {
        clearTimer();
        void run();
      }
    },
  };
}

export function useSafeIsFocused(): boolean {
  try {
    return useIsFocused();
  } catch {
    return true;
  }
}

/**
 * Hook to manage polling lifecycle bound to screen focus and app active state.
 */
export function usePollChain(
  action: () => Promise<void> | void,
  intervalMs: number,
  enabled = true
): void {
  const isFocused = useSafeIsFocused();
  const actionRef = useRef(action);
  useEffect(() => {
    actionRef.current = action;
  });

  const stableAction = useCallback(() => actionRef.current(), []);

  useEffect(() => {
    if (!enabled) return;

    let appState: string | null | undefined = AppState.currentState;
    const controller = createPollChain(
      stableAction,
      intervalMs,
      {
        isFocused: () => isFocused,
        isAppActive: () => isStatusActive(appState),
      }
    );

    controller.start();

    const sub = AppState.addEventListener("change", (nextState) => {
      appState = nextState;
      controller.onAppStateChange(nextState);
    });

    return () => {
      controller.stop();
      sub.remove();
    };
  }, [stableAction, intervalMs, enabled, isFocused]);
}
