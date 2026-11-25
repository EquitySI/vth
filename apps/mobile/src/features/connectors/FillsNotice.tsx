import React, { useCallback, useEffect, useRef, useState } from "react";
import { View } from "react-native";
import { Banner } from "../../components/Banner";
import { useI18n } from "../../i18n";
import type { Transport } from "../../api/transport";
import type { ConnectorFill } from "../../api/types";
import { formatMoney } from "../runs/format";
import { usePollChain } from "../paper/polling";
import { getFills } from "./api";
import { errorLine } from "./errors";

/** Fills are polled while the screen is focused; a slow page delays the next poll. */
export const FILLS_POLL_MS = 5000;

/**
 * `fills_since(None)` starts at the oldest fill (Spec 33 section 5.4), so one mount-time walk
 * finds the head. The cap bounds that walk; later polls continue it without raising banners.
 */
export const FILLS_BASELINE_PAGE_CAP = 10;

export interface FillsNoticeProps {
  transport: Transport | null;
  accountKey: string;
  /** Called with each page: the baseline page first, then only the fills after the cursor. */
  onFills?: (fills: ConnectorFill[]) => void;
  pollMs?: number;
}

export function fillBannerText(fills: ConnectorFill[]): string {
  const latest = fills[fills.length - 1];
  const more = fills.length > 1 ? ` (${fills.length} new fills)` : "";
  return `New fill: ${latest.side} ${latest.qty} ${latest.symbol} @ ${formatMoney(
    Number(latest.price)
  )}${more}`;
}

/**
 * Polls `connectors fills <id>:<account> --since <cursor>` while focused.
 *
 * The first poll walks to the head of the history (bounded), so fills already on the account
 * never raise a banner. Once at the head, each later page with fills raises one in-app banner
 * for that page (there is no OS notification permission in this app).
 */
export function FillsNotice({
  transport,
  accountKey,
  onFills,
  pollMs = FILLS_POLL_MS,
}: FillsNoticeProps) {
  const { t } = useI18n();
  const cursorRef = useRef<string | null>(null);
  const atHeadRef = useRef(false);
  const baselineDoneRef = useRef(false);
  const onFillsRef = useRef(onFills);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    onFillsRef.current = onFills;
  }, [onFills]);

  const poll = useCallback(async () => {
    if (!transport || !accountKey) return;
    try {
      let page = await getFills(transport, accountKey, cursorRef.current);
      let pages = 0;
      while (
        !atHeadRef.current &&
        page.fills.length > 0 &&
        pages < FILLS_BASELINE_PAGE_CAP
      ) {
        if (page.cursor) {
          cursorRef.current = page.cursor;
        }
        pages += 1;
        page = await getFills(transport, accountKey, cursorRef.current);
      }
      if (page.cursor) {
        cursorRef.current = page.cursor;
      }
      if (page.fills.length === 0) {
        atHeadRef.current = true;
      }
      onFillsRef.current?.(page.fills);

      if (!baselineDoneRef.current) {
        baselineDoneRef.current = true;
      } else if (atHeadRef.current && page.fills.length > 0) {
        const latest = page.fills[page.fills.length - 1];
        setNotice(
          t.connectors.newFillBanner(
            latest.side,
            String(latest.qty),
            latest.symbol,
            formatMoney(Number(latest.price)),
            page.fills.length
          )
        );
      }
      setError(null);
    } catch (err) {
      setError(errorLine(err));
    }
  }, [transport, accountKey, t]);

  usePollChain(poll, pollMs, Boolean(transport && accountKey));

  return (
    <View testID="connectors-fills-notice">
      {notice ? (
        <Banner
          testID="connectors-fill-banner"
          message={notice}
          type="info"
          actionLabel={t.common.dismiss}
          onAction={() => setNotice(null)}
        />
      ) : null}
      {error ? (
        <Banner testID="connectors-fills-error" message={error} type="error" />
      ) : null}
    </View>
  );
}
