import "react-native";

// A text or an element the catalog must leave alone (code, file text, what a person typed) is marked like the web's
// translate="no". The JSX runtime takes the prop off before React Native sees it.
declare module "react-native" {
  interface TextProps {
    translate?: "no";
  }
  interface ViewProps {
    translate?: "no";
  }
  interface TextInputProps {
    translate?: "no";
  }
}
