import { useEffect, useRef, useState } from "react";
import { AvatarPicker, type AvatarSize, type AvatarValue } from "../../design/primitives";
import { writtenTint } from "../../screens/bots/agentsData";

// The picture of an agent that is kept on the PC (design agent-avatar): the picker, whose every choice is written at once
// with `bots avatar`. One command runs at a time: while it does, only the last choice made after it waits, so stepping
// through the marks writes the one the person stopped at. A refusal is said in the picker, and the picture that is kept shows again.

export interface AvatarFieldProps {
  name: string;
  value: AvatarValue;
  size?: AvatarSize | undefined;
  /** "Change" beside the picture, as the page's header has it. */
  caption?: string | undefined;
  disabled?: boolean | undefined;
  onSave: (value: AvatarValue) => Promise<unknown>;
}

export function AvatarField({ name, value, size, caption, disabled, onSave }: AvatarFieldProps) {
  // What the person picked, until the page has read it back.
  const [picked, setPicked] = useState<AvatarValue | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const busy = useRef(false);
  const waiting = useRef<AvatarValue | null>(null);

  // The page read the picture back: it is drawn from there again.
  useEffect(() => {
    if (!busy.current) {
      setPicked(null);
    }
  }, [value.art.style, value.art.tint, value.art.custom, value.picture]);

  const save = async (first: AvatarValue) => {
    busy.current = true;
    let refusal: string | null = null;
    for (let next: AvatarValue | null = first; next !== null; next = waiting.current) {
      waiting.current = null;
      refusal = await onSave(next).then(
        () => null,
        (error: unknown) => (error instanceof Error ? error.message : "The PC did not answer."),
      );
    }
    busy.current = false;
    setProblem(refusal);
    if (refusal !== null) {
      setPicked(null);
    }
  };
  const choose = (choice: AvatarValue) => {
    const next = { ...choice, art: { ...choice.art, tint: writtenTint(choice.art, (picked ?? value).art) } };
    setPicked(next);
    setProblem(null);
    if (busy.current) {
      waiting.current = next;
    } else {
      void save(next);
    }
  };
  return <AvatarPicker name={name} value={picked ?? value} size={size} caption={caption} disabled={disabled} problem={problem} onChange={choose} />;
}
