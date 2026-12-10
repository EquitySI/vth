import type { ReactNode } from "react";
import { Stack, useRouter } from "expo-router";
import { AppShell } from "../app-shell/AppShell";

// The chrome of the research routes. The design's screens draw their own title and Back, so the navigator's header is
// off. A route outside the tabs (`/alphas`, `/datasets`) has no shell of the tabs around it, so it draws the app's shell
// itself: the tab bar, the views and the clock of the data. A route inside the tabs already has it.

export function InTabs({ children }: { children: ReactNode }) {
  return (
    <>
      <Stack.Screen options={{ headerShown: false }} />
      {children}
    </>
  );
}

export function OutsideTabs({ children }: { children: ReactNode }) {
  return (
    <>
      <Stack.Screen options={{ headerShown: false }} />
      <AppShell>{children}</AppShell>
    </>
  );
}

/** Back to where the person came from, or to `fallback` when this screen was the first one opened (a link). */
export function useBack(fallback: string): () => void {
  const router = useRouter();
  return () => {
    if (router.canGoBack()) {
      router.back();
    } else {
      router.navigate(fallback as never);
    }
  };
}
