"use client";

import { ArrowLeft, Search, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { API, formatDate } from "@/lib/format";
import type { Dictionary } from "@/lib/types";

/**
 * Every metric and dimension, with its definition, synonyms and caveats.
 *
 * This doubles as documentation of the semantic layer for anyone reviewing the
 * project — and it is the place a user goes after an abstention to find out
 * what Clara actually knows.
 */
export default function DictionaryPage() {
  const [dictionary, setDictionary] = useState<Dictionary | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    fetch(`${API}/api/semantic`)
      .then((r) => r.json())
      .then(setDictionary)
      .catch(() => setDictionary(null));
  }, []);

  const matches = useMemo(() => {
    if (!dictionary) return { metrics: [], dimensions: [] };
    const needle = query.trim().toLowerCase();
    const hit = (haystack: string[]) =>
      !needle || haystack.some((text) => text.toLowerCase().includes(needle));

    return {
      metrics: dictionary.metrics.filter((m) =>
        hit([m.name, m.label, m.description, ...m.synonyms]),
      ),
      dimensions: dictionary.dimensions.filter((d) =>
        hit([d.name, d.label, d.description, ...d.synonyms, ...d.values]),
      ),
    };
  }, [dictionary, query]);

  return (
    <div className="min-h-dvh">
      <main className="mx-auto w-full max-w-3xl px-4 py-10 sm:px-6 sm:py-14">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-micro text-ink-muted transition-colors hover:text-ink"
        >
          <ArrowLeft size={12} aria-hidden="true" /> Back to asking
        </Link>

        <header className="mt-4 mb-6">
          <h1 className="text-title">Data dictionary</h1>
          <p className="mt-1 text-small text-ink-muted">
            Everything Clara knows how to measure, and what each figure actually
            means.
            {dictionary && (
              <span className="font-mono tnum">
                {" "}
                {dictionary.summary.metrics} metrics ·{" "}
                {dictionary.summary.dimensions} dimensions ·{" "}
                {dictionary.summary.verified_queries} approved queries · data
                through {formatDate(dictionary.data_through)}
              </span>
            )}
          </p>
        </header>

        <div className="relative mb-8">
          <Search
            size={14}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-muted"
            aria-hidden="true"
          />
          <label htmlFor="dict-search" className="sr-only">
            Search the dictionary
          </label>
          <input
            id="dict-search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search metrics and dimensions"
            className="w-full rounded-sm border border-rule bg-surface py-2 pl-9 pr-3 text-small outline-none transition-colors placeholder:text-ink-muted/70 focus:border-ink-muted"
          />
        </div>

        {!dictionary && (
          <p className="text-small text-ink-muted">
            Could not reach the API on <code className="font-mono">{API}</code>.
            Start it with <code className="font-mono">make api</code>.
          </p>
        )}

        {matches.metrics.length > 0 && (
          <Section title="Metrics">
            {matches.metrics.map((metric) => (
              <Entry
                key={metric.name}
                name={metric.name}
                label={metric.label}
                description={metric.description}
                synonyms={metric.synonyms}
                sql={metric.sql}
                caveats={metric.caveats}
                footer={
                  <>
                    <span>{metric.type}</span>
                    <span>·</span>
                    <span>breaks down by {metric.dimensions.length} dimensions</span>
                    {metric.owner && (
                      <>
                        <span>·</span>
                        <span>owned by {metric.owner}</span>
                      </>
                    )}
                    {metric.verified_by && (
                      <>
                        <span>·</span>
                        <span>verified {metric.verified_by}</span>
                      </>
                    )}
                  </>
                }
              />
            ))}
          </Section>
        )}

        {matches.dimensions.length > 0 && (
          <Section title="Dimensions">
            {matches.dimensions.map((dimension) => (
              <Entry
                key={dimension.name}
                name={dimension.name}
                label={dimension.label}
                description={dimension.description}
                synonyms={dimension.synonyms}
                sql={dimension.sql}
                caveats={dimension.caveats}
                ambiguousWith={dimension.ambiguous_with}
                footer={
                  dimension.values.length > 0 ? (
                    <span className="font-mono">{dimension.values.join(" · ")}</span>
                  ) : null
                }
              />
            ))}
          </Section>
        )}

        {dictionary && matches.metrics.length + matches.dimensions.length === 0 && (
          <p className="text-small text-ink-muted">
            Nothing in the semantic layer matches “{query}”. That is exactly the
            reason Clara would abstain on a question about it.
          </p>
        )}
      </main>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-10">
      <h2 className="mb-3 text-micro uppercase tracking-wide text-ink-muted">{title}</h2>
      <div className="space-y-3">{children}</div>
    </section>
  );
}

function Entry({
  name,
  label,
  description,
  synonyms,
  sql,
  caveats,
  ambiguousWith,
  footer,
}: {
  name: string;
  label: string;
  description: string;
  synonyms: string[];
  sql: string;
  caveats: string[];
  ambiguousWith?: string[];
  footer?: React.ReactNode;
}) {
  return (
    <article className="rounded-sm border border-rule bg-surface p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 className="flex flex-wrap items-baseline gap-x-2">
          <span className="font-mono text-small">{name}</span>
          <span className="text-base">{label}</span>
        </h3>
        <Link
          href={`/?q=${encodeURIComponent(label)}`}
          className="text-micro text-ink-muted underline-offset-2 transition-colors hover:text-ink hover:underline"
        >
          Ask about this
        </Link>
      </div>

      <p className="mt-2 text-small">{description}</p>

      {synonyms.length > 0 && (
        <p className="mt-2 text-micro text-ink-muted">
          Also called: {synonyms.join(", ")}
        </p>
      )}

      {ambiguousWith && ambiguousWith.length > 0 && (
        <p
          data-state="medium"
          className="mt-2 flex gap-1.5 text-micro"
          style={{ color: "var(--signal)" }}
        >
          <TriangleAlert size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
          Easily confused with{" "}
          <span className="font-mono">{ambiguousWith.join(", ")}</span> — Clara asks
          rather than guessing between them.
        </p>
      )}

      <div className="scroll-x mt-2.5 rounded-sm border border-rule bg-paper/60 p-2.5">
        <code className="sql text-ink-muted">{sql}</code>
      </div>

      {caveats.length > 0 && (
        <ul className="mt-2.5 space-y-1">
          {caveats.map((caveat) => (
            <li key={caveat} className="text-micro text-ink-muted">
              — {caveat}
            </li>
          ))}
        </ul>
      )}

      {footer && (
        <div className="mt-2.5 flex flex-wrap items-center gap-x-2 text-micro text-ink-muted">
          {footer}
        </div>
      )}
    </article>
  );
}
