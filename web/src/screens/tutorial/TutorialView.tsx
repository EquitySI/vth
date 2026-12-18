import { useEffect, type ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { GlossaryItem, TutorialCourse, TutorialLesson, TutorialLevel, TutorialProgress } from "./content/types";
import {
  Badge,
  Button,
  DocContents,
  DocHeader,
  DocJump,
  DocLetter,
  DocMarked,
  DocOutline,
  DocPage,
  DocResult,
  DocResults,
  DocSearch,
  DocTermRow,
  DocUsed,
  EmptyState,
  Menu,
  Notice,
  Screen,
  Skeleton,
  Stack,
  Text,
  jumpTo,
  type DocGroup,
} from "../../design/primitives";
import { LessonBody } from "./LessonBody";
import {
  ALPHABET,
  GLOSSARY,
  hrefOf,
  highlight,
  lettersOf,
  lessonIds,
  matches,
  outlineOf,
  percentRead,
  search,
  shortTitle,
  usedIn,
  viewOf,
  type TutorialAddress,
} from "./tutorial";

// The Tutorial (PC only): six lessons from the basics to the advanced, and a glossary of 66 terms. A contents column
// at the left, the lesson (or the glossary, or the results of a search) in the middle, and the lesson's headings at the
// right where there is room. The page scrolls as one document; the lesson's header stays at the top.

export interface TutorialViewProps {
  state: ScreenState<TutorialCourse>;
  address: TutorialAddress;
  progress: TutorialProgress;
  /** Go to a place of the Tutorial; `replace` keeps the history as it is (a search typed letter by letter). */
  onAddress: (next: Partial<TutorialAddress>, options?: { replace?: boolean | undefined }) => void;
  onRead: (lesson: string, read: boolean) => void;
  onRetry: () => void;
}

const LEVELS: readonly TutorialLevel[] = ["basic", "intermediate", "advanced"];

const minutes = (lesson: TutorialLesson) => `${lesson.readMinutes} min`;

function Loaded({ course, address, progress, onAddress, onRead }: Omit<TutorialViewProps, "state" | "onRetry"> & { course: TutorialCourse }) {
  const page = viewOf(course, address);
  const ids = lessonIds(course);
  const read = progress.read.filter((id) => ids.includes(id));
  const percent = percentRead(progress, ids);
  const here = page.kind === "lesson" ? page.lesson.id : page.kind === "glossary" ? GLOSSARY : "";

  const groups: DocGroup[] = [
    ...LEVELS.map((level) => ({
      id: level,
      label: course.levels[level].label,
      entries: course.lessons
        .filter((lesson) => lesson.level === level)
        .map((lesson) => ({
          id: lesson.id,
          label: shortTitle(lesson.title),
          meta: minutes(lesson),
          number: lesson.order,
          href: hrefOf({ lesson: lesson.id }),
          onPress: () => onAddress({ lesson: lesson.id }),
          current: here === lesson.id,
          done: read.includes(lesson.id),
          verbatim: true,
        })),
    })).filter((group) => group.entries.length > 0),
    {
      id: "reference",
      label: "Reference",
      entries: [
        {
          id: GLOSSARY,
          label: "Glossary",
          meta: `${course.glossary.length} terms`,
          icon: "book" as const,
          href: hrefOf({ lesson: GLOSSARY }),
          onPress: () => onAddress({ lesson: GLOSSARY }),
          current: here === GLOSSARY,
        },
      ],
    },
  ];

  const contents = (
    <DocContents
      label="Tutorial contents"
      readWord="read"
      progress={{ label: "Lessons read", value: percent / 100, text: `${read.length} of ${ids.length} read · ${percent}%` }}
      groups={groups}
    />
  );
  const narrow = (
    <Menu
      label="Contents"
      icon="menu"
      groups={groups.map((group) => ({
        id: group.id,
        label: group.label,
        items: group.entries.map((entry) => ({
          id: entry.id,
          label: entry.number ? `${entry.number}. ${entry.label}` : entry.label,
          hint: entry.meta,
          checked: entry.current ?? false,
          icon: entry.done ? ("check" as const) : undefined,
        })),
      }))}
      onPick={(id) => onAddress({ lesson: id })}
    />
  );

  if (page.kind === "lesson") {
    const { lesson } = page;
    const done = read.includes(lesson.id);
    const outline = outlineOf(lesson);
    return (
      <DocPage
        contents={contents}
        menu={narrow}
        rail={outline.length > 0 ? <DocOutline label="On this page" items={outline} /> : undefined}
      >
        <DocHeader
          title={`${lesson.order}. ${lesson.title}`}
          level={course.levels[lesson.level].label}
          minutes={minutes(lesson)}
          summary={lesson.summary}
          actions={
            <>
              {done ? <Badge label="Read" tone="success" icon="check" /> : null}
              <Button
                variant={done ? "secondary" : "primary"}
                icon="check"
                label="Mark as read"
                pressed={done}
                onPress={() => onRead(lesson.id, !done)}
              />
            </>
          }
        />
        <LessonBody
          key={`${lesson.id}:${page.term}`}
          course={course}
          lesson={lesson}
          openTerm={page.term}
          onOpen={(to, term) => onAddress({ lesson: to, term: term ?? "" })}
        />
      </DocPage>
    );
  }

  if (page.kind === "search") {
    const { hits, total } = search(course, page.q);
    return (
      <DocPage contents={contents} menu={narrow}>
        <Stack gap={3}>
          <Text weight="medium">{total === 0 ? "No results" : `${total} results`}</Text>
          {total > hits.length ? <Text tone="muted">{`Showing the first ${hits.length}. Add a word to narrow the search.`}</Text> : null}
          {total === 0 ? (
            <EmptyState
              icon="search"
              title={`No results for “${page.q}”`}
              action={{ label: "Clear search", onPress: () => onAddress({ q: "" }, { replace: true }), variant: "secondary" }}
            >
              <Text tone="muted">Nothing in the lessons or the glossary matches. Try a shorter word, or look through the glossary.</Text>
            </EmptyState>
          ) : (
            <DocResults label="Search results">
              {hits.map((hit) =>
                hit.kind === "term" ? (
                  <DocResult
                    key={`term:${hit.term.id}`}
                    kind="Term"
                    title={<DocMarked runs={highlight(hit.term.term, page.q)} />}
                    snippet={<DocMarked runs={highlight(hit.term.meaning, page.q)} />}
                    href={hrefOf({ lesson: GLOSSARY, term: hit.term.id })}
                    onPress={() => onAddress({ lesson: GLOSSARY, term: hit.term.id })}
                  />
                ) : (
                  <DocResult
                    key={`lesson:${hit.lesson.id}:${hit.section}:${hit.snippet.slice(0, 24)}`}
                    kind={`Lesson ${hit.lesson.order}`}
                    title={<DocMarked runs={highlight(hit.lesson.title, page.q)} />}
                    section={hit.section === hit.lesson.title ? undefined : hit.section}
                    snippet={<DocMarked runs={highlight(hit.snippet, page.q)} />}
                    href={hrefOf({ lesson: hit.lesson.id })}
                    onPress={() => onAddress({ lesson: hit.lesson.id })}
                  />
                ),
              )}
            </DocResults>
          )}
        </Stack>
      </DocPage>
    );
  }

  return <Glossary course={course} q={page.q} term={page.term} contents={contents} narrow={narrow} onAddress={onAddress} />;
}

function Glossary({
  course,
  q,
  term,
  contents,
  narrow,
  onAddress,
}: {
  course: TutorialCourse;
  q: string;
  term: string;
  contents: ReactNode;
  narrow: ReactNode;
  onAddress: TutorialViewProps["onAddress"];
}) {
  const used = usedIn(course);
  const shown = course.glossary.filter((item) => q === "" || matches(item.term, q) || matches(item.meaning, q));
  const letters = lettersOf(shown);
  useEffect(() => {
    if (term !== "") {
      jumpTo(`term-${term}`);
    }
  }, [term]);
  const lessonOf = new Map(course.lessons.map((lesson) => [lesson.order, lesson]));
  const row = (item: GlossaryItem) => (
    <DocTermRow
      key={item.id}
      id={item.id}
      term={<DocMarked runs={highlight(item.term, q)} />}
      brief={item.meaning}
      topic={course.topics[item.topic].label}
      open={term === item.id}
      onToggle={() => onAddress({ lesson: GLOSSARY, term: term === item.id ? "" : item.id, q }, { replace: true })}
    >
      <Text>
        <DocMarked runs={highlight(item.meaning, q)} />
      </Text>
      {item.notes ? <Text tone="muted">{item.notes}</Text> : null}
      <DocUsed label="Used in">
        {(used.get(item.id) ?? []).length === 0 ? (
          <Text tone="muted">No lesson uses it yet</Text>
        ) : (
          (used.get(item.id) ?? []).map((order) => (
            <Button
              key={order}
              variant="link"
              size="sm"
              label={`Lesson ${order}`}
              context={lessonOf.get(order)?.title}
              onPress={() => onAddress({ lesson: lessonOf.get(order)?.id ?? "", term: item.id })}
            />
          ))
        )}
      </DocUsed>
    </DocTermRow>
  );
  return (
    <DocPage contents={contents} menu={narrow}>
      <Stack gap={2}>
        <Text weight="medium">{q === "" ? `${course.glossary.length} terms` : `${shown.length} of ${course.glossary.length} terms`}</Text>
        <DocJump label="Jump to a letter" letters={ALPHABET.map((letter) => ({ letter, enabled: letters.some((group) => group.letter === letter) }))} />
        {shown.length === 0 ? (
          <EmptyState icon="search" title={`No term matches “${q}”`} action={{ label: "Clear search", onPress: () => onAddress({ lesson: GLOSSARY, q: "" }, { replace: true }), variant: "secondary" }}>
            <Text tone="muted">Try a shorter word.</Text>
          </EmptyState>
        ) : (
          letters.map((group) => (
            <DocLetter key={group.letter} letter={group.letter}>
              {group.items.map(row)}
            </DocLetter>
          ))
        )}
      </Stack>
    </DocPage>
  );
}

export function TutorialView(props: TutorialViewProps) {
  const { state, address, onAddress, onRetry } = props;
  const course = state.data;
  const search = (
    <DocSearch
      label="Search the tutorial"
      placeholder="Search lessons and terms"
      value={address.q}
      onChange={(q) => onAddress({ ...address, q }, { replace: true })}
    />
  );
  return (
    <Screen title="Tutorial" subtitle="Six lessons and a glossary, from the basics to the advanced" aside={course ? search : undefined}>
      {state.status === "loading" ? (
        <Skeleton label="Loading the lessons" shape="detail" rows={8} slow={state.slow} />
      ) : state.status === "error" || course === null ? (
        <Notice tone="danger" title="The lesson did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The lessons did not load."}
        </Notice>
      ) : (
        <Loaded {...props} course={course} />
      )}
    </Screen>
  );
}
