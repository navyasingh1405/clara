"use client";

import { Check, Minus } from "lucide-react";
import { useEffect, useRef, useState } from "react";

interface Frame {
  key: string;
  label: string;
  detail: string;
  ms: number;
  status?: "done" | "skipped";
}

interface Scenario {
  id: string;
  question: string;
  state: "high" | "medium" | "abstain";
  chip: string;
  frames: Frame[];
  outcome: React.ReactNode;
}

/**
 * The hero animation: the provenance rail actually running.
 *
 * These are recordings of real runs, not invented copy — the step labels,
 * details and durations are what the pipeline emits. Showing the mechanism
 * beats describing it, and it means the landing page cannot drift away from
 * what the product does without someone noticing.
 */
const SCENARIOS: Scenario[] = [
  {
    id: "answer",
    question: "What was net revenue by month?",
    state: "high",
    chip: "High confidence · 0.85",
    frames: [
      { key: "classify", label: "Reading the question", detail: "data question", ms: 1 },
      { key: "verified", label: "Checking approved queries", detail: "no approved query matched", ms: 1, status: "skipped" },
      { key: "retrieve", label: "Finding relevant definitions", detail: "8 candidates — closest: Net revenue", ms: 1 },
      { key: "ambiguity", label: "Checking for ambiguity", detail: "the question maps to one reading", ms: 1 },
      { key: "plan", label: "Planning the query", detail: "net_revenue by order_date", ms: 2 },
      { key: "compile", label: "Building the query", detail: "4 tables, 3 guard filters applied", ms: 14 },
      { key: "validate", label: "Checking the query is safe", detail: "read-only, single statement", ms: 8 },
      { key: "execute", label: "Running the query", detail: "25 rows in 31ms", ms: 31 },
      { key: "sanity", label: "Checking the numbers", detail: "all checks passed", ms: 1 },
    ],
    outcome: (
      <>
        <p className="font-mono text-lead tnum" data-numeric="">
          $772,777
        </p>
        <p className="mt-1 text-micro text-ink-muted">
          Net revenue across 25 months, highest in December 2025.
        </p>
      </>
    ),
  },
  {
    id: "clarify",
    question: "Show me sales by region",
    state: "medium",
    chip: "Needs a decision from you",
    frames: [
      { key: "classify", label: "Reading the question", detail: "data question", ms: 1 },
      { key: "verified", label: "Checking approved queries", detail: "no approved query matched", ms: 1, status: "skipped" },
      { key: "retrieve", label: "Finding relevant definitions", detail: "closest: Billing region, Shipping region", ms: 1 },
      { key: "ambiguity", label: "Checking for ambiguity", detail: "'region' could mean two different things", ms: 1 },
    ],
    outcome: (
      <>
        <p className="text-small">
          Do you mean where the customer is billed, or where the order was
          delivered?
        </p>
        <p className="mt-1.5 text-micro text-ink-muted">
          They disagree on 6,065 shipments, so this is not a detail — it changes
          the answer.
        </p>
      </>
    ),
  },
  {
    id: "abstain",
    question: "What is our engagement score?",
    state: "abstain",
    chip: "Not confident",
    frames: [
      { key: "classify", label: "Reading the question", detail: "data question", ms: 1 },
      { key: "verified", label: "Checking approved queries", detail: "no approved query matched", ms: 1, status: "skipped" },
      { key: "retrieve", label: "Finding relevant definitions", detail: "nothing scored above the floor", ms: 1 },
      { key: "ambiguity", label: "Checking for ambiguity", detail: "the question maps to one reading", ms: 1 },
      { key: "plan", label: "Planning the query", detail: "cannot be expressed as a plan", ms: 2, status: "skipped" },
    ],
    outcome: (
      <>
        <p className="text-small">
          I could not map this to any metric that is defined.
        </p>
        <p className="mt-1.5 text-micro text-ink-muted">
          No number is better than a plausible wrong one.
        </p>
      </>
    ),
  },
];

const STEP_MS = 420;
const HOLD_MS = 2600;

export function PipelineDemo() {
  const [scenarioIndex, setScenarioIndex] = useState(0);
  const [step, setStep] = useState(0);
  const [running, setRunning] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const scenario = SCENARIOS[scenarioIndex];
  const total = scenario.frames.length;

  // Only animate while on screen: a loop running in a background tab is wasted
  // battery and nobody sees it.
  useEffect(() => {
    const node = containerRef.current;
    if (!node) return;

    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setStep(total);
      return;
    }

    if (typeof IntersectionObserver === "undefined") {
      setStep(total);
      return;
    }

    const observer = new IntersectionObserver(([entry]) =>
      setRunning(entry.isIntersecting),
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [total]);

  useEffect(() => {
    if (!running) return;

    if (step < total) {
      const timer = setTimeout(() => setStep((s) => s + 1), STEP_MS);
      return () => clearTimeout(timer);
    }

    const timer = setTimeout(() => {
      setScenarioIndex((index) => (index + 1) % SCENARIOS.length);
      setStep(0);
    }, HOLD_MS);
    return () => clearTimeout(timer);
  }, [running, step, total]);

  const complete = step >= total;
  const fill = (Math.min(step, total) / total) * 100;

  return (
    <div ref={containerRef} className="w-full">
      <div
        data-state={complete ? scenario.state : "pending"}
        className="relative rounded-sm border border-rule bg-surface p-4 sm:p-5"
      >
        <div className="rail" aria-hidden="true">
          <div className="rail-fill" style={{ ["--fill" as string]: `${fill}%` }} />
        </div>

        <div className="pl-5">
          <p className="text-base">
            <span className="text-ink-muted">Q</span>{" "}
            <span className={complete ? "" : "caret"}>{scenario.question}</span>
          </p>

          {complete && (
            <span
              className="mt-2.5 inline-flex items-center gap-1.5 rounded-sm px-2 py-1 text-micro font-medium uppercase tracking-wide"
              style={{ color: "var(--signal)", background: "var(--signal-wash)" }}
            >
              {scenario.chip}
            </span>
          )}

          {/* Fixed height so the page does not jump as scenarios swap. */}
          <ol className="mt-3 min-h-[168px] space-y-1.5" aria-live="polite">
            {scenario.frames.slice(0, step).map((frame) => (
              <li key={frame.key} className="row-in relative">
                <span
                  className="rail-node"
                  style={{ insetInlineStart: "-21px", top: "6px" }}
                  aria-hidden="true"
                />
                <div className="flex items-baseline gap-2">
                  {frame.status === "skipped" ? (
                    <Minus size={11} className="shrink-0 text-ink-muted" aria-hidden="true" />
                  ) : (
                    <Check size={11} className="shrink-0 text-ink-muted" aria-hidden="true" />
                  )}
                  <span className="text-small">{frame.label}</span>
                  <span className="font-mono text-micro text-ink-muted tnum">
                    {frame.ms}ms
                  </span>
                </div>
                <p className="ml-[19px] text-micro text-ink-muted">{frame.detail}</p>
              </li>
            ))}
          </ol>

          {complete && (
            <div className="row-in mt-3 border-t border-rule pt-3">
              {scenario.outcome}
            </div>
          )}
        </div>
      </div>

      <div className="mt-3 flex items-center justify-center gap-1.5">
        {SCENARIOS.map((item, index) => (
          <button
            key={item.id}
            type="button"
            onClick={() => {
              setScenarioIndex(index);
              setStep(0);
            }}
            aria-label={`Show the ${item.id} example`}
            aria-current={index === scenarioIndex}
            className="h-1 rounded-full transition-all"
            style={{
              width: index === scenarioIndex ? 22 : 8,
              background:
                index === scenarioIndex ? "var(--ink-muted)" : "var(--rule)",
            }}
          />
        ))}
      </div>
    </div>
  );
}
