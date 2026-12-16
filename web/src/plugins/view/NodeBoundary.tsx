import { Component, type ReactNode } from "react";
import { Notice } from "../../design/primitives";
import { useT } from "./i18n";

// One node that fails to draw must not take the page with it: the part is replaced by a small notice and its neighbours stay. The
// notice is the host's own (translated); it names nothing of what the plugin sent. A later tree has new nodes, so it draws again.

interface Props {
  node: unknown;
  children: ReactNode;
}
interface State {
  failed: boolean;
  /** The node the state is about: a new node (a later tree) draws again. */
  node: unknown;
}

export class NodeBoundary extends Component<Props, State> {
  override state: State = { failed: false, node: null };

  static getDerivedStateFromError(): Partial<State> {
    return { failed: true };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return state.node === props.node ? null : { failed: false, node: props.node };
  }

  override render() {
    if (this.state.failed) {
      return <Fallback />;
    }
    return this.props.children;
  }
}

function Fallback() {
  const t = useT();
  return (
    <Notice tone="warning" title={t("This part could not be drawn")}>
      {t("The rest of the view is shown.")}
    </Notice>
  );
}
