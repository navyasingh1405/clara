"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import type { VisualizationSpec } from "vega-embed";
import { formatCompact, humaniseColumn } from "@/lib/format";
import type { ChartSpec, Row } from "@/lib/types";

// react-vega v8 exposes VegaEmbed (a thin wrapper over vega-embed), not the
// older VegaLite component. Vega pulls in a large bundle and touches the DOM on
// init, so it loads on the client only, after the shell has rendered.
const VegaEmbed = dynamic(() => import("react-vega").then((m) => m.VegaEmbed), {
  ssr: false,
  loading: () => <div className="h-[260px]" aria-hidden="true" />,
});

/** The model emits a declarative spec — a far safer contract than chart code. */
export function Chart({
  spec,
  rows,
}: {
  spec: ChartSpec;
  rows: Row[];
}) {
  const [palette, setPalette] = useState({
    ink: "#14181A",
    muted: "#667176",
    rule: "#DCE3E1",
    series: "#2F4E87",
  });

  // Read the resolved tokens from the DOM so the chart follows the theme
  // instead of carrying its own hard-coded colours.
  useEffect(() => {
    const styles = getComputedStyle(document.documentElement);
    const token = (name: string, fallback: string) =>
      styles.getPropertyValue(name).trim() || fallback;
    setPalette({
      ink: token("--ink", "#14181A"),
      muted: token("--ink-muted", "#667176"),
      rule: token("--rule", "#DCE3E1"),
      series: token("--generated", "#2F4E87"),
    });
  }, []);

  const vegaSpec = useMemo<VisualizationSpec | null>(() => {
    if (spec.mark === "stat" || spec.mark === "table" || !spec.x || !spec.y) return null;

    const isTime = /date|month|day|week|quarter|year/.test(spec.x);
    const currency = spec.format === "currency_usd";

    return {
      $schema: "https://vega.github.io/schema/vega-lite/v5.json",
      data: { values: rows },
      width: "container",
      height: 240,
      background: "transparent",
      mark:
        spec.mark === "line"
          ? { type: "line", strokeWidth: 1.75, point: rows.length <= 40 }
          : { type: "bar", cornerRadiusEnd: 1 },
      encoding: {
        x: {
          field: spec.x,
          type: isTime ? "temporal" : "nominal",
          title: null,
          axis: {
            labelColor: palette.muted,
            labelFontSize: 11,
            tickColor: palette.rule,
            domainColor: palette.rule,
            grid: false,
            labelAngle: isTime ? 0 : -35,
          },
        },
        y: {
          field: spec.y,
          type: "quantitative",
          title: null,
          axis: {
            labelColor: palette.muted,
            labelFontSize: 11,
            gridColor: palette.rule,
            gridOpacity: 0.55,
            domain: false,
            ticks: false,
            format: currency ? "$,.2s" : ",.3~s",
          },
        },
        ...(spec.color
          ? {
              color: {
                field: spec.color,
                type: "nominal",
                title: humaniseColumn(spec.color),
                legend: {
                  labelColor: palette.muted,
                  titleColor: palette.muted,
                  labelFontSize: 11,
                  titleFontSize: 11,
                  symbolStrokeWidth: 2,
                },
                // A muted, cool ramp: the chart is information, and only trust
                // state is allowed to be loud.
                scale: {
                  range: [
                    "#2F4E87", "#0F6E5C", "#A8681B", "#7B4A3F",
                    "#5B7CB8", "#4A9182", "#C79A5B",
                  ],
                },
              },
            }
          : { color: { value: palette.series } }),
        tooltip: [
          { field: spec.x, type: isTime ? "temporal" : "nominal", title: humaniseColumn(spec.x) },
          { field: spec.y, type: "quantitative", title: humaniseColumn(spec.y), format: ",.2f" },
          ...(spec.color
            ? [{ field: spec.color, type: "nominal" as const, title: humaniseColumn(spec.color) }]
            : []),
        ],
      },
      config: {
        view: { stroke: null },
        font: "var(--font-instrument-sans), system-ui, sans-serif",
      },
    } as VisualizationSpec;
  }, [spec, rows, palette]);

  if (spec.mark === "stat") {
    const value = rows[0]?.[spec.y ?? ""];
    const prior = rows[0]?.[`${spec.y}_prior`];
    return <StatCard value={value} prior={prior} spec={spec} />;
  }

  if (!vegaSpec) return null;

  return (
    <div className="w-full scroll-x">
      <VegaEmbed
        spec={vegaSpec}
        options={{ actions: false, renderer: "svg" }}
        className="w-full"
      />
    </div>
  );
}

function StatCard({
  value,
  prior,
  spec,
}: {
  value: unknown;
  prior: unknown;
  spec: ChartSpec;
}) {
  const delta =
    typeof value === "number" && typeof prior === "number" && prior !== 0
      ? (value - prior) / Math.abs(prior)
      : null;

  return (
    <div className="py-1">
      <p className="text-micro uppercase tracking-wide text-ink-muted">
        {spec.label ?? humaniseColumn(spec.y ?? "")}
      </p>
      <p className="mt-1 font-mono text-display leading-none tnum" data-numeric="">
        {formatCompact(value, spec.format)}
      </p>
      {delta !== null && (
        <p className="mt-2 text-small text-ink-muted">
          <span
            className="font-mono tnum"
            style={{ color: delta >= 0 ? "var(--verified)" : "var(--abstain)" }}
          >
            {delta >= 0 ? "▲" : "▼"} {Math.abs(delta * 100).toFixed(1)}%
          </span>{" "}
          vs the comparison period ({formatCompact(prior, spec.format)})
        </p>
      )}
    </div>
  );
}
