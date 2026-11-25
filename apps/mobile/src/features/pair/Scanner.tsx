import React, { useState } from "react";
import { View, Text, StyleSheet } from "react-native";
import { CameraView, useCameraPermissions } from "expo-camera";
import * as Linking from "expo-linking";
import { useTheme } from "../../theme/ThemeProvider";
import { useI18n } from "../../i18n";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";

export interface ScannerProps {
  onScan?: (data: string) => void;
  onTypeInstead?: () => void;
  isLoading?: boolean;
}

export function Scanner({ onScan, onTypeInstead, isLoading }: ScannerProps) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const [permission, requestPermission] = useCameraPermissions();
  const [hasScanned, setHasScanned] = useState(false);



  const handleBarcodeScanned = (result: { data: string }) => {
    if (hasScanned || isLoading) return;
    setHasScanned(true);
    onScan?.(result.data);
  };

  const handleOpenSettings = () => {
    Linking.openSettings().catch(() => {});
  };

  // Permission denied state
  if (permission && !permission.granted && !permission.canAskAgain) {
    return (
      <Card style={styles.card}>
        <Text
          style={[
            styles.title,
            typography.heading,
            { color: colors.text, marginBottom: spacing.md },
          ]}
        >
          {t.pair.scanQrCode}
        </Text>
        <View
          style={[
            styles.deniedBox,
            { backgroundColor: colors.dangerBg, marginBottom: spacing.lg },
          ]}
        >
          <Text
            style={[
              styles.deniedText,
              typography.body,
              { color: colors.danger, fontWeight: "600" },
            ]}
            testID="camera-denied-message"
          >
            {t.pair.cameraAccessOff}
          </Text>
        </View>

        <View style={styles.buttonStack}>
          {onTypeInstead ? (
            <Button
              title={t.pair.typeCodeInstead}
              onPress={onTypeInstead}
              variant="primary"
              style={{ marginBottom: spacing.sm }}
              testID="btn-type-instead"
            />
          ) : null}
          <Button
            title={t.pair.openSettings}
            onPress={handleOpenSettings}
            variant="secondary"
            testID="btn-open-settings"
          />
        </View>
      </Card>
    );
  }

  // Permission not granted yet (initial or canAskAgain)
  if (!permission || !permission.granted) {
    return (
      <Card style={styles.card}>
        <Text
          style={[
            styles.title,
            typography.heading,
            { color: colors.text, marginBottom: spacing.md },
          ]}
        >
          {t.pair.scanQrCode}
        </Text>
        <Text
          style={[
            styles.permissionPrompt,
            typography.body,
            { color: colors.textSecondary, marginBottom: spacing.lg },
          ]}
        >
          {t.pair.cameraPermissionPrompt}
        </Text>

        <View style={styles.buttonStack}>
          <Button
            title={t.pair.grantPermission}
            onPress={requestPermission}
            variant="primary"
            style={{ marginBottom: spacing.sm }}
            testID="btn-grant-permission"
          />
          {onTypeInstead ? (
            <Button
              title={t.pair.typeCodeInstead}
              onPress={onTypeInstead}
              variant="secondary"
              testID="btn-type-instead"
            />
          ) : null}
        </View>
      </Card>
    );
  }

  // Permission granted: Render camera viewfinder
  return (
    <Card style={styles.card}>
      <Text
        style={[
          styles.title,
          typography.heading,
          { color: colors.text, marginBottom: spacing.md },
        ]}
      >
        {t.pair.scanQrCode}
      </Text>
      <Text
        style={[
          styles.hint,
          typography.caption,
          { color: colors.textSecondary, marginBottom: spacing.md },
        ]}
      >
        {t.pair.cameraHint}
      </Text>

      <View style={[styles.cameraContainer, { borderColor: colors.border }]}>
        <CameraView
          style={StyleSheet.absoluteFill}
          facing="back"
          barcodeScannerSettings={{
            barcodeTypes: ["qr"],
          }}
          onBarcodeScanned={handleBarcodeScanned}
          testID="camera-view"
        />
        <View style={styles.reticleOverlay} pointerEvents="none">
          <View style={[styles.reticleFrame, { borderColor: colors.primary }]} />
        </View>
      </View>

      {onTypeInstead ? (
        <View style={[styles.buttonStack, { marginTop: spacing.lg }]}>
          <Button
            title={t.pair.typeCodeInstead}
            onPress={onTypeInstead}
            variant="secondary"
            testID="btn-type-instead"
          />
        </View>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 20,
    width: "100%",
  },
  title: {
    textAlign: "left",
  },
  hint: {
    textAlign: "left",
  },
  deniedBox: {
    padding: 16,
    borderRadius: 8,
    alignItems: "center",
  },
  deniedText: {
    textAlign: "center",
  },
  permissionPrompt: {
    textAlign: "left",
  },
  cameraContainer: {
    width: "100%",
    height: 280,
    borderRadius: 12,
    overflow: "hidden",
    position: "relative",
    borderWidth: 1,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "#000000",
  },
  reticleOverlay: {
    ...StyleSheet.absoluteFill,
    alignItems: "center",
    justifyContent: "center",
  },
  reticleFrame: {
    width: 200,
    height: 200,
    borderWidth: 2,
    borderRadius: 16,
    backgroundColor: "transparent",
  },
  buttonStack: {
    width: "100%",
  },
});
