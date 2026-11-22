import React from 'react';
import { View, Text, StyleSheet, useColorScheme } from 'react-native';
import { Card } from '../../components/ui';
import { colors, spacing, typography } from '../../theme/tokens';

export default function PaperScreen() {
  const colorScheme = useColorScheme();
  const theme = colorScheme === 'dark' ? colors.dark : colors.light;

  return (
    <View style={[styles.container, { backgroundColor: theme.background }]}>
      <Card>
        <Text style={[styles.title, { color: theme.text }]}>Paper Trading</Text>
        <Text style={[styles.placeholder, { color: theme.textSecondary }]}>
          Real-time paper trading session status, positions, and orders will be displayed here.
        </Text>
      </Card>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    padding: spacing.md,
  },
  title: {
    ...typography.heading,
  },
  placeholder: {
    ...typography.body,
    marginTop: spacing.sm,
    lineHeight: 20,
  },
});
