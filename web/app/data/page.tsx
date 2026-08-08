"use client";

import {
  AlertCircle,
  CheckCircle2,
  Database,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { apiFetch } from "@/lib/useSession";

interface SourceColumn {
  name: string;
  label: string;
  type: string;
  nullable: boolean;
  sample: string[];
}

interface Source {
  id: number;
  display_name: string;
  table_name: string;
  row_count: number;
  columns: SourceColumn[];
  status: string;
  created_at: string;
}

interface UploadResult {
  display_name: string;
  table_name: string;
  row_count: number;
  skipped_rows: number;
  columns: SourceColumn[];
  next_step: string;
}

const TYPE_COLOUR: Record<string, string> = {
  numeric: "var(--generated)",
  integer: "var(--generated)",
  date: "var(--verified)",
  timestamp: "var(--verified)",
  boolean: "var(--caution)",
  text: "var(--ink-muted)",
};

export default function DataPage() {
  return (
    <AppShell>
      <DataView />
    </AppShell>
  );
}

function DataView() {
  const [sources, setSources] = useState<Source[]>([]);
  const [loading, setLoading] = useState(true);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try {
      const response = await apiFetch("/api/data/sources");
      if (response.ok) setSources((await response.json()).sources);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const upload = useCallback(
    async (file: File) => {
      setBusy(true);
      setError(null);
      setResult(null);

      const body = new FormData();
      body.append("file", file);

      try {
        const response = await apiFetch("/api/data/upload", { method: "POST", body });
        const payload = await response.json().catch(() => null);
        if (!response.ok) {
          setError(payload?.detail?.message ?? "That upload did not work.");
          return;
        }
        setResult(payload);
        await load();
      } catch {
        setError("Could not reach Clara. Is the API running?");
      } finally {
        setBusy(false);
      }
    },
    [load],
  );

  const remove = async (source: Source) => {
    if (
      !window.confirm(
        `Delete “${source.display_name}”? This drops the table and its ${source.row_count.toLocaleString()} rows. It cannot be undone.`,
      )
    )
      return;
    await apiFetch(`/api/data/sources/${source.id}`, { method: "DELETE" });
    await load();
  };

  return (
    <div className="max-w-4xl">
      <header className="mb-6">
        <h1 className="text-title">Data</h1>
        <p className="mt-1 text-small text-ink-muted">
          Upload a CSV and Clara will load it into your workspace. Column names
          and types are inferred and shown to you before anything is queried.
        </p>
      </header>

      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          const file = event.dataTransfer.files?.[0];
          if (file) void upload(file);
        }}
        className={`rounded-sm border border-dashed p-8 text-center transition-colors ${
          dragging ? "border-ink-muted bg-surface" : "border-rule bg-surface/50"
        }`}
      >
        <UploadCloud
          size={22}
          className="mx-auto text-ink-muted"
          aria-hidden="true"
        />
        <p className="mt-2 text-small">
          Drop a CSV here, or{" "}
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="text-ink underline underline-offset-2"
          >
            choose a file
          </button>
        </p>
        <p className="mt-1 text-micro text-ink-muted">
          Up to 25MB. The first row is treated as the header.
        </p>
        <input
          ref={inputRef}
          type="file"
          accept=".csv,.tsv,.txt"
          className="sr-only"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void upload(file);
            event.target.value = "";
          }}
        />
        {busy && (
          <p className="mt-3 text-micro text-ink-muted" aria-live="polite">
            Reading the file and inferring types…
          </p>
        )}
      </div>

      {error && (
        <div
          data-state="abstain"
          role="alert"
          className="mt-4 flex gap-2 rounded-sm border px-3 py-2.5 text-small"
          style={{ borderColor: "var(--signal)", background: "var(--signal-wash)" }}
        >
          <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
          {error}
        </div>
      )}

      {result && <UploadSummary result={result} />}

      <section className="mt-10">
        <h2 className="mb-3 text-micro uppercase tracking-wide text-ink-muted">
          Your datasets
        </h2>

        {loading ? (
          <p className="text-small text-ink-muted">Loading…</p>
        ) : sources.length === 0 ? (
          <div className="rounded-sm border border-rule bg-surface p-6 text-center">
            <Database size={18} className="mx-auto text-ink-muted" aria-hidden="true" />
            <p className="mt-2 text-small">No datasets yet.</p>
            <p className="mt-1 text-micro text-ink-muted">
              Upload a CSV above, or ask a question about the sample data that
              ships with Clara.
            </p>
          </div>
        ) : (
          <ul className="space-y-2.5">
            {sources.map((source) => (
              <li
                key={source.id}
                className="rounded-sm border border-rule bg-surface p-4"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <div>
                    <h3 className="text-base">{source.display_name}</h3>
                    <p className="mt-0.5 font-mono text-micro text-ink-muted tnum">
                      {source.table_name} · {source.row_count.toLocaleString()} rows ·{" "}
                      {source.columns.length} columns
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => remove(source)}
                    className="inline-flex items-center gap-1 text-micro text-ink-muted transition-colors hover:text-[var(--abstain)]"
                  >
                    <Trash2 size={12} aria-hidden="true" /> Delete
                  </button>
                </div>
                <ColumnChips columns={source.columns} />
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function UploadSummary({ result }: { result: UploadResult }) {
  return (
    <div
      data-state="high"
      className="mt-4 rounded-sm border px-4 py-3"
      style={{ borderColor: "var(--signal)", background: "var(--signal-wash)" }}
    >
      <p className="flex items-center gap-1.5 text-small font-medium">
        <CheckCircle2 size={15} style={{ color: "var(--signal)" }} aria-hidden="true" />
        Loaded {result.display_name}
      </p>
      <p className="mt-1 font-mono text-micro text-ink-muted tnum">
        {result.row_count.toLocaleString()} rows into {result.table_name}
        {result.skipped_rows > 0 && (
          <>
            {" · "}
            <span style={{ color: "var(--caution)" }}>
              {result.skipped_rows} row(s) skipped — the column count did not match
              the header
            </span>
          </>
        )}
      </p>
      <ColumnChips columns={result.columns} />
      {/* Honest about the gap: the table exists, but nobody has said what its
          numbers MEAN yet, and Clara will abstain until they do. */}
      <p className="mt-3 border-t border-rule pt-2.5 text-micro text-ink-muted">
        {result.next_step}
      </p>
    </div>
  );
}

function ColumnChips({ columns }: { columns: SourceColumn[] }) {
  return (
    <ul className="mt-2.5 flex flex-wrap gap-1.5">
      {columns.map((column) => (
        <li
          key={column.name}
          className="rounded-sm border border-rule bg-paper/60 px-2 py-1"
          title={
            column.label !== column.name
              ? `“${column.label}” in your file`
              : undefined
          }
        >
          <span className="font-mono text-micro">{column.name}</span>
          <span
            className="ml-1.5 font-mono text-micro"
            style={{ color: TYPE_COLOUR[column.type] ?? "var(--ink-muted)" }}
          >
            {column.type}
          </span>
        </li>
      ))}
    </ul>
  );
}
