import { useState } from "react";
import { UpdateDialog, useUpdateCheck } from "../../components/UpdateDialog";
import { Button, Card, Stack, Text } from "../../design/primitives";
import { useI18n } from "../../lib/i18n";

/** The update check of the desktop app and of a `vth serve` browser, kept where the old Setup had it: the answer says the
 * version it found, and the dialog (the one of Settings) asks before it installs anything. */
export function UpdatesCard() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const update = useUpdateCheck();
  const found = update.data;
  return (
    <>
      <Card title={t("setup.updates")}>
        <Stack gap={3}>
          <Text tone="muted">{t("setup.updatesSub")}</Text>
          <Stack direction="row" gap={3} align="center" wrap>
            <Button variant="secondary" label={t("update.check")} popup="dialog" onPress={() => setOpen(true)} />
            {found ? (
              <Text tone="muted">
                {found.available && found.latest ? t("update.available", { version: found.latest }) : t("update.currentIs", { version: found.current })}
              </Text>
            ) : null}
          </Stack>
        </Stack>
      </Card>
      {open ? <UpdateDialog onClose={() => setOpen(false)} /> : null}
    </>
  );
}
