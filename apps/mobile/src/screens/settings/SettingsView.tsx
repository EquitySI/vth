import type { ReactNode } from "react";
import { Badge, Button, Card, Dialog, Grid, KeyValue, Notice, Screen, Segmented, SettingList, SettingRow, Stack, Text, type Tone } from "../../design/primitives";
import { SUPPORTED_LOCALES, useI18n, type Locale } from "../../i18n";
import type { ThemeMode } from "../../theme/ThemeProvider";

// S-31: Settings (Spec 30 section 6.10.10), as the design draws it for the app: what this phone knows of the PC,
// the display choices, the update of the PC and of this app, the tutorial, and the three actions. There is no
// Data section and no harness table on the phone.

const TONE: Record<"neutral" | "green" | "amber" | "red", Tone> = {
  neutral: "default",
  green: "success",
  amber: "warning",
  red: "danger",
};

export interface DeviceData {
  serverName: string;
  endpoint: string;
  network: { badge: string; subtitle?: string | undefined; color: "neutral" | "green" | "amber" | "red" } | null;
  serverVersion: string;
  deviceName: string;
  deviceId: string;
  scope: string;
  paired: string;
}

export interface SettingsViewProps {
  /** Null when the phone is not paired. */
  device: DeviceData | null;
  appVersion: string;
  theme: ThemeMode;
  onTheme: (mode: ThemeMode) => void;
  locale: Locale;
  onLocale: (locale: Locale) => void;
  tutorial: { available: boolean; failed: boolean; onOpen: () => void };
  copied: boolean;
  onCopyDiagnostics: () => void;
  onPairAnother: () => void;
  unpairOpen: boolean;
  onAskUnpair: () => void;
  onCancelUnpair: () => void;
  onUnpair: () => void;
  /** The update of the paired PC (null when there is no pairing) and of this app. */
  pcUpdate: ReactNode;
  appUpdate: ReactNode;
}

/** A label of the app's own words without the colon they carry. */
const plain = (label: string) => label.replace(/:\s*$/, "");

export function SettingsView(props: SettingsViewProps) {
  const { t } = useI18n();
  return (
    <Screen title={t.tabs.settings} large subtitle={t.settings.appVersion(props.appVersion)}>
      <Grid min={300} gap={3}>
        <Stack gap={3}>
          <DeviceCard {...props} />
          <AppearanceCard {...props} />
          <DocsCard {...props} />
          <ActionsCard {...props} />
        </Stack>
        <Stack gap={3}>
          {props.pcUpdate}
          {props.appUpdate}
        </Stack>
      </Grid>
      {props.unpairOpen ? <UnpairDialog {...props} /> : null}
    </Screen>
  );
}

function DeviceCard({ device }: SettingsViewProps) {
  const { t } = useI18n();
  const s = t.settings;
  return (
    <Card title={s.serverConnection} padding={3}>
      {device ? (
        <KeyValue
          columns={1}
          items={[
            { label: plain(s.serverName), value: device.serverName },
            { label: plain(s.address), value: device.endpoint, mono: true },
            ...(device.network
              ? [
                  {
                    label: plain(s.encryption),
                    value: (
                      <Stack gap={1} align="start">
                        <Badge label={device.network.badge} tone={TONE[device.network.color]} />
                        {device.network.subtitle ? (
                          <Text size="sm" tone="muted">
                            {device.network.subtitle}
                          </Text>
                        ) : null}
                      </Stack>
                    ),
                  },
                ]
              : []),
            { label: plain(s.serverVersion), value: device.serverVersion },
            { label: plain(s.deviceName), value: device.deviceName },
            { label: plain(s.deviceId), value: device.deviceId, mono: true },
            { label: plain(s.scope), value: device.scope },
            { label: plain(s.pairedDate), value: device.paired },
          ]}
        />
      ) : (
        <Text tone="muted">{s.noActivePairing}</Text>
      )}
    </Card>
  );
}

function AppearanceCard({ theme, onTheme, locale, onLocale }: SettingsViewProps) {
  const { t } = useI18n();
  const s = t.settings;
  return (
    <Card title={s.appearanceTitle} padding={3}>
      <Stack gap={3}>
        <Segmented
          label={s.appearanceTitle}
          value={theme}
          options={[
            { value: "system", label: s.themeSystem },
            { value: "light", label: s.themeLight },
            { value: "dark", label: s.themeDark },
          ]}
          onChange={(value) => {
            if (value === "system" || value === "light" || value === "dark") onTheme(value);
          }}
        />
        <SettingList>
          <SettingRow label={s.languageTitle} hint={s.languageHint}>
            <Segmented
              label={s.languageTitle}
              value={locale}
              options={SUPPORTED_LOCALES.map((loc) => ({ value: loc, label: loc === "en" ? s.languageEn : s.languageVi }))}
              onChange={(value) => {
                const next = SUPPORTED_LOCALES.find((loc) => loc === value);
                if (next) onLocale(next);
              }}
            />
          </SettingRow>
        </SettingList>
      </Stack>
    </Card>
  );
}

function DocsCard({ tutorial }: SettingsViewProps) {
  const { t } = useI18n();
  const s = t.settings;
  return (
    <Card title={s.docsTitle} padding={3}>
      <Stack gap={3}>
        <Text tone="muted" size="sm">
          {tutorial.available ? (tutorial.failed ? s.docsHintFailed : s.docsHintPaired) : s.docsHintUnpaired}
        </Text>
        {tutorial.failed ? <Notice tone="warning" title={s.docsHintFailed} /> : null}
        <Button
          variant="secondary"
          icon="link"
          label={s.openTutorialButton}
          context={s.openTutorialA11y}
          disabled={!tutorial.available}
          onPress={tutorial.onOpen}
        />
      </Stack>
    </Card>
  );
}

function ActionsCard({ copied, onCopyDiagnostics, onPairAnother, onAskUnpair, device }: SettingsViewProps) {
  const { t } = useI18n();
  const s = t.settings;
  return (
    <Card title={s.actionsTitle} padding={3}>
      <Stack gap={2}>
        <Button
          variant="secondary"
          icon="copy"
          label={copied ? s.diagnosticsCopied : s.copyDiagnostics}
          onPress={onCopyDiagnostics}
          fill
        />
        <Button variant="secondary" icon="phone" label={s.pairAnotherPc} onPress={onPairAnother} fill />
        <Button
          variant="danger"
          icon="link"
          label={s.unpairPhone}
          popup="dialog"
          disabled={device === null}
          onPress={onAskUnpair}
          fill
        />
      </Stack>
    </Card>
  );
}

function UnpairDialog({ onCancelUnpair, onUnpair }: SettingsViewProps) {
  const { t } = useI18n();
  return (
    <Dialog
      title={t.settings.unpairConfirmTitle}
      tone="danger"
      icon="link"
      onClose={onCancelUnpair}
      actions={
        <>
          <Button variant="secondary" label={t.common.cancel} onPress={onCancelUnpair} />
          <Button variant="danger" label={t.settings.unpairConfirmButton} onPress={onUnpair} />
        </>
      }
    >
      <Text>{t.settings.unpairConfirmMessage}</Text>
    </Dialog>
  );
}
