"use client";

import { ShieldCheck, TriangleAlert, CircleCheck, CircleHelp } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Confidence } from "@/lib/types";

const ICONS = {
  verified: ShieldCheck,
  high: CircleCheck,
  medium: TriangleAlert,
  low: CircleHelp,
} as const;

/**
 * The first thing in every answer.
 *
 * The tooltip explains what DROVE the level, not just what the level is —
 * a trust signal you cannot interrogate is decoration.
 */
export function ConfidenceChip({ confidence }: { confidence: Confidence }) {
  const Icon = ICONS[confidence.level];

  return (
    <Tooltip>
      <TooltipTrigger
        data-state={confidence.level}
        className="inline-flex items-center gap-1.5 rounded-sm px-2 py-1 text-micro font-medium tracking-wide uppercase transition-colors"
        style={{ color: "var(--signal)", background: "var(--signal-wash)" }}
      >
        <Icon size={13} aria-hidden="true" />
        {confidence.headline}
        <span className="font-mono opacity-70 tnum normal-case">
          {confidence.score.toFixed(2)}
        </span>
      </TooltipTrigger>
      <TooltipContent
        side="bottom"
        align="start"
        className="max-w-sm bg-surface text-ink border border-rule shadow-none"
      >
        <p className="mb-1.5 text-micro text-ink-muted">
          Computed from what happened, never asked of the model.
        </p>
        <ul className="space-y-1.5">
          {confidence.signals.map((signal) => (
            <li key={signal.name} className="text-micro leading-snug">
              <span className="font-mono opacity-70">{signal.effect}</span>{" "}
              {signal.detail}
            </li>
          ))}
        </ul>
      </TooltipContent>
    </Tooltip>
  );
}
