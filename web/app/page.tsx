"use client";

import {
  ArrowRight,
  Check,
  Copy,
  Database,
  FileSpreadsheet,
  GitBranch,
  Lock,
  MessageSquareText,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { CountUp, Reveal } from "@/components/landing/Reveal";
import { PipelineDemo } from "@/components/landing/PipelineDemo";
import { API } from "@/lib/format";

interface DemoCredentials {
  email: string;
  password: string;
  workspace: string;
}

export default function LandingPage() {
  const [demo, setDemo] = useState<DemoCredentials | null>(null);

  useEffect(() => {
    fetch(`${API}/api/demo`)
      .then((r) => r.json())
      .then((body) => setDemo(body.credentials))
      .catch(() => setDemo(null));
  }, []);

  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main>
        <Hero />
        <Problem />
        <HowItWorks />
        <TrustLayer />
        <Platform />
        <DemoSection demo={demo} />
      </main>
      <SiteFooter />
    </div>
  );
}

/* -------------------------------------------------------------------------- */

function SiteHeader() {
  return (
    <header className="sticky top-0 z-30 border-b border-rule bg-paper/85 backdrop-blur">
      <div className="mx-auto flex h-14 w-full max-w-5xl items-center px-4 sm:px-6">
        <Link href="/" className="flex items-baseline gap-2">
          <span className="text-lead font-semibold tracking-tight">Clara</span>
          <span className="hidden text-micro text-ink-muted sm:inline">
            analytics you can check
          </span>
        </Link>
        <nav className="ml-auto flex items-center gap-1.5">
          <a
            href="#demo"
            className="rounded-sm px-2.5 py-1.5 text-small text-ink-muted transition-colors hover:text-ink"
          >
            Live demo
          </a>
          <Link
            href="/signin"
            className="rounded-sm px-2.5 py-1.5 text-small text-ink-muted transition-colors hover:text-ink"
          >
            Sign in
          </Link>
          <Link
            href="/signup"
            className="inline-flex items-center gap-1.5 rounded-sm bg-ink px-3 py-1.5 text-small font-medium text-paper transition-opacity hover:opacity-90"
          >
            Start free
          </Link>
        </nav>
      </div>
    </header>
  );
}

function Hero() {
  return (
    <section className="relative overflow-hidden border-b border-rule">
      <div className="ruled pointer-events-none absolute inset-0" aria-hidden="true" />
      <div className="relative mx-auto grid w-full max-w-5xl gap-10 px-4 py-16 sm:px-6 sm:py-20 lg:grid-cols-2 lg:items-center">
        <Reveal>
          <p className="inline-flex items-center gap-1.5 rounded-sm border border-rule bg-surface px-2.5 py-1 text-micro text-ink-muted">
            <span
              className="size-1.5 rounded-full"
              style={{ background: "var(--verified)" }}
              aria-hidden="true"
            />
            Self-serve analytics for teams without an analyst on call
          </p>

          <h1 className="mt-5 text-[2.4rem] leading-[1.1] tracking-tight sm:text-[3rem]">
            Ask your data anything.
            <br />
            <span className="text-ink-muted">Check every answer.</span>
          </h1>

          <p className="mt-5 max-w-md text-base text-ink-muted">
            Clara turns a plain-English question into SQL, runs it read-only, and
            shows you the query, the definitions behind it, and how much to trust
            the number. When it isn&rsquo;t sure, it says so.
          </p>

          <div className="mt-7 flex flex-wrap items-center gap-3">
            <Link
              href="/signup"
              className="inline-flex items-center gap-1.5 rounded-sm bg-ink px-4 py-2.5 text-small font-medium text-paper transition-opacity hover:opacity-90"
            >
              Create your workspace
              <ArrowRight size={14} aria-hidden="true" />
            </Link>
            <a
              href="#demo"
              className="inline-flex items-center gap-1.5 rounded-sm border border-rule bg-surface px-4 py-2.5 text-small transition-colors hover:border-ink-muted"
            >
              Try the live demo
            </a>
          </div>

          <p className="mt-3 text-micro text-ink-muted">
            No credit card. Demo credentials published below — no form to fill in.
          </p>
        </Reveal>

        <Reveal className="lg:pl-4">
          <PipelineDemo />
          <p className="mt-2 text-center text-micro text-ink-muted">
            Real steps from real runs — including the two where Clara refuses.
          </p>
        </Reveal>
      </div>
    </section>
  );
}

function Problem() {
  return (
    <section className="border-b border-rule">
      <div className="mx-auto w-full max-w-5xl px-4 py-16 sm:px-6">
        <Reveal className="max-w-2xl">
          <h2 className="text-title leading-snug">
            The hard problem isn&rsquo;t writing SQL. It&rsquo;s knowing when the
            SQL is wrong.
          </h2>
          <p className="mt-4 text-base text-ink-muted">
            Any tool can turn a sentence into a query that runs. The dangerous
            failure is different: a confident, plausible, <em>wrong</em> number
            that someone pastes into a board deck. Real schemas are full of
            traps that produce exactly that.
          </p>
        </Reveal>

        <Reveal stagger className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Trap
            title="Refunds live elsewhere"
            body="Summing line items looks right and overstates revenue by 4.2%."
          />
          <Trap
            title="Two columns named alike"
            body="Billing region and delivery region disagree on 6,065 orders."
          />
          <Trap
            title="A status rename in 2024"
            body="Filter 'completed' and you silently drop 8,602 older orders."
          />
          <Trap
            title="A stale cached total"
            body="orders.total disagrees with the line items on 11,279 rows."
          />
        </Reveal>

        <Reveal className="mt-8">
          <p className="text-small text-ink-muted">
            Every one of those is in the sample dataset, on purpose. Clara gets
            them right because the rules live in a reviewed semantic layer, not
            in whatever the model guessed this time.
          </p>
        </Reveal>
      </div>
    </section>
  );
}

function Trap({ title, body }: { title: string; body: string }) {
  return (
    <div
      data-state="medium"
      className="rounded-sm border border-rule bg-surface p-4"
    >
      <TriangleAlert
        size={14}
        style={{ color: "var(--signal)" }}
        aria-hidden="true"
      />
      <h3 className="mt-2 text-small font-medium">{title}</h3>
      <p className="mt-1 text-micro text-ink-muted">{body}</p>
    </div>
  );
}

function HowItWorks() {
  const steps = [
    {
      icon: MessageSquareText,
      title: "You ask in plain English",
      body: "No SQL, no dashboard hunting. Follow-ups keep the context.",
    },
    {
      icon: GitBranch,
      title: "The model plans — it never writes SQL",
      body: "It emits a structured plan naming metrics and dimensions. A name that isn't defined cannot compile, so a hallucinated column can never reach your database.",
    },
    {
      icon: Database,
      title: "A compiler builds the query",
      body: "Deterministic, not generative. It injects the filters people forget and pre-aggregates one-to-many joins, so double-counting is impossible rather than unlikely.",
    },
    {
      icon: ShieldCheck,
      title: "It runs read-only, then gets checked",
      body: "Parsed and inspected before execution, run as a role with no write permission, then the result itself is checked for truncation, outliers and impossible values.",
    },
  ];

  return (
    <section className="border-b border-rule bg-surface/40">
      <div className="mx-auto w-full max-w-5xl px-4 py-16 sm:px-6">
        <Reveal>
          <h2 className="text-title">How it works</h2>
          <p className="mt-2 max-w-xl text-base text-ink-muted">
            Four stages. The important one is the second: the model plans, and a
            deterministic compiler does the rest.
          </p>
        </Reveal>

        <Reveal stagger className="mt-10 grid gap-6 sm:grid-cols-2">
          {steps.map((step, index) => (
            <div key={step.title} className="flex gap-4">
              <div className="shrink-0">
                <div className="grid size-9 place-items-center rounded-sm border border-rule bg-surface">
                  <step.icon size={16} className="text-ink-muted" aria-hidden="true" />
                </div>
                <p className="mt-1.5 text-center font-mono text-micro text-ink-muted tnum">
                  0{index + 1}
                </p>
              </div>
              <div>
                <h3 className="text-base font-medium">{step.title}</h3>
                <p className="mt-1 text-small text-ink-muted">{step.body}</p>
              </div>
            </div>
          ))}
        </Reveal>
      </div>
    </section>
  );
}

function TrustLayer() {
  const tiers = [
    {
      state: "verified",
      label: "Verified",
      body: "Matched a query a human reviewed and approved. The planner is bypassed entirely.",
    },
    {
      state: "high",
      label: "High confidence",
      body: "Planned, compiled, validated, executed, and every result check passed.",
    },
    {
      state: "medium",
      label: "Check this one",
      body: "Something is worth a look — a truncated result, an outlier, or an empty answer.",
    },
    {
      state: "low",
      label: "Not confident",
      body: "Clara declines, explains why, shows the query it would have run, and suggests what it can answer.",
    },
  ];

  return (
    <section className="border-b border-rule">
      <div className="mx-auto w-full max-w-5xl px-4 py-16 sm:px-6">
        <Reveal className="max-w-2xl">
          <h2 className="text-title">Confidence you can interrogate</h2>
          <p className="mt-3 text-base text-ink-muted">
            Clara never asks the model how sure it is — self-reported confidence
            is unreliable, because the reasoning that invented the answer also
            rates it. The score is computed from what actually happened: whether
            a human had approved the query, how well the question matched a
            definition, how many repairs it took, and whether the result passed
            its checks.
          </p>
        </Reveal>

        <Reveal stagger className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {tiers.map((tier) => (
            <div
              key={tier.state}
              data-state={tier.state}
              className="rounded-sm border border-rule bg-surface p-4"
            >
              <div
                className="h-[3px] w-10 rounded-full"
                style={{ background: "var(--signal)" }}
                aria-hidden="true"
              />
              <h3
                className="mt-3 text-small font-medium"
                style={{ color: "var(--signal)" }}
              >
                {tier.label}
              </h3>
              <p className="mt-1 text-micro text-ink-muted">{tier.body}</p>
            </div>
          ))}
        </Reveal>

        <Reveal stagger className="mt-12 grid gap-6 border-t border-rule pt-8 sm:grid-cols-4">
          <Stat value={<CountUp to={40000} />} label="orders in the sample data" />
          <Stat value={<CountUp to={10} />} label="traps built in on purpose" />
          <Stat value={<CountUp to={40} />} label="hostile SQL inputs rejected" />
          <Stat value={<CountUp to={148} />} label="tests covering all of it" />
        </Reveal>
      </div>
    </section>
  );
}

function Stat({ value, label }: { value: React.ReactNode; label: string }) {
  return (
    <div>
      <p className="font-mono text-title" data-numeric="">
        {value}
      </p>
      <p className="mt-0.5 text-micro text-ink-muted">{label}</p>
    </div>
  );
}

function Platform() {
  const items = [
    {
      icon: FileSpreadsheet,
      title: "Bring your own data",
      body: "Drop in a CSV. Clara infers column types, shows you what it found, and loads it into your workspace — nothing is queried until you have seen the schema it inferred.",
    },
    {
      icon: Database,
      title: "A semantic layer your team owns",
      body: "Metrics live in reviewable YAML with descriptions, synonyms, caveats and an owner. Change the definition once and every answer follows.",
    },
    {
      icon: Lock,
      title: "Read-only by construction",
      body: "Queries run as a Postgres role with SELECT and nothing else. Even if every application check were removed, a write would still be refused by the database.",
    },
  ];

  return (
    <section className="border-b border-rule bg-surface/40">
      <div className="mx-auto w-full max-w-5xl px-4 py-16 sm:px-6">
        <Reveal>
          <h2 className="text-title">Built to hand to a team</h2>
        </Reveal>
        <Reveal stagger className="mt-8 grid gap-4 sm:grid-cols-3">
          {items.map((item) => (
            <div key={item.title} className="rounded-sm border border-rule bg-surface p-5">
              <item.icon size={17} className="text-ink-muted" aria-hidden="true" />
              <h3 className="mt-3 text-base font-medium">{item.title}</h3>
              <p className="mt-1.5 text-small text-ink-muted">{item.body}</p>
            </div>
          ))}
        </Reveal>
      </div>
    </section>
  );
}

/* -------------------------------------------------------------------------- */

function DemoSection({ demo }: { demo: DemoCredentials | null }) {
  const [copied, setCopied] = useState<string | null>(null);

  const copy = async (label: string, value: string) => {
    await navigator.clipboard.writeText(value);
    setCopied(label);
    setTimeout(() => setCopied(null), 1600);
  };

  return (
    <section id="demo" className="scroll-mt-16">
      <div className="mx-auto w-full max-w-5xl px-4 py-16 sm:px-6 sm:py-20">
        <Reveal className="mx-auto max-w-2xl text-center">
          <h2 className="text-title">See it on real, messy data</h2>
          <p className="mt-3 text-base text-ink-muted">
            The demo workspace is loaded with two years of a subscription
            e-commerce business — 40,000 orders, refunds in a separate table,
            renamed statuses, internal test accounts, and a three-day payment
            outage to find. Sign in and try to break it.
          </p>
        </Reveal>

        {demo ? (
          <Reveal className="mx-auto mt-9 max-w-md">
            <div
              data-state="verified"
              className="rounded-sm border bg-surface p-5"
              style={{ borderColor: "var(--signal)" }}
            >
              <p className="text-micro uppercase tracking-wide text-ink-muted">
                Demo credentials
              </p>

              <dl className="mt-3 space-y-2">
                <Credential
                  label="Email"
                  value={demo.email}
                  copied={copied === "Email"}
                  onCopy={() => copy("Email", demo.email)}
                />
                <Credential
                  label="Password"
                  value={demo.password}
                  copied={copied === "Password"}
                  onCopy={() => copy("Password", demo.password)}
                />
              </dl>

              <Link
                href="/signin"
                className="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-sm bg-ink px-3 py-2.5 text-small font-medium text-paper transition-opacity hover:opacity-90"
              >
                Open the demo workspace
                <ArrowRight size={14} aria-hidden="true" />
              </Link>

              <p className="mt-3 text-micro text-ink-muted">
                Shared, read-only, and reset periodically. Please don&rsquo;t put
                anything real in it.
              </p>
            </div>

            <div className="mt-6 rounded-sm border border-rule bg-surface/60 p-4">
              <p className="text-micro uppercase tracking-wide text-ink-muted">
                Three questions worth asking first
              </p>
              <ul className="mt-2 space-y-1.5">
                {[
                  ["What was net revenue by month?", "a straight answer, with the SQL"],
                  ["Show me sales by region", "genuinely ambiguous — it asks"],
                  ["What is our engagement score?", "not defined — it declines"],
                ].map(([question, note]) => (
                  <li key={question} className="text-small">
                    <span className="font-mono text-micro text-ink-muted">→</span>{" "}
                    {question}{" "}
                    <span className="text-micro text-ink-muted">({note})</span>
                  </li>
                ))}
              </ul>
            </div>
          </Reveal>
        ) : (
          <Reveal className="mx-auto mt-9 max-w-md text-center">
            <p className="text-small text-ink-muted">
              The demo account is disabled on this instance.{" "}
              <Link href="/signup" className="text-ink underline underline-offset-2">
                Create a workspace
              </Link>{" "}
              to try it with your own data.
            </p>
          </Reveal>
        )}
      </div>
    </section>
  );
}

function Credential({
  label,
  value,
  copied,
  onCopy,
}: {
  label: string;
  value: string;
  copied: boolean;
  onCopy: () => void;
}) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-sm border border-rule bg-paper/60 px-3 py-2">
      <div className="min-w-0">
        <dt className="text-micro text-ink-muted">{label}</dt>
        <dd className="truncate font-mono text-small">{value}</dd>
      </div>
      <button
        type="button"
        onClick={onCopy}
        className="inline-flex shrink-0 items-center gap-1 text-micro text-ink-muted transition-colors hover:text-ink"
      >
        {copied ? <Check size={12} /> : <Copy size={12} />}
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

function SiteFooter() {
  return (
    <footer className="border-t border-rule">
      <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-8 text-micro text-ink-muted sm:px-6">
        <span className="font-semibold text-ink">Clara</span>
        <span>Conversational analytics you can check.</span>
        <span className="ml-auto">
          Built to be verifiable first and impressive second.
        </span>
      </div>
    </footer>
  );
}
