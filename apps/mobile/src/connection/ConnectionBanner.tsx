import React from "react";
import { useConnection } from "./provider";
import { Banner } from "../components/Banner";

export function ConnectionBanner() {
  const { state, server, pairing, retry } = useConnection();

  if (state === "offline") {
    return (
      <Banner
        message="No network on this phone"
        type="warning"
        testID="connection-banner-offline"
      />
    );
  }

  if (state === "reconnecting") {
    return (
      <Banner
        message={`Reconnecting to ${server?.name || pairing?.serverName || "PC server"}...`}
        type="info"
        testID="connection-banner-reconnecting"
      />
    );
  }

  if (state === "unreachable") {
    return (
      <Banner
        message={`Cannot reach ${server?.name || pairing?.serverName || "PC server"} at ${pairing?.host}:${pairing?.port}`}
        type="error"
        onAction={retry}
        actionLabel="Retry"
        testID="connection-banner-unreachable"
      />
    );
  }

  return null;
}
