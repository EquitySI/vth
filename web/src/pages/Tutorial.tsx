import { Check, ChevronLeft, ChevronRight, Clipboard, Info, Lightbulb, Search, TriangleAlert } from "lucide-react";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { Page } from "../components/Layout";
import { useI18n, type MessageKey } from "../lib/i18n";
import { Badge, Empty, Segmented, Tabs } from "../components/ui";
import {
  GLOSSARY_TERMS,
  LEVEL_LABELS,
  TOPIC_LABELS,
  TUTORIAL_LESSONS,
  type GlossaryItem,
  type TutorialBlock,
  type TutorialLesson,
  type TutorialLevel,
  type TutorialTopic,
} from "../content/tutorial";

type LevelFilter = "all" | TutorialLevel;
type TopicFilter = "all" | TutorialTopic;
type View = "lessons" | "glossary";

const LEVELS: TutorialLevel[] = ["basic", "intermediate", "advanced"];
const TOPICS: TutorialTopic[] = ["platform", "quant", "usage"];

const LEVEL_KIND: Record<TutorialLevel, "up" | "accent" | "warn"> = {
  basic: "up",
  intermediate: "accent",
  advanced: "warn",
};

const CALLOUT_STYLE = {
  info: { icon: Info, box: "border-accent bg-accent-bg", text: "text-accent", label: "tutorial.calloutInfo" },
  tip: { icon: Lightbulb, box: "border-good bg-good-bg", text: "text-good", label: "tutorial.calloutTip" },
  warning: { icon: TriangleAlert, box: "border-warn bg-warn-bg", text: "text-warn", label: "tutorial.calloutWarning" },
} as const satisfies Record<string, { icon: unknown; box: string; text: string; label: MessageKey }>;

/** Lower-case and strip Vietnamese diacritics so "toi uu" finds "tối ưu". */
export const fold = (s: string) =>
  s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d").replace(/Đ/g, "D").toLowerCase();

function blockText(b: TutorialBlock): string[] {
  switch (b.kind) {
    case "paragraph":
    case "heading":
      return [b.text];
    case "bullets":
      return b.items;
    case "code":
      return [b.title ?? "", b.code];
    case "callout":
      return [b.title, b.text];
    case "table":
      return [...b.headers, ...b.rows.flat()];
    case "terms":
      return b.items.flatMap((i) => [i.term, i.meaning]);
  }
}

const lessonHaystack = (l: TutorialLesson) =>
  fold([l.title, l.summary, ...l.keyTerms, ...l.blocks.flatMap(blockText)].join("\n"));

const glossaryHaystack = (g: GlossaryItem) => fold([g.term, g.meaning, g.notes ?? ""].join("\n"));

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function CodeBlock({ language, title, code }: { language: string; title?: string; code: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    if (!(await copyText(code))) return;
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <figure className="card overflow-hidden" data-testid="tutorial-code">
      <figcaption className="flex items-center justify-between gap-2 border-b border-line bg-panel2 px-3 py-1.5 text-xs text-muted">
        <span className="min-w-0 truncate">
          {title && <span className="mr-2 text-fg">{title}</span>}
          <span className="code">{language}</span>
        </span>
        <button className="btn btn-sm" onClick={() => void copy()} aria-label={copied ? t("common.copied") : t("tutorial.copyCode")}>
          {copied ? <Check size={12} /> : <Clipboard size={12} />} {copied ? t("common.copied") : t("common.copy")}
        </button>
      </figcaption>
      <pre className="m-0 overflow-auto px-3 py-2.5 font-mono text-xs leading-relaxed"><code>{code}</code></pre>
    </figure>
  );
}

function Block({ block }: { block: TutorialBlock }): ReactNode {
  const { t } = useI18n();
  switch (block.kind) {
    case "paragraph":
      return <p className="leading-relaxed">{block.text}</p>;
    case "heading":
      return <h3 className="mt-3 text-base font-semibold">{block.text}</h3>;
    case "bullets":
      return (
        <ul className="ml-5 list-disc space-y-1 leading-relaxed">
          {block.items.map((item, i) => <li key={i}>{item}</li>)}
        </ul>
      );
    case "code":
      return <CodeBlock language={block.language} title={block.title} code={block.code} />;
    case "callout": {
      const s = CALLOUT_STYLE[block.tone];
      const Icon = s.icon;
      return (
        <aside className={`rounded-xl border-l-4 px-3.5 py-2.5 ${s.box}`} data-tone={block.tone} data-testid={`tutorial-callout-${block.tone}`} role="note">
          <div className={`mb-1 flex items-center gap-1.5 font-semibold ${s.text}`}><Icon size={14} /> <span className="sr-only">{t(s.label)}: </span>{block.title}</div>
          <p className="leading-relaxed">{block.text}</p>
        </aside>
      );
    }
    case "table":
      return (
        <div className="card overflow-auto">
          <table className="grid" data-testid="tutorial-table">
            <thead><tr>{block.headers.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
            <tbody>{block.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
          </table>
        </div>
      );
    case "terms":
      return (
        <dl className="card grid gap-x-4 gap-y-2 p-3" style={{ gridTemplateColumns: "minmax(110px, max-content) 1fr" }} data-testid="tutorial-terms">
          {block.items.map((t, i) => (
            <div key={i} className="contents">
              <dt className="font-mono font-semibold text-accent">{t.term}</dt>
              <dd className="m-0 leading-relaxed">{t.meaning}</dd>
            </div>
          ))}
        </dl>
      );
  }
}

function LessonReader({ lesson, prev, next, onOpen }: {
  lesson: TutorialLesson;
  prev?: TutorialLesson;
  next?: TutorialLesson;
  onOpen: (id: string) => void;
}) {
  const { t } = useI18n();
  return (
    <article className="card flex min-w-0 flex-col gap-3 p-5" aria-label={lesson.title} data-testid="tutorial-reader">
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge kind={LEVEL_KIND[lesson.level]}>{LEVEL_LABELS[lesson.level].label}</Badge>
          <Badge>{TOPIC_LABELS[lesson.topic].label}</Badge>
          <span className="text-xs text-muted">{t("tutorial.readMinutes", { n: lesson.readMinutes })}</span>
        </div>
        <h2 className="text-xl font-semibold leading-snug">{lesson.title}</h2>
        <p className="text-muted">{lesson.summary}</p>
        {lesson.keyTerms.length > 0 && (
          <div className="flex flex-wrap gap-1.5" aria-label={t("tutorial.keyTerms")}>
            {lesson.keyTerms.map((k) => <span key={k} className="code">{k}</span>)}
          </div>
        )}
      </header>
      <div className="flex flex-col gap-3">
        {lesson.blocks.map((b, i) => <Block key={i} block={b} />)}
      </div>
      <nav className="mt-2 flex items-center justify-between gap-2 border-t border-line pt-3" aria-label={t("tutorial.lessonNav")}>
        <button className="btn" disabled={!prev} onClick={() => prev && onOpen(prev.id)} title={prev?.title}>
          <ChevronLeft size={14} /> {t("tutorial.previous")}
        </button>
        <button className="btn btn-primary" disabled={!next} onClick={() => next && onOpen(next.id)} title={next?.title}>
          {t("tutorial.next")} <ChevronRight size={14} />
        </button>
      </nav>
    </article>
  );
}

function Glossary({ items }: { items: GlossaryItem[] }) {
  const { t } = useI18n();
  if (!items.length) return <Empty>{t("tutorial.noTerm")}</Empty>;
  return (
    <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))" }} data-testid="tutorial-glossary">
      {items.map((g) => (
        <section key={g.term} className="card flex flex-col gap-1.5 p-3.5" data-testid="glossary-item">
          <div className="flex items-start justify-between gap-2">
            <h3 className="font-mono text-sm font-semibold text-accent">{g.term}</h3>
            <Badge>{TOPIC_LABELS[g.topic].label}</Badge>
          </div>
          <p className="leading-relaxed">{g.meaning}</p>
          {g.notes && <p className="text-xs text-muted">{g.notes}</p>}
        </section>
      ))}
    </div>
  );
}

export function Tutorial() {
  const { t } = useI18n();
  const [params, setParams] = useSearchParams();
  const [level, setLevel] = useState<LevelFilter>("all");
  const [topic, setTopic] = useState<TopicFilter>("all");
  const [query, setQuery] = useState("");
  const readerTop = useRef<HTMLDivElement>(null);

  const view: View = params.get("view") === "glossary" ? "glossary" : "lessons";
  const lessonParam = params.get("lesson");
  const needle = fold(query.trim());

  const sorted = useMemo(() => [...TUTORIAL_LESSONS].sort((a, b) => a.order - b.order), []);
  const haystacks = useMemo(() => new Map(sorted.map((l) => [l.id, lessonHaystack(l)])), [sorted]);

  const lessons = useMemo(
    () =>
      sorted.filter(
        (l) =>
          (level === "all" || l.level === level) &&
          (topic === "all" || l.topic === topic) &&
          (!needle || (haystacks.get(l.id) ?? "").includes(needle)),
      ),
    [sorted, haystacks, level, topic, needle],
  );

  const glossary = useMemo(
    () =>
      GLOSSARY_TERMS.filter(
        (g) => (topic === "all" || g.topic === topic) && (!needle || glossaryHaystack(g).includes(needle)),
      ),
    [topic, needle],
  );

  // A deep link keeps its lesson even when a filter hides it from the outline.
  const requested = sorted.find((l) => l.id === lessonParam);
  const active = (requested && lessons.includes(requested) ? requested : undefined) ?? lessons[0] ?? requested;
  const pos = active ? lessons.indexOf(active) : -1;
  const prev = pos > 0 ? lessons[pos - 1] : undefined;
  const next = pos >= 0 && pos < lessons.length - 1 ? lessons[pos + 1] : undefined;

  const update = (change: (p: URLSearchParams) => void) =>
    setParams((p) => {
      const n = new URLSearchParams(p);
      change(n);
      return n;
    });
  const openLesson = (id: string) => {
    update((p) => { p.set("lesson", id); p.delete("view"); });
    readerTop.current?.scrollIntoView?.({ block: "start" });
  };
  const setView = (v: View) => update((p) => { if (v === "glossary") p.set("view", "glossary"); else p.delete("view"); });

  const showingCount = view === "lessons"
    ? t("tutorial.countLessons", { shown: lessons.length, total: sorted.length })
    : t("tutorial.countTerms", { shown: glossary.length, total: GLOSSARY_TERMS.length });

  return (
    <Page
      title={t("tutorial.title")}
      sub={t("tutorial.sub")}
      actions={<Tabs<View> value={view} onChange={setView} options={[
        { id: "lessons", label: t("tutorial.tabLessons"), n: sorted.length },
        { id: "glossary", label: t("tutorial.tabGlossary"), n: GLOSSARY_TERMS.length },
      ]} />}
    >
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative min-w-[220px] max-w-md flex-1">
          <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
          <input
            className="input !pl-8"
            type="search"
            aria-label={t("tutorial.searchLabel")}
            placeholder={view === "lessons" ? t("tutorial.searchLessons") : t("tutorial.searchGlossary")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        {view === "lessons" && (
          <Segmented<LevelFilter> label={t("tutorial.levelLabel")} value={level} onChange={setLevel} options={[
            { id: "all", label: t("tutorial.allLevels") },
            ...LEVELS.map((id) => ({ id, label: LEVEL_LABELS[id].label })),
          ]} />
        )}
        <Segmented<TopicFilter> label={t("tutorial.topicLabel")} value={topic} onChange={setTopic} options={[
          { id: "all", label: t("tutorial.allTopics") },
          ...TOPICS.map((id) => ({ id, label: TOPIC_LABELS[id].label })),
        ]} />
        <span className="text-xs text-muted" aria-live="polite" data-testid="tutorial-count">{showingCount}</span>
      </div>

      {view === "glossary" ? (
        <Glossary items={glossary} />
      ) : (
        <div ref={readerTop} className="grid items-start gap-4" style={{ gridTemplateColumns: "minmax(220px, 300px) minmax(0, 1fr)" }}>
          <nav className="card sticky top-14 flex max-h-[calc(100vh-7rem)] flex-col gap-3 overflow-auto p-2.5" aria-label={t("tutorial.outline")}>
            {lessons.length === 0 && <Empty>{t("tutorial.noLesson")}</Empty>}
            {LEVELS.map((lv) => {
              const group = lessons.filter((l) => l.level === lv);
              if (!group.length) return null;
              return (
                <div key={lv} className="flex flex-col gap-0.5" role="group" aria-label={LEVEL_LABELS[lv].label}>
                  <div className="px-2 pb-0.5 text-[11px] font-medium uppercase tracking-wide text-muted" title={LEVEL_LABELS[lv].description}>
                    {LEVEL_LABELS[lv].label}
                  </div>
                  {group.map((l) => (
                    <button
                      key={l.id}
                      className={`rounded-lg px-2.5 py-1.5 text-left ${l.id === active?.id ? "bg-accent-bg text-fg" : "text-muted hover:bg-hover hover:text-fg"}`}
                      aria-current={l.id === active?.id ? "true" : undefined}
                      onClick={() => openLesson(l.id)}
                    >
                      <span className="mr-1.5 text-xs opacity-70">{l.order}.</span>{l.title}
                    </button>
                  ))}
                </div>
              );
            })}
          </nav>
          {active ? (
            <LessonReader lesson={active} prev={prev} next={next} onOpen={openLesson} />
          ) : (
            <Empty>{t("tutorial.pickDifferent")}</Empty>
          )}
        </div>
      )}
    </Page>
  );
}
