import type { GlossaryItem, TutorialCourse, TutorialLesson } from "./content/types";
import {
  DocBody,
  DocCallout,
  DocCode,
  DocHeading,
  DocList,
  DocNext,
  DocParagraph,
  DocTable,
  DocTermLink,
  DocTerms,
  Notice,
} from "../../design/primitives";
import { drawn, hrefOf, nextLesson, type Part } from "./tutorial";

// The text of one lesson: its blocks drawn with the document primitives. A word the glossary defines is a link that
// opens a small card (the first time the lesson uses it); the key terms at the end open the glossary.

const KIND = { info: "Note", tip: "Tip", warning: "Warning", example: "Example" } as const;

export interface LessonBodyProps {
  course: TutorialCourse;
  lesson: TutorialLesson;
  /** The term whose card is drawn open: the address's `term=`. */
  openTerm: string;
  /** Open a place of the Tutorial: another lesson, a term in the glossary. */
  onOpen: (lesson: string, term?: string) => void;
}

function Parts({ parts, openTerm, onOpen }: { parts: readonly Part[]; openTerm: string; onOpen: (term: GlossaryItem) => void }) {
  return (
    <>
      {parts.map((part, index) =>
        part.term ? (
          <DocTermLink
            key={index}
            term={part.term.term}
            meaning={part.term.meaning}
            notes={part.term.notes}
            openLabel="Open in the glossary"
            defaultOpen={part.term.id === openTerm}
            onOpen={() => onOpen(part.term as GlossaryItem)}
          >
            {part.text}
          </DocTermLink>
        ) : (
          part.text
        ),
      )}
    </>
  );
}

export function LessonBody({ course, lesson, openTerm, onOpen }: LessonBodyProps) {
  const blocks = drawn(lesson, course.glossary);
  const glossary = new Map(course.glossary.map((item) => [item.term.toLowerCase(), item]));
  const next = nextLesson(course, lesson.id);
  const inGlossary = (item: GlossaryItem) => onOpen("glossary", item.id);
  return (
    <DocBody>
      {course.untranslated?.includes(lesson.id) ? (
        <Notice tone="info" title="Not translated yet">
          This lesson is shown in the other language until it is translated.
        </Notice>
      ) : null}
      {blocks.map((block, index) => {
        switch (block.kind) {
          case "heading":
            return (
              <DocHeading key={index} id={block.id}>
                {block.text}
              </DocHeading>
            );
          case "paragraph":
            return (
              <DocParagraph key={index}>
                <Parts parts={block.parts} openTerm={openTerm} onOpen={inGlossary} />
              </DocParagraph>
            );
          case "bullets":
            return <DocList key={index} items={block.items.map((parts, at) => <Parts key={at} parts={parts} openTerm={openTerm} onOpen={inGlossary} />)} />;
          case "code":
            return (
              <DocCode key={index} label={`${block.title ?? "Code"}, ${block.language}`} title={block.title} language={block.language}>
                {block.code}
              </DocCode>
            );
          case "callout":
            return (
              <DocCallout key={index} tone={block.tone} kind={KIND[block.tone]} title={block.title}>
                {block.text}
              </DocCallout>
            );
          case "table":
            return <DocTable key={index} label={`Table ${index + 1} of ${lesson.title}`} head={block.headers} rows={block.rows} />;
          case "terms":
            return (
              <DocTerms
                key={index}
                label="Key terms"
                items={block.items.map((item) => {
                  const known = glossary.get(item.term.toLowerCase());
                  return {
                    term: item.term,
                    meaning: item.meaning,
                    onOpen: known ? () => inGlossary(known) : undefined,
                  };
                })}
              />
            );
        }
      })}
      {next ? <DocNext label="Next lesson" title={`${next.order}. ${next.title}`} href={hrefOf({ lesson: next.id })} onPress={() => onOpen(next.id)} /> : null}
    </DocBody>
  );
}
