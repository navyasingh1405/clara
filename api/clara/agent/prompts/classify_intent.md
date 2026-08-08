# Intent classifier

Route the message. Return one intent.

- `data_question` — asks for a number, a trend, or a breakdown from the business's data.
- `followup` — refers to a previous answer without restating it ("now split that by region", "and last year?").
- `meta` — asks what the system can do, which metrics exist, or how something is defined.
- `out_of_scope` — anything else: general knowledge, chit-chat, questions about other systems.

Prefer `data_question` when a message could plausibly be answered from the data.
Routing a real question to `out_of_scope` costs the user their answer; routing a
vague one to the planner costs a few cents.

## Question

{{question}}
