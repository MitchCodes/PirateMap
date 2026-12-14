# Changelog

## Unreleased - Unified routing console

- One React dashboard with shared authentication, navigation, and live updates.
- Request drawers, live pause/resume, model tables, comparisons, and detail sections.
- Searchable configuration lists, application dialogs, field validation, and grouped reviews.
- Local fonts, responsive layouts, keyboard access, and expanded browser regressions.
- Fix Windows private revision ACL setup and temporary-file cleanup on failure.

## 0.7.0 — Configuration editor and Model Explorer

- Optional dashboard administration with forms, YAML drafts, validated review/apply, revision history and draining request generations.
- Reference-safe connection, route and category editing, exact fallback ordering, write-only API credentials and provider-owned login jobs.
- Model discovery, attributed cost/context/benchmark details, pricing tiers, comparisons and explicit budgeted model tests.
- Persistent advisory caches with long TTLs, stale results, conditional refresh and rate-limit backoff; researched and local-evaluation fallbacks.
- Bundled React/TypeScript portal, accessible mobile layouts and browser regression tests.


## 0.6.0 — Model-aware context windows

- Discover backend-specific context and output limits with persistent metadata caching.
- Replace the implicit 100,000-token input cap and 40% admission padding with
  model-aware estimates, configurable buffers, and reserved output capacity.
- Preserve explicit caps and financial guards; unknown limits defer to providers.
- Structured context diagnostics in preview, status, traces, errors and dashboard.
- Recognize context rejection for same-category fallback before streaming begins.

## 0.5.0 — Jev classifier with Luna fallback

- OpenRouter Decisions API with typed category probabilities, token accounting,
  budget reservations and separate classifier trace records.
- Jev primary and Luna fallback in the starter policy; configurable probability
  threshold and backward-compatible chat-only configuration.
- Shared escalation rubric excludes unrelated tasks, human failures and
  hypothetical evidence; outcome counters no longer leak across user turns.
- Status exposes classifier primary/fallback configuration.

## 0.4.0 â€” Optional live dashboard

- Opt-in read-only LAN dashboard on port 3183 with a separate access key.
- Server-sent live updates, request traces, history filters, usage/cost charts,
  classifier overhead, and explicit estimated/reserved accounting labels.
- Dashboard failures leave routing available; disabled dashboards create no
  listener or background work. No new runtime dependencies or provider calls.
- Bundled web assets work in wheel installations without a frontend build.

## 0.3.0 â€” Claude subscription adapter

- Optional `claude_code` adapter delegates inference and quota to Hermes' official
  Claude Subscription DirectSDK plugin and the user's signed-in Claude Code CLI.
- No credential copying or API-key substitution; extra usage enabled/unknown and
  quota unavailable/reserve reached refuse before inference.
- Haiku, Sonnet, and Opus example routes precede paid fallbacks when enabled.
- Two concurrent Claude inference bridges; graceful cancellation lets the plugin
  reap its native child processes. Tool replay carriers and reported usage survive
  the OpenAI-compatible response path, including nullable native stream fields.

## 0.2.1 â€” Provider compatibility and subscription reservations

- Preserve configured Python symlinks so the Codex bridge runs inside Hermes's
  virtual environment, including its dependencies and quota probe.
- Omit temperature/top-p for reasoning-enabled GPT-5/6 models, including requests
  from Hermes auxiliary helpers that cannot see the model behind a router alias.
- Request-specific 400/404/422 rejections no longer put a route into global cooldown.
- Reserve subscription tokens using the existing tokenizer estimate plus its 40%
  margin and output allowance; paid dollar reservations retain their byte bound.
- Add optional backend `token_limit_policy: unknown_quota`: use the measured quota
  reserve when available and the local daily token limit when quota is unavailable.
  The default `always` retains both checks. Historical accounting is unchanged.

## 0.2.0 â€” Request routing and usage logs

- Persistent request traces link classification, route skips, fallback attempts,
  selected model/effort, completion status, and elapsed time.
- `piratemap logs` supports details, filters, JSONL, and following live updates;
  authenticated `GET /v1/router/logs` exposes the same records.
- Provider-reported input/output/total tokens are distinguished from cheap text-length
  estimates. Estimates do not reduce conservative budget reservations. No extra LLM
  calls and no prompt/response content storage are introduced.
- Additive SQLite migration preserves old accounting and identifies requests
  interrupted by a service restart.
- Copilot streams request usage explicitly through the free SDK adapter.
- `x-router-request-id` now identifies the whole request; `x-router-call-id`
  identifies its selected inference reservation.

## 0.1.0 â€” Initial public preview

- PirateMap command-line interface, API branding, compass artwork, and portable setup.
- Custom category descriptions, classifier instructions, keyword rules, and model/effort mappings.
- Subscription-first routing, Codex quota reserves, and local token allowances.
- Atomic SQLite reservations for paid inference and classifier usage.
- OpenAI-compatible Chat Completions, streaming, function tools, and image routing.
- Optional Hermes-owned Codex authentication and free LiteLLM SDK Copilot integration.
- Turn affinity, explicit outcome reporting, and controlled model escalation.
- Source and wheel packaging, tests, CI, and operator documentation.

This is an early public preview. Claude subscription support is experimental and the
TypeSafe/Jev decision protocol is not implemented. Provider limits and billing may
differ from local estimates. See README for supported integrations and limitations.
