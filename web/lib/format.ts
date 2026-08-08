import type { Row } from "./types";

export const API =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Format a value for display, honouring the metric's declared format. */
export function formatValue(value: unknown, format?: string): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "yes" : "no";

  if (typeof value === "number") {
    switch (format) {
      case "currency_usd":
        return value >= 1000 || value <= -1000
          ? `$${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`
          : `$${value.toFixed(2)}`;
      case "percent":
        return `${(value * 100).toFixed(1)}%`;
      case "integer":
        return value.toLocaleString("en-US", { maximumFractionDigits: 0 });
      default:
        return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
    }
  }

  const text = String(value);
  // Timestamps read better as dates in a table of monthly figures.
  if (/^\d{4}-\d{2}-\d{2}T/.test(text)) return text.slice(0, 10);
  return text;
}

/** A compact rendering for the large stat display. */
export function formatCompact(value: unknown, format?: string): string {
  if (typeof value !== "number") return formatValue(value, format);
  if (format === "percent") return `${(value * 100).toFixed(1)}%`;

  const prefix = format === "currency_usd" ? "$" : "";
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${prefix}${(value / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${prefix}${(value / 1_000).toFixed(1)}K`;
  return `${prefix}${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

export function humaniseColumn(name: string): string {
  return name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatCost(usd?: number): string {
  if (usd === undefined) return "—";
  if (usd === 0) return "free";
  if (usd < 0.01) return `${(usd * 100).toFixed(2)}¢`;
  return `$${usd.toFixed(3)}`;
}

export function formatDuration(ms?: number): string {
  if (ms === undefined) return "—";
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`;
}

export function formatDate(iso?: string): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export function toCsv(columns: string[], rows: Row[]): string {
  const escape = (value: unknown) => {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  return [
    columns.join(","),
    ...rows.map((row) => columns.map((c) => escape(row[c])).join(",")),
  ].join("\n");
}

// A regex literal, so there is no double-escaping to get wrong.
// Groups: 1 comment, 2 string literal, 3 keyword, 4 number.
const SQL_TOKENS =
  /(--[^\n]*)|('(?:[^']|'')*')|\b(SELECT|FROM|WHERE|GROUP\s+BY|ORDER\s+BY|LIMIT|LEFT\s+JOIN|INNER\s+JOIN|JOIN|ON|AND|OR|NOT|AS|IN|IS|NULL|CASE|WHEN|THEN|ELSE|END|SUM|COUNT|COALESCE|DATE_TRUNC|AT\s+TIME\s+ZONE|CAST|DISTINCT|FILTER|ASC|DESC|NULLIF)\b|(\b\d+(?:\.\d+)?\b)/gi;

const ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;" };
const escapeHtml = (text: string) => text.replace(/[&<>]/g, (c) => ESCAPES[c]);

/**
 * Minimal SQL highlighting, in a single pass.
 *
 * Escaping happens first, so no branch can emit unescaped input. The SQL this
 * decorates has already been validated as one read-only statement by the AST
 * guards — this is presentation only. It never parses and never decides
 * anything.
 */
export function highlightSql(sql: string): string {
  return escapeHtml(sql).replace(
    SQL_TOKENS,
    (match, comment, str, keyword, num) => {
      const cls = comment ? "cmt" : str ? "str" : keyword ? "kw" : num ? "num" : null;
      return cls ? `<span class="${cls}">${match}</span>` : match;
    },
  );
}
