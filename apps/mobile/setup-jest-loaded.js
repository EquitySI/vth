// The parts of React Native are loaded when they are first used, so the first test of a file loaded, and with an empty cache
// compiled, all of them on its own time: 1.5 s became 14 s, and on a busy machine more than the limit of a test. Loading them
// here is outside every test, so what a test takes is what it does.
const ReactNative = require('react-native');
for (const part of [
  'AccessibilityInfo', 'Animated', 'AppState', 'BackHandler', 'Dimensions', 'Easing', 'Keyboard', 'Modal', 'PixelRatio', 'Platform',
  'Pressable', 'ScrollView', 'StyleSheet', 'Text', 'TextInput', 'View',
]) {
  void ReactNative[part];
}
