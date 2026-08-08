"use client";

import { useCallback, useRef, useState } from "react";
import { API } from "./format";
import type { AnswerState, Row, Step } from "./types";

const EMPTY: AnswerState = {
  question: "",
  steps: [],
  rows: [],
  columns: [],
  rowCount: 0,
  streaming: false,
};

/**
 * Drives one question over SSE.
 *
 * Events arrive incrementally so the provenance rail can fill as the pipeline
 * runs, rather than the whole answer appearing at once. That is not decoration:
 * watching the steps go past is how a user learns what the system actually did,
 * and it makes a slow query legible instead of just slow.
 */
export function useAsk() {
  const [state, setState] = useState<AnswerState>(EMPTY);
  const sourceRef = useRef<EventSource | null>(null);

  const stop = useCallback(() => {
    sourceRef.current?.close();
    sourceRef.current = null;
    setState((s) => ({ ...s, streaming: false }));
  }, []);

  const ask = useCallback(
    (question: string, resolvedDimension?: string) => {
      sourceRef.current?.close();

      setState({ ...EMPTY, question, streaming: true });

      const params = new URLSearchParams({ question });
      if (resolvedDimension) params.set("resolved_dimension", resolvedDimension);

      // A GET, because the native EventSource API cannot issue a POST.
      const source = new EventSource(`${API}/api/ask?${params}`);
      sourceRef.current = source;

      const on = <T,>(name: string, handler: (payload: T) => void) =>
        source.addEventListener(name, (event) => {
          handler(JSON.parse((event as MessageEvent).data) as T);
        });

      on<Step>("step", (step) =>
        setState((s) => {
          const steps = [...s.steps];
          const existing = steps.findIndex((x) => x.key === step.key);
          if (existing >= 0) steps[existing] = step;
          else steps.push(step);
          return { ...s, steps };
        }),
      );

      on<unknown>("plan", (plan) => setState((s) => ({ ...s, plan })));
      on<{ sql: string }>("sql", ({ sql }) => setState((s) => ({ ...s, sql })));
      on<{ columns: string[]; rows: Row[]; row_count: number }>("rows", (payload) =>
        setState((s) => ({
          ...s,
          columns: payload.columns,
          rows: payload.rows,
          rowCount: payload.row_count,
        })),
      );
      on<AnswerState["chart"]>("chart", (chart) => setState((s) => ({ ...s, chart })));
      on<{ text: string }>("narration", ({ text }) =>
        setState((s) => ({ ...s, narration: text })),
      );
      on<AnswerState["confidence"]>("confidence", (confidence) => setState((s) => ({ ...s, confidence })));
      on<AnswerState["provenance"]>("provenance", (provenance) => setState((s) => ({ ...s, provenance })));
      on<AnswerState["clarify"]>("clarify", (clarify) => setState((s) => ({ ...s, clarify })));
      on<AnswerState["abstain"]>("abstain", (abstain) => setState((s) => ({ ...s, abstain })));
      on<AnswerState["meta"]>("meta", (meta) => setState((s) => ({ ...s, meta })));

      on<{ message: string; hint?: string }>("error", (error) => {
        setState((s) => ({ ...s, error, streaming: false }));
        source.close();
      });

      on<{ outcome: AnswerState["outcome"]; duration_ms: number }>("done", ({ outcome, duration_ms }) => {
        setState((s) => ({ ...s, outcome, durationMs: duration_ms, streaming: false }));
        source.close();
        sourceRef.current = null;
      });

      // A transport failure, not an application error — the API is not running.
      source.onerror = () => {
        setState((s) =>
          s.outcome || s.error
            ? { ...s, streaming: false }
            : {
                ...s,
                streaming: false,
                error: {
                  message: "Lost the connection to Clara.",
                  hint: `Is the API running on ${API}? Start it with \`make api\`.`,
                },
              },
        );
        source.close();
        sourceRef.current = null;
      };
    },
    [],
  );

  const reset = useCallback(() => {
    sourceRef.current?.close();
    sourceRef.current = null;
    setState(EMPTY);
  }, []);

  return { state, ask, stop, reset };
}
