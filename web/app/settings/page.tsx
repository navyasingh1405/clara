"use client";

import { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { API } from "@/lib/format";
import { useSession } from "@/lib/useSession";

interface Health {
  llm_provider: string;
  planner_model: string;
  has_anthropic_key: boolean;
  database: string;
  data_through: string;
  semantic_layer: { metrics: number; dimensions: number; entities: number };
}

export default function SettingsPage() {
  return (
    <AppShell>
      <SettingsView />
    </AppShell>
  );
}

function SettingsView() {
  const { user } = useSession();
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => {
    fetch(`${API}/api/health`)
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth(null));
  }, []);

  return (
    <div className="max-w-3xl">
      <header className="mb-6">
        <h1 className="text-title">Settings</h1>
        <p className="mt-1 text-small text-ink-muted">
          Your workspace, and how this instance is currently configured.
        </p>
      </header>

      <Section title="Workspace">
        <Row label="Name" value={user?.workspace.name ?? "—"} />
        <Row label="Identifier" value={user?.workspace.slug ?? "—"} mono />
        <Row label="Your role" value={user?.role ?? "—"} />
        <Row label="Signed in as" value={user?.email ?? "—"} mono />
      </Section>

      <Section title="Model">
        <Row
          label="Provider"
          value={health?.llm_provider ?? "—"}
          note={
            health?.llm_provider === "mock"
              ? "Running the deterministic planner — no API key, no spend. Set CLARA_LLM=anthropic to use the model."
              : undefined
          }
        />
        <Row label="Planner" value={health?.planner_model ?? "—"} mono />
        <Row
          label="API key"
          value={health?.has_anthropic_key ? "configured" : "not set"}
          state={health?.has_anthropic_key ? "verified" : "medium"}
        />
      </Section>

      <Section title="Data">
        <Row
          label="Database"
          value={health?.database ?? "—"}
          state={health?.database === "connected" ? "verified" : "low"}
        />
        <Row label="Data through" value={health?.data_through ?? "—"} mono />
        <Row
          label="Semantic layer"
          value={
            health
              ? `${health.semantic_layer.metrics} metrics · ${health.semantic_layer.dimensions} dimensions`
              : "—"
          }
        />
      </Section>

      {/* Saying plainly what is not built yet beats a settings page full of
          controls that do nothing. */}
      <Section title="Not built yet">
        <p className="px-4 py-3 text-small text-ink-muted">
          Inviting teammates, single sign-on, password reset, and per-row access
          rules are not implemented in this build. The account model supports
          multiple users per workspace; the invitation flow around it does not
          exist yet.
        </p>
      </Section>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-6">
      <h2 className="mb-2 text-micro uppercase tracking-wide text-ink-muted">{title}</h2>
      <div className="divide-y divide-rule rounded-sm border border-rule bg-surface">
        {children}
      </div>
    </section>
  );
}

function Row({
  label,
  value,
  mono,
  note,
  state,
}: {
  label: string;
  value: string;
  mono?: boolean;
  note?: string;
  state?: string;
}) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
      <span className="text-small text-ink-muted">{label}</span>
      <span
        data-state={state}
        className={`text-small ${mono ? "font-mono" : ""}`}
        style={state ? { color: "var(--signal)" } : undefined}
      >
        {value}
      </span>
      {note && <p className="w-full text-micro text-ink-muted">{note}</p>}
    </div>
  );
}
