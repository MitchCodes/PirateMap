# PirateMap v0.1.0 — Public preview

Chart a course to the right model with your own task categories, classifier rubric,
model choices, reasoning efforts, subscription priorities, and local spending guards.

This first preview provides a local OpenAI-compatible Chat Completions API for Hermes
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
