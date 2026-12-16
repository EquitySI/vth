/** How many nodes a tree has (the validator has already capped it at 2000). */
export function nodeCount(node: unknown): number {
  if (typeof node !== "object" || node === null) return 0;
  const children = (node as { children?: unknown }).children;
  return 1 + (Array.isArray(children) ? children.reduce((sum: number, child: unknown) => sum + nodeCount(child), 0) : 0);
}

/** A view of more nodes than this keeps its own scroll inside its frame, so the page around it stays a page. */
export const OWN_SCROLL_NODES = 400;
