# PirateMap v0.2.0 — Request routing and usage logs

Inspect every request's category, selected model, reasoning effort, skipped routes,
fallback attempts, status, duration, and token usage with `piratemap logs`. Follow
updates, filter failures or routes, inspect a request ID, or export JSONL.

Provider usage is preferred; otherwise lightweight estimates are clearly labeled.
Logging introduces no additional model calls, stores no prompt/response text, and
does not relax budget reservations. Existing databases upgrade additively and retain
their accounting history. Detailed traces begin when 0.2.0 starts.

The full routing trace uses `x-router-request-id`; the selected inference reservation
is also returned as `x-router-call-id`. Copilot streams now explicitly request usage.

## About PirateMap

Chart a course to the right model with your own task categories, classifier rubric,
model choices, reasoning efforts, subscription priorities, and local spending guards.

This preview provides a local OpenAI-compatible Chat Completions API for Hermes
and other clients, with streaming, images, function tools, usage accounting, session
affinity, and configurable escalation. The `piratemap init` and `piratemap serve`
commands support a fresh installation. Setup and usage instructions are in README.

OpenRouter is the starter backend. Optional adapters support an existing Hermes
Codex login and separately authenticated Copilot access. No paid gateway license is
required. Hosted model calls and provider subscriptions retain their normal charges.

Known limits: direct Claude Pro and TypeSafe/Jev decision-protocol integration are
not implemented; local budgets are not provider billing guarantees; deterministic
failure escalation needs explicit outcome reports. Intended for a single trusted
operator. See README and SECURITY before exposing the service beyond loopback.
