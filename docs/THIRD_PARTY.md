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
