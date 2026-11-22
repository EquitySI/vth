import React from 'react';
import { View, Text, StyleSheet, useColorScheme, StyleProp, ViewStyle } from 'react-native';
import { colors, spacing } from '../../theme/tokens';

export interface BadgeProps {
  label: string;
  variant?: 'default' | 'success' | 'warning' | 'danger' | 'info';
  size?: 'sm' | 'md';
  style?: StyleProp<ViewStyle>;
}

export const Badge: React.FC<BadgeProps> = ({
  label,
  variant = 'default',
  size = 'md',
  style,
}) => {
  const colorScheme = useColorScheme();
  const theme = colorScheme === 'dark' ? colors.dark : colors.light;

  const getColors = () => {
    switch (variant) {
      case 'success':
        return { bg: theme.successBg, text: theme.success };
      case 'warning':
        return { bg: theme.warningBg, text: theme.warning };
      case 'danger':
        return { bg: theme.dangerBg, text: theme.danger };
      case 'info':
        return { bg: theme.infoBg, text: theme.info };
      case 'default':
      default:
        return { bg: theme.surfaceSubtle, text: theme.textSecondary };
    }
  };

  const { bg, text } = getColors();
  const isSm = size === 'sm';

  return (
    <View
      style={[
        styles.badge,
        { backgroundColor: bg },
        isSm ? styles.badgeSm : styles.badgeMd,
        style,
      ]}
    >
      <Text style={[styles.text, { color: text }, isSm ? styles.textSm : styles.textMd]}>
        {label}
      </Text>
    </View>
  );
};

const styles = StyleSheet.create({
  badge: {
    alignSelf: 'flex-start',
    borderRadius: 9999,
    alignItems: 'center',
    justifyContent: 'center',
  },
  badgeSm: {
    paddingHorizontal: spacing.sm,
    paddingVertical: 2,
  },
  badgeMd: {
    paddingHorizontal: spacing.sm + 2,
    paddingVertical: 4,
  },
  text: {
    fontWeight: '600',
  },
  textSm: {
    fontSize: 11,
  },
  textMd: {
    fontSize: 13,
  },
});
