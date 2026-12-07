# Configuration editor and Model Explorer

The optional dashboard stays on **port 3183**. To enable editing:

```yaml
dashboard:
  enabled: true
  editor_enabled: true
  host: 0.0.0.0
```

Use the existing `PIRATEMAP_DASHBOARD_KEY`. With editing enabled this key grants
administrative access. No additional login or HTTPS requirement is imposed.
When the dashboard is disabled there is no dashboard listener, model-data cache
service, refresh task, or login job. Editing is disabled by default; its API
routes return 404 unless explicitly enabled.

## Editing and applying

Connections, routes, categories, classifier, limits and deployment settings have
forms. Search model IDs in the route picker, or enter an exact manual ID. Rename
operations update references; deletion is blocked while references remain.
Reorder category routes with drag/drop or the keyboard-accessible arrow buttons.
`subscription_first` preserves the previous routing behavior;
`configured` honors the exact configured order.

Advanced YAML and forms share a draft. Validate YAML to return to forms. Review
the field diff before applying. Invalid references and external file changes
prevent an apply. Reload and reconcile the draft after a revision conflict.
YAML comments and relative deployment paths are retained where their fields
remain unchanged. Explicit defaults may appear after saving from forms.

Routing changes activate as a new configuration generation. Requests already
running, including streams, retain their previous configuration and credentials.
Provider clients drain after their final request. Budget accounting and concurrency
remain shared. Request events identify the configuration revision used.

Database paths, Hermes paths, and dashboard settings are saved for the next
service restart. The UI identifies these pending changes; it does not restart
host services. The latest 50 configuration snapshots are available as drafts
for validation and restore. Files live beside the configured YAML under
`.piratemap/revisions/`.

## Credentials and account discovery

API keys are write-only, stored separately in `.piratemap/credentials.json`, and
referenced by opaque `credential_ref` identifiers. Environment-variable keys
remain supported. Replacing a key creates a new reference; apply that reference
to activate it. Remove unused credentials separately. Configuration exports and
revision history contain references, never those stored key values. Private
files use owner-only permissions (an explicit owner ACL on Windows).

Codex and GitHub Copilot use device-code login through their installed integrations.
The UI shows the provider URL, code, progress, expiry, and cancellation. Claude
uses the existing host login or its supported setup-token operation. Tokens stay
in provider-owned stores. Authentication changes are independent of configuration
rollback. Disabling/deleting a connection does not delete host login credentials.

Discovery lists OpenRouter chat and decision models, account catalogs from Codex
and Copilot, and Claude's signed-in account picker. A listed model is not a verified
successful inference. The explicit test button sends a small synthetic classification
request, records its usage, and applies existing budget/quota guards. Metered tests
require known prices and a conservative estimate below $0.01. Actual provider
billing is authoritative. Tests are rate limited to one per model per minute.

## Model evidence and costs

The explorer distinguishes model-advertised context, provider context, configured
caps and effective caps. These are advisory displays: routing still uses its own
short-lived operational capability cache and context safety buffers.

OpenRouter catalog prices retain input/output/cache rates, context-dependent
tiers and other billing units. The calculator estimates token costs at the
applicable tier, excluding unspecified tools, endpoint premiums, taxes and other
units. Subscription models show quota inclusion and unknown plan/premium charges,
not a claim that they are free.

Benchmark records retain publisher, model identity, benchmark/version, units,
evaluation date and available settings. Coding, reasoning, research, agentic,
vision, long-context, classification and multilingual/writing evidence remain
separate. Missing evidence is unknown, never zero. Related subscription aliases
are explicitly proxy evidence; API prices and context limits are not copied to
subscription connections. Side-by-side scores require matching evaluation
conditions or an identical local dataset. No overall quality rating is invented.

PirateMap's Jev/Luna evaluation is a separate, small synthetic routing test. Its
dataset hash, policy, sample size and Wilson interval are included. It does not
measure general coding or writing quality.

## Sources and refresh policy

- [OpenRouter model catalog](https://openrouter.ai/api/v1/models): primary prices,
  capabilities and canonical identities; includes the decision-model catalog.
- [OpenRouter benchmarks](https://openrouter.ai/docs/api/api-reference/benchmarks/list-benchmarks):
  free with an existing valid OpenRouter API key. Records attribute Artificial
  Analysis, Design Arena or OpenRouter individually. Artificial Analysis's retired
  coding/agentic indexes are not replaced with fabricated scores. Its index results
  can come from different best-performing configurations.
- [Models.dev](https://models.dev/): secondary, exact provider/model metadata;
  outages do not block browsing or routing.
- [Artificial Analysis free API](https://artificialanalysis.ai/api-reference):
  optionally fetched when `ARTIFICIAL_ANALYSIS_API_KEY` is set. Only the free
  endpoint is used. Unmapped publisher IDs remain available as source evidence at
  `/api/models/source-evidence`; they are not guessed into model matches.
- Bundled researched facts under `piratemap/data/` preserve their research date
  and source URLs. Unknown fields stay unknown.

The advisory SQLite cache persists across restarts: prices/specifications seven
days, benchmarks thirty days, and negative responses seven days. Expired data is
returned immediately while one shared bulk refresh runs. ETags and Last-Modified
are reused when supplied. Failures retain previous data and back off from one
hour to one day; rate-limit Retry-After is honored. Manual refreshes are limited
to one per source per fifteen minutes. Refreshing metadata never runs inference.

## Development

The React/TypeScript source is in `portal/`. Run `npm ci`, `npm test`, and
`npm run build` there. The built assets are checked into `piratemap/web/` and
included in wheels; production needs no Node installation. Run Python tests with
`pytest`. Browser tests use `tests.portal_server:app` on loopback port 3184 and
`npx playwright test` in `portal/`; the isolated server uses no host credentials.
