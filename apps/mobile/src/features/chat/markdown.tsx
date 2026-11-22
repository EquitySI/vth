import React from "react";
import { View, Text } from "react-native";

export function MarkdownMessage({ content }: { content: string }) {
  return (
    <View>
      <Text>{content}</Text>
    </View>
  );
}
