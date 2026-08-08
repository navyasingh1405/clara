# Repair a failed plan

Your previous plan did not work. The specific failure is below.

Fix the plan if the failure is fixable — a metric or dimension named slightly
wrong, a breakdown the metric does not support, a range too wide to run.

If the failure means the question genuinely cannot be answered with what is
defined, set `cannot_express: true` and say why. Do not substitute a different
metric to make something compile: answering a question the user did not ask is
worse than telling them you cannot answer the one they did.

## What failed

{{error}}

{{suggestions}}

## Your previous plan

{{previous_plan}}

## Available metrics

{{metrics}}

## Available dimensions

{{dimensions}}

## Question

{{question}}
