import React, { useEffect } from "react";
import { useRouter } from "expo-router";
import { useShell } from "../../src/screens/app-shell/AppShell";

// The address /menu opens the system menu over Home: the phone's Menu is a button of the tab bar, and a sheet.
export default function MenuRoute() {
  const router = useRouter();
  const { openMenu } = useShell();
  useEffect(() => {
    openMenu();
    router.replace("/");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}
