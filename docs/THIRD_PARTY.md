# Third-party integrations

PirateMap's original code and artwork are licensed under MIT. Dependencies retain
their respective licenses; installing PirateMap does not relicense them.

- [Hermes Agent](https://github.com/NousResearch/hermes-agent): the optional Codex
  bridge imports the user's installed credential resolver and message-conversion
  functions. Hermes source is not vendored in this repository. These internal APIs
  can change, so validate the bridge after Hermes upgrades.
- [LiteLLM](https://github.com/BerriAI/litellm): optional free SDK provider adapter
  for Copilot. PirateMap does not use its Enterprise classifier or paid routing.
- [OpenRouter](https://openrouter.ai/): hosted model API and model pricing catalog.
- [tiktoken](https://github.com/openai/tiktoken): tokenizer used for approximate
  context eligibility checks; it may fetch public encoding data on first use.

PirateMap is independent and is not affiliated with, endorsed by, or sponsored by
these projects or model providers. Account eligibility, usage terms, and billing
remain controlled by the provider. No subscription credential is bundled.

## Claude subscription integration

The optional Claude bridge calls the separately installed NousResearch
`claude-subscription-directsdk` Hermes plugin (MIT) and official Anthropic Claude
Code CLI (its own terms). Neither is bundled. Claude Code owns credentials and
refresh. The bridge relies on the plugin's experimental provider and usage APIs.
# Dashboard editor additions

The bundled portal uses React, React DOM and Scheduler (MIT, copyright Meta
Platforms, Inc. and affiliates). Their license notices are retained in the built
JavaScript. TypeScript, Vite and Playwright are development tools only.
The editor uses ruamel.yaml (MIT) for comment-preserving YAML updates.

The redesigned console bundles Inter and JetBrains Mono under the SIL Open Font
License 1.1. Their complete notices are in `piratemap/web/font-licenses.txt`.
Fontsource packages supply the build-time font files; fonts are served locally.
The hover/press motion layer was copied unchanged from the explicitly requested
design-taste-frontend skill (`piratemap/web/motion.css` and `motion.js`).

Model facts come from OpenRouter and Models.dev. Benchmark records attribute
Artificial Analysis, Design Arena or OpenRouter by record, with source URLs.
See [configuration editor data sources](configuration-editor.md#sources-and-refresh-policy).
PirateMap's bundled synthetic classification summary is a separate local evaluation,
not an independent public leaderboard.
