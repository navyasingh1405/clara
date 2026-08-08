export type TrustLevel = "verified" | "high" | "medium" | "low";
export type Outcome = "answer" | "clarify" | "abstain" | "meta" | "out_of_scope";

export interface Step {
  key: string;
  label: string;
  status: "running" | "done" | "skipped" | "failed";
  detail: string;
  duration_ms: number;
}

export interface ConfidenceSignal {
  name: string;
  detail: string;
  effect: string;
}

export interface Confidence {
  level: TrustLevel;
  headline: string;
  score: number;
  signals: ConfidenceSignal[];
}

export interface ChartSpec {
  mark: "line" | "bar" | "stat" | "table";
  x?: string | null;
  y?: string | null;
  color?: string | null;
  format?: string;
  label?: string;
}

export interface ClarifyOption {
  value: string;
  label: string;
  description: string;
}

export interface Clarify {
  question: string;
  options: ClarifyOption[];
  pair: string[];
}

export interface AbstainSuggestion {
  name: string;
  label: string;
  question: string;
}

export interface Abstain {
  reason: string;
  attempted_sql: string;
  suggestions: AbstainSuggestion[];
  handoff: { question: string; sql: string; errors: string[] };
}

export interface MetricProvenance {
  name: string;
  label: string;
  definition: string;
  description: string;
  type: string;
  format: string;
  owner: string;
  verified_by: string;
}

export interface SanityNote {
  check: string;
  severity: "info" | "caution" | "serious";
  message: string;
}

export interface Provenance {
  entity?: string;
  tables_touched?: string[];
  joins_applied?: string[];
  metrics?: MetricProvenance[];
  dimensions?: { name: string; label: string; definition: string }[];
  filters_injected?: string[];
  filters_from_question?: string[];
  grain?: string | null;
  reporting_timezone?: string;
  caveats?: string[];
  sanity?: SanityNote[];
  retrieved?: { name: string; kind: string; label: string; score: number }[];
  repairs?: number;
  verified?: boolean;
  data_through?: string;
  cost_usd?: number;
  tokens?: { input: number; output: number };
  model?: string;
  provider?: string;
}

export type Row = Record<string, string | number | boolean | null>;

export interface AnswerState {
  question: string;
  steps: Step[];
  sql?: string;
  plan?: unknown;
  rows: Row[];
  columns: string[];
  rowCount: number;
  chart?: ChartSpec;
  narration?: string;
  confidence?: Confidence;
  provenance?: Provenance;
  clarify?: Clarify;
  abstain?: Abstain;
  meta?: { metrics: { name: string; label: string; description: string }[] };
  outcome?: Outcome;
  durationMs?: number;
  error?: { message: string; hint?: string };
  streaming: boolean;
}

export interface DictionaryMetric {
  name: string;
  label: string;
  description: string;
  synonyms: string[];
  type: string;
  format: string;
  sql: string;
  entity: string;
  dimensions: string[];
  caveats: string[];
  owner: string;
  verified_by: string;
}

export interface DictionaryDimension {
  name: string;
  label: string;
  description: string;
  synonyms: string[];
  type: string;
  sql: string;
  values: string[];
  entities: string[];
  ambiguous_with: string[];
  caveats: string[];
}

export interface Dictionary {
  summary: { metrics: number; dimensions: number; entities: number; verified_queries: number };
  data_through: string;
  metrics: DictionaryMetric[];
  dimensions: DictionaryDimension[];
  verified_queries: {
    question: string;
    variants: string[];
    approved_by: string;
    approved_at: string;
  }[];
}
