"use client";

import { ArrowRight, Eye, EyeOff, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { apiFetch } from "@/lib/useSession";

type Mode = "signin" | "signup";

const COPY = {
  signin: {
    title: "Sign in",
    subtitle: "Pick up where your team left off.",
    submit: "Sign in",
    switchPrompt: "New here?",
    switchLabel: "Create an account",
    switchHref: "/signup",
  },
  signup: {
    title: "Create your workspace",
    subtitle: "Connect your data and start asking questions in plain English.",
    submit: "Create workspace",
    switchPrompt: "Already have an account?",
    switchLabel: "Sign in",
    switchHref: "/signin",
  },
} as const;

export function AuthForm({ mode }: { mode: Mode }) {
  const router = useRouter();
  const copy = COPY[mode];

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<{ message: string; field?: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);

    try {
      const response = await apiFetch(`/api/auth/${mode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          mode === "signup"
            ? { email, password, full_name: fullName, workspace_name: workspaceName }
            : { email, password },
        ),
      });

      if (!response.ok) {
        const body = await response.json().catch(() => null);
        const detail = body?.detail;
        setError(
          typeof detail === "object" && detail
            ? { message: detail.message, field: detail.field }
            : { message: "That did not work. Try again." },
        );
        return;
      }

      router.replace("/ask");
      router.refresh();
    } catch {
      setError({
        message: "Could not reach Clara. Is the API running?",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid min-h-dvh lg:grid-cols-2">
      {/* Left: the form */}
      <div className="flex items-center justify-center px-4 py-12 sm:px-8">
        <div className="w-full max-w-sm">
          <Link href="/" className="text-lead font-semibold tracking-tight">
            Clara
          </Link>

          <h1 className="mt-8 text-title">{copy.title}</h1>
          <p className="mt-1 text-small text-ink-muted">{copy.subtitle}</p>

          <form onSubmit={submit} className="mt-7 space-y-4" noValidate>
            {mode === "signup" && (
              <>
                <Field
                  id="full_name"
                  label="Your name"
                  value={fullName}
                  onChange={setFullName}
                  autoComplete="name"
                  placeholder="Dana Reyes"
                />
                <Field
                  id="workspace_name"
                  label="Workspace"
                  value={workspaceName}
                  onChange={setWorkspaceName}
                  autoComplete="organization"
                  placeholder="Acme Analytics"
                  error={error?.field === "workspace_name" ? error.message : undefined}
                  hint="Usually your company or team name."
                />
              </>
            )}

            <Field
              id="email"
              label="Work email"
              type="email"
              value={email}
              onChange={setEmail}
              autoComplete="email"
              placeholder="you@company.com"
              error={error?.field === "email" ? error.message : undefined}
              required
            />

            <div>
              <div className="flex items-baseline justify-between">
                <label htmlFor="password" className="text-small font-medium">
                  Password
                </label>
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  className="inline-flex items-center gap-1 text-micro text-ink-muted transition-colors hover:text-ink"
                >
                  {showPassword ? <EyeOff size={11} /> : <Eye size={11} />}
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
              <input
                id="password"
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={mode === "signup" ? "new-password" : "current-password"}
                required
                aria-invalid={error?.field === "password" || undefined}
                aria-describedby={mode === "signup" ? "password-hint" : undefined}
                className="mt-1.5 w-full rounded-sm border border-rule bg-surface px-3 py-2 text-base outline-none transition-colors focus:border-ink-muted"
              />
              {mode === "signup" && (
                <p id="password-hint" className="mt-1 text-micro text-ink-muted">
                  At least 10 characters. Length beats symbols.
                </p>
              )}
              {error?.field === "password" && (
                <p className="mt-1 text-micro" style={{ color: "var(--abstain)" }}>
                  {error.message}
                </p>
              )}
            </div>

            {error && !error.field && (
              <div
                data-state="abstain"
                role="alert"
                className="rounded-sm border px-3 py-2 text-small"
                style={{ borderColor: "var(--signal)", background: "var(--signal-wash)" }}
              >
                {error.message}
              </div>
            )}

            <button
              type="submit"
              disabled={busy}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-sm bg-ink px-3 py-2.5 text-small font-medium text-paper transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              {busy ? "Working…" : copy.submit}
              {!busy && <ArrowRight size={14} aria-hidden="true" />}
            </button>
          </form>

          <p className="mt-5 text-small text-ink-muted">
            {copy.switchPrompt}{" "}
            <Link
              href={copy.switchHref}
              className="text-ink underline-offset-2 hover:underline"
            >
              {copy.switchLabel}
            </Link>
          </p>

          <p className="mt-8 flex items-start gap-1.5 text-micro text-ink-muted">
            <ShieldCheck size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
            Passwords are hashed with Argon2id and never stored in the clear.
            Sessions are httpOnly cookies, so no script on this page can read
            them.
          </p>
        </div>
      </div>

      {/* Right: what the product actually does. */}
      <aside className="hidden border-l border-rule bg-surface/50 lg:flex lg:items-center">
        <div className="mx-auto max-w-md px-10 py-12">
          <h2 className="text-title leading-snug">
            The hard part isn&rsquo;t writing SQL. It&rsquo;s knowing when the
            SQL is wrong.
          </h2>
          <p className="mt-4 text-small text-ink-muted">
            Clara answers questions from your data — and shows the query, the
            definitions behind it, and an honest confidence signal. When it
            isn&rsquo;t sure, it says so instead of guessing.
          </p>

          <ul className="mt-8 space-y-4">
            <Point
              state="verified"
              title="Human-approved answers"
              body="Questions matching a reviewed query bypass the model entirely."
            />
            <Point
              state="high"
              title="Every number is traceable"
              body="The SQL, the tables touched and the metric definitions are one click away."
            />
            <Point
              state="medium"
              title="It flags what it cannot check"
              body="Result-level checks catch truncation, outliers and impossible values."
            />
            <Point
              state="low"
              title="It declines rather than guesses"
              body="An ambiguous question gets a clarifying question, not an invented answer."
            />
          </ul>
        </div>
      </aside>
    </div>
  );
}

function Point({
  state,
  title,
  body,
}: {
  state: string;
  title: string;
  body: string;
}) {
  return (
    <li data-state={state} className="flex gap-3">
      <span
        className="mt-1.5 h-full w-[3px] shrink-0 rounded-full"
        style={{ background: "var(--signal)" }}
        aria-hidden="true"
      />
      <div>
        <p className="text-small font-medium">{title}</p>
        <p className="mt-0.5 text-micro text-ink-muted">{body}</p>
      </div>
    </li>
  );
}

function Field({
  id,
  label,
  value,
  onChange,
  type = "text",
  autoComplete,
  placeholder,
  error,
  hint,
  required,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  autoComplete?: string;
  placeholder?: string;
  error?: string;
  hint?: string;
  required?: boolean;
}) {
  return (
    <div>
      <label htmlFor={id} className="text-small font-medium">
        {label}
      </label>
      <input
        id={id}
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        autoComplete={autoComplete}
        placeholder={placeholder}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={hint ? `${id}-hint` : undefined}
        className="mt-1.5 w-full rounded-sm border border-rule bg-surface px-3 py-2 text-base outline-none transition-colors placeholder:text-ink-muted/60 focus:border-ink-muted"
      />
      {hint && !error && (
        <p id={`${id}-hint`} className="mt-1 text-micro text-ink-muted">
          {hint}
        </p>
      )}
      {error && (
        <p className="mt-1 text-micro" style={{ color: "var(--abstain)" }}>
          {error}
        </p>
      )}
    </div>
  );
}
