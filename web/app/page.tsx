"use client";

import { ArrowRight, BookOpen } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { AnswerCard } from "@/components/AnswerCard";
import { TooltipProvider } from "@/components/ui/tooltip";
import { API, formatDate } from "@/lib/format";
import { useAsk } from "@/lib/useAsk";

interface SuggestionGroup {
  theme: string;
  questions: string[];
}

interface Health {
  data_through: string;
  semantic_layer: { metrics: number; dimensions: number; entities: number };
  database: string;
  llm_provider: string;
}

export default function AskPage() {
  const { state, ask, reset } = useAsk();
  const [draft, setDraft] = useState("");
  const [groups, setGroups] = useState<SuggestionGroup[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetch(`${API}/api/suggestions`)
      .then((r) => r.json())
      .then((d) => setGroups(d.groups))
      .catch(() => setGroups([]));
    fetch(`${API}/api/health`)
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  const submit = useCallback(
    (question: string, resolved?: string) => {
      if (!question.trim()) return;
      setDraft(question);
      ask(question, resolved);
    },
    [ask],
  );

  // ⌘K starts a new question from anywhere; ⌘/ opens the dictionary.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key === "k") {
        event.preventDefault();
        reset();
        setDraft("");
        inputRef.current?.focus();
      }
      if ((event.metaKey || event.ctrlKey) && event.key === "/") {
        event.preventDefault();
        window.location.href = "/dictionary";
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [reset]);

  const started = Boolean(state.question);

  return (
    <TooltipProvider delay={200}>
      <div className="min-h-dvh">
        <main className="mx-auto w-full max-w-3xl px-4 py-10 sm:px-6 sm:py-16">
          <header className="mb-8">
            <h1 className="text-title">Clara</h1>
            <p className="mt-1 text-small text-ink-muted">
              Ask a business question. Get a number you can check — or an honest
              refusal.
            </p>
          </header>

          <form
            onSubmit={(event) => {
              event.preventDefault();
              submit(draft);
            }}
            className="relative"
          >
            <label htmlFor="question" className="sr-only">
              Your question
            </label>
            <input
              id="question"
              ref={inputRef}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              // A real example, not "Ask me anything" — the placeholder is the
              // clearest signal of what this thing is for.
              placeholder="What was net revenue by month last year?"
              autoComplete="off"
              className="w-full rounded-sm border border-rule bg-surface py-3 pl-4 pr-12 text-base outline-none transition-colors placeholder:text-ink-muted/70 focus:border-ink-muted"
            />
            <button
              type="submit"
              disabled={!draft.trim() || state.streaming}
              aria-label="Ask"
              className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-sm p-2 text-ink-muted transition-colors hover:text-ink disabled:opacity-40"
            >
              <ArrowRight size={16} />
            </button>
          </form>

          {/* Sets expectations about scope BEFORE the user hits a wall. */}
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-micro text-ink-muted">
            {health && (
              <span className="font-mono tnum">
                {health.semantic_layer.metrics} metrics ·{" "}
                {health.semantic_layer.dimensions} dimensions · data through{" "}
                {formatDate(health.data_through)}
              </span>
            )}
            <Link
              href="/dictionary"
              className="inline-flex items-center gap-1 underline-offset-2 hover:text-ink hover:underline"
            >
              <BookOpen size={11} aria-hidden="true" /> Data dictionary
            </Link>
            {health?.database === "unreachable" && (
              <span style={{ color: "var(--caution)" }}>
                Database unreachable — run{" "}
                <code className="font-mono">docker compose up -d &amp;&amp; make seed</code>
              </span>
            )}
          </div>

          {started ? (
            <div className="mt-8">
              <AnswerCard state={state} onAsk={submit} />
            </div>
          ) : (
            <EmptyState groups={groups} onPick={submit} />
          )}
        </main>
      </div>
    </TooltipProvider>
  );
}

/**
 * The empty state is a working surface, not decoration.
 *
 * A blank input is the number one reason tools like this go unused: people do
 * not know what they are allowed to ask. Two of these deliberately fail — one
 * triggers a clarification, one an abstention — because those are the parts of
 * the product worth seeing.
 */
function EmptyState({
  groups,
  onPick,
}: {
  groups: SuggestionGroup[];
  onPick: (question: string) => void;
}) {
  if (groups.length === 0) return null;

  return (
    <section className="mt-10">
      <h2 className="mb-4 text-micro uppercase tracking-wide text-ink-muted">
        Try one of these
      </h2>
      <div className="grid gap-x-6 gap-y-5 sm:grid-cols-2">
        {groups.map((group) => (
          <div key={group.theme}>
            <h3 className="mb-2 text-small font-medium">{group.theme}</h3>
            <ul className="space-y-1.5">
              {group.questions.map((question) => (
                <li key={question}>
                  <button
                    type="button"
                    onClick={() => onPick(question)}
                    className="w-full rounded-sm border border-rule bg-surface px-3 py-2 text-left text-small transition-colors hover:border-ink-muted"
                  >
                    {question}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <p className="mt-5 text-micro text-ink-muted">
        The last two are there on purpose. One is genuinely ambiguous and Clara
        will ask rather than guess; the other has no defined metric behind it and
        Clara will say so.
      </p>
    </section>
  );
}
