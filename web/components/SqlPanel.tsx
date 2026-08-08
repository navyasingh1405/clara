"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { highlightSql } from "@/lib/format";
import type { Provenance } from "@/lib/types";

/**
 * SQL alongside the business logic that produced it.
 *
 * A reviewer needs both. The SQL alone tells you what ran; the metric
 * definitions tell you whether what ran was the right question. Showing them
 * together is what makes an answer auditable in ten seconds rather than in an
 * afternoon of reading joins.
 */
export function SqlPanel({
  sql,
  provenance,
}: {
  sql: string;
  provenance?: Provenance;
}) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    await navigator.clipboard.writeText(sql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div className="space-y-4">
      <div>
        <div className="mb-1.5 flex items-center justify-between">
          <h4 className="text-micro uppercase tracking-wide text-ink-muted">
            The query that ran
          </h4>
          <button
            type="button"
            onClick={copy}
            className="inline-flex items-center gap-1.5 text-micro text-ink-muted hover:text-ink transition-colors"
          >
            {copied ? <Check size={12} /> : <Copy size={12} />}
            {copied ? "Copied" : "Run in your own client"}
          </button>
        </div>
        <div className="scroll-x rounded-sm border border-rule bg-surface p-3">
          <pre
            className="sql"
            dangerouslySetInnerHTML={{ __html: highlightSql(sql) }}
          />
        </div>
      </div>

      {provenance?.metrics && provenance.metrics.length > 0 && (
        <div>
          <h4 className="mb-1.5 text-micro uppercase tracking-wide text-ink-muted">
            Definitions applied
          </h4>
          <dl className="space-y-2.5">
            {provenance.metrics.map((metric) => (
              <div key={metric.name} className="rounded-sm border border-rule bg-surface p-3">
                <dt className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-mono text-small">{metric.name}</span>
                  <span className="text-micro text-ink-muted">{metric.label}</span>
                  {metric.verified_by && (
                    <span className="text-micro text-ink-muted">
                      · signed off by {metric.owner || "the data team"} ({metric.verified_by})
                    </span>
                  )}
                </dt>
                <dd className="mt-1.5">
                  <code className="sql block text-ink-muted">{metric.definition}</code>
                  <p className="mt-1.5 text-micro text-ink-muted">{metric.description}</p>
                </dd>
              </div>
            ))}
            {provenance.dimensions?.map((dimension) => (
              <div key={dimension.name} className="rounded-sm border border-rule bg-surface p-3">
                <dt className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-mono text-small">{dimension.name}</span>
                  <span className="text-micro text-ink-muted">{dimension.label}</span>
                </dt>
                <dd className="mt-1.5">
                  <code className="sql block text-ink-muted">{dimension.definition}</code>
                </dd>
              </div>
            ))}
          </dl>
        </div>
      )}

      {provenance?.filters_injected && provenance.filters_injected.length > 0 && (
        <div>
          <h4 className="mb-1.5 text-micro uppercase tracking-wide text-ink-muted">
            Filters applied automatically
          </h4>
          <p className="mb-1.5 text-micro text-ink-muted">
            These come from the metric definition and are added to every query, so
            they cannot be forgotten.
          </p>
          <ul className="space-y-1">
            {provenance.filters_injected.map((filter) => (
              <li key={filter} className="sql text-ink-muted">
                {filter}
              </li>
            ))}
          </ul>
        </div>
      )}

      {provenance?.tables_touched && (
        <div className="flex flex-wrap gap-x-6 gap-y-1.5 text-micro text-ink-muted">
          <span>
            Tables:{" "}
            <span className="font-mono">{provenance.tables_touched.join(", ")}</span>
          </span>
          {provenance.reporting_timezone && (
            <span>
              Reported in <span className="font-mono">{provenance.reporting_timezone}</span>
            </span>
          )}
          {provenance.grain && (
            <span>
              Grain: <span className="font-mono">{provenance.grain}</span>
            </span>
          )}
        </div>
      )}
    </div>
  );
}
