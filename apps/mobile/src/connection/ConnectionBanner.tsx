import React from "react";
import { useConnection } from "./provider";
import { Banner } from "../components/Banner";
import { CERTIFICATE_MESSAGE } from "../api/errors";

export function ConnectionBanner() {
  const { state, server, pairing, retry, error } = useConnection();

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
        message={
          error === CERTIFICATE_MESSAGE
            ? CERTIFICATE_MESSAGE
            : `Cannot reach ${server?.name || pairing?.serverName || "PC server"} at ${pairing?.host}:${pairing?.port}`
        }
        type="error"
        onAction={retry}
        actionLabel="Retry"
        testID="connection-banner-unreachable"
      />
    );
  }

  return null;
}
