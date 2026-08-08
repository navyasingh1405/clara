"use client";

import { Download, RotateCcw, Send, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Chart } from "@/components/Chart";
import { ConfidenceChip } from "@/components/ConfidenceChip";
import { ProvenanceRail, RunningRail } from "@/components/ProvenanceRail";
import { ResultTable } from "@/components/ResultTable";
import { SqlPanel } from "@/components/SqlPanel";
import { formatCost, formatDate, formatDuration, toCsv } from "@/lib/format";
import type { AnswerState } from "@/lib/types";

export function AnswerCard({
  state,
  onAsk,
}: {
  state: AnswerState;
  onAsk: (question: string, resolved?: string) => void;
}) {
  const [showSql, setShowSql] = useState(false);

  if (state.error) return <ErrorCard state={state} />;
  if (state.streaming && !state.outcome)
    return (
      <Card>
        <p className="mb-3 text-lead">{state.question}</p>
        <RunningRail steps={state.steps} />
      </Card>
    );

  if (state.outcome === "clarify" && state.clarify)
    return <ClarifyCard state={state} onAsk={onAsk} />;
  if (state.outcome === "abstain" && state.abstain)
    return <AbstainCard state={state} onAsk={onAsk} />;
  if (state.outcome === "meta" || state.outcome === "out_of_scope")
    return <MetaCard state={state} onAsk={onAsk} />;

  const caution = state.provenance?.sanity?.filter((s) => s.severity !== "info") ?? [];
  const metricColumn = state.chart?.y ?? state.provenance?.metrics?.[0]?.name;

  return (
    <Card>
      <p className="mb-3 text-lead">{state.question}</p>

      <div data-state={state.confidence?.level ?? "pending"} className="relative">
        <div className="rail" aria-hidden="true">
          <div className="rail-fill" style={{ ["--fill" as string]: "100%" }} />
        </div>

        <div className="space-y-4 pl-5">
          {state.confidence && <ConfidenceChip confidence={state.confidence} />}

          {caution.length > 0 && (
            <div
              data-state="medium"
              className="rounded-sm border px-3 py-2"
              style={{ borderColor: "var(--signal)", background: "var(--signal-wash)" }}
            >
              {caution.map((note) => (
                <p key={note.check} className="flex gap-2 text-small">
                  <TriangleAlert
                    size={14}
                    className="mt-0.5 shrink-0"
                    style={{ color: "var(--signal)" }}
                    aria-hidden="true"
                  />
                  {note.message}
                </p>
              ))}
            </div>
          )}

          {state.chart && state.rows.length > 0 && (
            <Chart spec={state.chart} rows={state.rows} />
          )}

          {state.narration && <p className="text-base">{state.narration}</p>}

          {state.rows.length > 0 && (
            <ResultTable
              columns={state.columns}
              rows={state.rows}
              format={state.chart?.format}
              metricColumn={metricColumn}
            />
          )}
        </div>
      </div>

      <div className="mt-4 border-t border-rule pt-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-micro text-ink-muted">
          <button
            type="button"
            onClick={() => setShowSql((v) => !v)}
            className="hover:text-ink transition-colors"
            aria-expanded={showSql}
          >
            SQL
          </button>
          <span aria-hidden="true">·</span>
          <ProvenanceRailInline state={state} />
          <span aria-hidden="true">·</span>
          <span>Data through {formatDate(state.provenance?.data_through)}</span>
          <span aria-hidden="true">·</span>
          <span className="font-mono tnum">
            {formatCost(state.provenance?.cost_usd)} · {formatDuration(state.durationMs)}
          </span>
          <span className="ml-auto flex items-center gap-3">
            <button
              type="button"
              onClick={() => downloadCsv(state)}
              className="inline-flex items-center gap-1 hover:text-ink transition-colors"
            >
              <Download size={12} aria-hidden="true" /> CSV
            </button>
            <button
              type="button"
              onClick={() => onAsk(state.question)}
              className="inline-flex items-center gap-1 hover:text-ink transition-colors"
            >
              <RotateCcw size={12} aria-hidden="true" /> Re-run
            </button>
          </span>
        </div>

        {showSql && state.sql && (
          <div className="mt-3">
            <SqlPanel sql={state.sql} provenance={state.provenance} />
          </div>
        )}

        {state.provenance?.caveats && state.provenance.caveats.length > 0 && (
          <details className="mt-3">
            <summary className="cursor-pointer text-micro text-ink-muted hover:text-ink">
              {state.provenance.caveats.length} caveat
              {state.provenance.caveats.length === 1 ? "" : "s"} on these definitions
            </summary>
            <ul className="mt-2 space-y-1.5">
              {state.provenance.caveats.map((caveat) => (
                <li key={caveat} className="text-micro text-ink-muted">
                  — {caveat}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </Card>
  );
}

function ProvenanceRailInline({ state }: { state: AnswerState }) {
  return (
    <span className="contents">
      <ProvenanceRail
        steps={state.steps}
        level={state.confidence?.level}
        streaming={false}
      />
    </span>
  );
}

/* -------------------------------------------------------------------------- */
/* Clarification — inline, never a modal.                                     */
/* -------------------------------------------------------------------------- */

function ClarifyCard({
  state,
  onAsk,
}: {
  state: AnswerState;
  onAsk: (question: string, resolved?: string) => void;
}) {
  return (
    <Card>
      <p className="mb-3 text-lead">{state.question}</p>
      <div data-state="medium" className="relative">
        <div className="rail" aria-hidden="true">
          <div className="rail-fill" style={{ ["--fill" as string]: "100%" }} />
        </div>
        <div className="pl-5">
          <p className="text-base">{state.clarify!.question}</p>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {state.clarify!.options.map((option) => (
              <button
                key={option.value}
                type="button"
                onClick={() => onAsk(state.question, option.value)}
                className="rounded-sm border border-rule bg-surface p-3 text-left transition-colors hover:border-ink-muted"
              >
                <span className="block text-small font-medium">{option.label}</span>
                <span className="mt-1 block text-micro text-ink-muted">
                  {option.description}
                </span>
              </button>
            ))}
          </div>
          <p className="mt-3 text-micro text-ink-muted">
            These give different answers, which is why I am asking rather than
            picking one.
          </p>
        </div>
      </div>
      <div className="mt-4 border-t border-rule pt-3">
        <ProvenanceRail steps={state.steps} level="medium" streaming={false} />
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Abstention — designed with the same care as a success.                     */
/* -------------------------------------------------------------------------- */

function AbstainCard({
  state,
  onAsk,
}: {
  state: AnswerState;
  onAsk: (question: string, resolved?: string) => void;
}) {
  const [showSql, setShowSql] = useState(false);
  const abstain = state.abstain!;

  const handoff = () => {
    const body = [
      `Question: ${abstain.handoff.question}`,
      "",
      abstain.handoff.sql ? `Attempted SQL:\n${abstain.handoff.sql}` : "No SQL was produced.",
      "",
      abstain.handoff.errors.length ? `Errors:\n${abstain.handoff.errors.join("\n")}` : "",
    ].join("\n");
    navigator.clipboard.writeText(body);
  };

  return (
    <Card>
      <p className="mb-3 text-lead">{state.question}</p>
      <div data-state="abstain" className="relative">
        <div className="rail" aria-hidden="true">
          <div className="rail-fill" style={{ ["--fill" as string]: "100%" }} />
        </div>
        <div className="space-y-3 pl-5">
          <h3 className="text-title" style={{ color: "var(--signal)" }}>
            I&rsquo;m not confident about this one
          </h3>
          <p className="text-base">{abstain.reason}</p>

          {abstain.suggestions.length > 0 && (
            <div>
              <p className="mb-2 text-small text-ink-muted">Here is what I can answer:</p>
              <div className="flex flex-wrap gap-2">
                {abstain.suggestions.map((suggestion) => (
                  <button
                    key={suggestion.name}
                    type="button"
                    onClick={() => onAsk(suggestion.question)}
                    className="rounded-sm border border-rule bg-surface px-2.5 py-1.5 text-small transition-colors hover:border-ink-muted"
                  >
                    {suggestion.question}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-4 pt-1 text-micro text-ink-muted">
            {abstain.attempted_sql && (
              <button
                type="button"
                onClick={() => setShowSql((v) => !v)}
                className="hover:text-ink transition-colors"
                aria-expanded={showSql}
              >
                {showSql ? "Hide" : "Show"} the query I would have run
              </button>
            )}
            <button
              type="button"
              onClick={handoff}
              className="inline-flex items-center gap-1 hover:text-ink transition-colors"
            >
              <Send size={12} aria-hidden="true" /> Send to an analyst
            </button>
          </div>

          {showSql && abstain.attempted_sql && (
            <div className="scroll-x rounded-sm border border-rule bg-surface p-3">
              <pre className="sql text-ink-muted">{abstain.attempted_sql}</pre>
            </div>
          )}
        </div>
      </div>
      <div className="mt-4 border-t border-rule pt-3">
        <ProvenanceRail steps={state.steps} level="low" streaming={false} />
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */

function MetaCard({
  state,
  onAsk,
}: {
  state: AnswerState;
  onAsk: (question: string) => void;
}) {
  return (
    <Card>
      <p className="mb-3 text-lead">{state.question}</p>
      <div data-state="high" className="relative">
        <div className="rail" aria-hidden="true">
          <div className="rail-fill" style={{ ["--fill" as string]: "100%" }} />
        </div>
        <div className="pl-5">
          <p className="mb-3 text-base">
            {state.outcome === "out_of_scope"
              ? "That is outside what this data covers. Here is what I do know about:"
              : "Here is everything I can answer questions about:"}
          </p>
          <ul className="grid gap-1.5 sm:grid-cols-2">
            {(state.meta?.metrics ?? []).map((metric) => (
              <li key={metric.name}>
                <button
                  type="button"
                  onClick={() => onAsk(`What is ${metric.label.toLowerCase()} by month?`)}
                  className="w-full rounded-sm border border-rule bg-surface px-2.5 py-1.5 text-left text-small transition-colors hover:border-ink-muted"
                >
                  {metric.label}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Card>
  );
}

function ErrorCard({ state }: { state: AnswerState }) {
  return (
    <Card>
      <p className="mb-3 text-lead">{state.question}</p>
      <div data-state="abstain" className="relative">
        <div className="rail" aria-hidden="true">
          <div className="rail-fill" style={{ ["--fill" as string]: "100%" }} />
        </div>
        <div className="pl-5">
          <h3 className="text-title" style={{ color: "var(--signal)" }}>
            Something broke before I could answer
          </h3>
          <p className="mt-2 text-base">{state.error!.message}</p>
          {state.error!.hint && (
            <p className="mt-1.5 text-small text-ink-muted">{state.error!.hint}</p>
          )}
        </div>
      </div>
    </Card>
  );
}

function Card({ children }: { children: React.ReactNode }) {
  return (
    <article className="rounded-sm border border-rule bg-surface/60 p-4 sm:p-5">
      {children}
    </article>
  );
}

function downloadCsv(state: AnswerState) {
  const blob = new Blob([toCsv(state.columns, state.rows)], {
    type: "text/csv;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `clara-${Date.now()}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
