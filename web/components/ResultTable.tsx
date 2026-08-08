"use client";

import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp } from "lucide-react";
import { formatValue, humaniseColumn } from "@/lib/format";
import type { Row } from "@/lib/types";

/** Sortable, collapsed beyond five rows, mono throughout because the cells are data. */
export function ResultTable({
  columns,
  rows,
  format,
  metricColumn,
}: {
  columns: string[];
  rows: Row[];
  format?: string;
  metricColumn?: string | null;
}) {
  const [expanded, setExpanded] = useState(rows.length <= 5);
  const [sort, setSort] = useState<{ column: string; desc: boolean } | null>(null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    return [...rows].sort((a, b) => {
      const left = a[sort.column];
      const right = b[sort.column];
      if (left === right) return 0;
      if (left === null || left === undefined) return 1;
      if (right === null || right === undefined) return -1;
      const comparison =
        typeof left === "number" && typeof right === "number"
          ? left - right
          : String(left).localeCompare(String(right));
      return sort.desc ? -comparison : comparison;
    });
  }, [rows, sort]);

  const visible = expanded ? sorted : sorted.slice(0, 5);

  return (
    <div>
      {/* Wide results scroll inside their own container; the page never
          scrolls horizontally. */}
      <div className="scroll-x rounded-sm border border-rule bg-surface">
        <table className="w-full text-small">
          <thead>
            <tr className="border-b border-rule">
              {columns.map((column) => {
                const active = sort?.column === column;
                return (
                  <th
                    key={column}
                    scope="col"
                    className="px-3 py-2 text-left font-medium whitespace-nowrap"
                  >
                    <button
                      type="button"
                      onClick={() =>
                        setSort((s) =>
                          s?.column === column
                            ? { column, desc: !s.desc }
                            : { column, desc: true },
                        )
                      }
                      className="inline-flex items-center gap-1 text-micro uppercase tracking-wide text-ink-muted hover:text-ink transition-colors"
                    >
                      {humaniseColumn(column)}
                      {active &&
                        (sort.desc ? (
                          <ArrowDown size={11} aria-hidden="true" />
                        ) : (
                          <ArrowUp size={11} aria-hidden="true" />
                        ))}
                      <span className="sr-only">
                        {active
                          ? `sorted ${sort.desc ? "descending" : "ascending"}`
                          : "sort by this column"}
                      </span>
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="font-mono">
            {visible.map((row, index) => (
              <tr
                key={index}
                className="border-b border-rule/60 last:border-0 row-in hover:bg-paper/60"
              >
                {columns.map((column) => (
                  <td
                    key={column}
                    data-numeric={typeof row[column] === "number" ? "" : undefined}
                    className={`px-3 py-1.5 whitespace-nowrap ${
                      typeof row[column] === "number" ? "text-right" : ""
                    }`}
                  >
                    {formatValue(
                      row[column],
                      column === metricColumn ? format : undefined,
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {rows.length > 5 && (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="mt-1.5 text-micro text-ink-muted hover:text-ink transition-colors"
        >
          {expanded ? "Show fewer" : `Show all ${rows.length.toLocaleString()} rows`}
        </button>
      )}
    </div>
  );
}
