"use client";

import { Check, ChevronRight, Minus, X } from "lucide-react";
import { useState } from "react";
import type { Step, TrustLevel } from "@/lib/types";

/**
 * The signature element.
 *
 * A 3px rail down the left edge of every answer. While the query runs it fills
 * downward, step by step. When it finishes it stays, as a permanent expandable
 * audit trail.
 *
 * Its COLOUR IS THE CONFIDENCE STATE — so how much to trust the number is
 * legible before a single word is read. That is the whole idea: the evidence
 * gets equal visual weight to the answer.
 */
export function ProvenanceRail({
  steps,
  level,
  streaming,
}: {
  steps: Step[];
  level?: TrustLevel;
  streaming: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const settled = steps.filter((s) => s.status !== "running").length;
  const fill = steps.length === 0 ? 0 : (settled / steps.length) * 100;

  return (
    <div data-state={streaming ? "pending" : (level ?? "pending")} className="relative">
      <div className="rail" aria-hidden="true">
        <div className="rail-fill" style={{ ["--fill" as string]: `${fill}%` }} />
      </div>

      <div className="pl-5">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-expanded={expanded}
          className="group flex items-center gap-1.5 text-micro text-ink-muted hover:text-ink transition-colors"
        >
          <ChevronRight
            size={12}
            className={`transition-transform ${expanded ? "rotate-90" : ""}`}
            aria-hidden="true"
          />
          <span>
            How this was built
            <span className="sr-only">
              {" "}
              — {steps.length} steps, {expanded ? "expanded" : "collapsed"}
            </span>
          </span>
          <span className="font-mono opacity-60">· {steps.length} steps</span>
        </button>

        {expanded && (
          <ol className="mt-2.5 space-y-2">
            {steps.map((step) => (
              <li key={step.key} className="relative row-in">
                <span
                  className="rail-node"
                  style={{ insetInlineStart: "-21px", top: "6px" }}
                  aria-hidden="true"
                />
                <div className="flex items-baseline gap-2">
                  <StatusIcon status={step.status} />
                  <span className="text-small">{step.label}</span>
                  <span className="font-mono text-micro text-ink-muted tnum">
                    {step.duration_ms >= 1
                      ? `${Math.round(step.duration_ms)}ms`
                      : "—"}
                  </span>
                </div>
                {step.detail && (
                  <p className="ml-5 text-micro text-ink-muted">{step.detail}</p>
                )}
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}

function StatusIcon({ status }: { status: Step["status"] }) {
  const label = { done: "done", failed: "failed", skipped: "skipped", running: "running" }[
    status
  ];
  const shared = "shrink-0";

  if (status === "failed")
    return <X size={12} className={shared} style={{ color: "var(--abstain)" }} aria-label={label} />;
  if (status === "skipped")
    return <Minus size={12} className={`${shared} text-ink-muted`} aria-label={label} />;
  if (status === "running")
    return (
      <span
        className={`${shared} inline-block size-2 rounded-full bg-ink-muted`}
        aria-label={label}
      />
    );
  return <Check size={12} className={`${shared} text-ink-muted`} aria-label={label} />;
}

/**
 * The live version, shown while the pipeline runs and before there is anything
 * to display. It is the only progress indicator — a spinner would say nothing
 * about what is actually happening.
 */
export function RunningRail({ steps }: { steps: Step[] }) {
  return (
    <div data-state="pending" className="relative">
      <div className="rail" aria-hidden="true">
        <div className="rail-fill" style={{ ["--fill" as string]: "100%" }} />
      </div>
      <ol className="pl-5 space-y-2" aria-live="polite" aria-busy="true">
        {steps.map((step) => (
          <li key={step.key} className="relative row-in">
            <span
              className="rail-node"
              style={{ insetInlineStart: "-21px", top: "6px" }}
              aria-hidden="true"
            />
            <div className="flex items-baseline gap-2">
              <StatusIcon status={step.status} />
              <span className="text-small">{step.label}</span>
              {step.duration_ms >= 1 && (
                <span className="font-mono text-micro text-ink-muted tnum">
                  {Math.round(step.duration_ms)}ms
                </span>
              )}
            </div>
            {step.detail && <p className="ml-5 text-micro text-ink-muted">{step.detail}</p>}
          </li>
        ))}
      </ol>
    </div>
  );
}
