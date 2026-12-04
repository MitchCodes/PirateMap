# Security

PirateMap 0.1.x is an early public preview, intended for a single trusted operator.
Bind to loopback by default. The bearer key grants inference, status, preview, and
outcome-reporting access; there is no separate administrator role or multi-tenant
isolation. Use TLS and access controls if deliberately exposing it elsewhere.

Do not post API keys, OAuth grants, `.env`, `config.yaml`, database files, or raw
provider logs in public issues. Redact prompts and account identifiers from examples.
The router stores accounting metadata, not prompt bodies, in its own database.
Providers still receive request content, and the classifier receives recent user and
assistant text. Copilot's optional SDK and Hermes manage their own files/logging.

Report suspected vulnerabilities using this repository's GitHub **Security → Report
a vulnerability** when private reporting is enabled. If it is unavailable, open an
issue asking the maintainer to enable private reporting without including exploit
details, credentials, or private data. Do not use public issues for disclosures.

Local spending guards are not billing guarantees. Unknown usage keeps a conservative
reservation, while provider pricing and tokenization can still differ. Configure
account-side credit and overage settings with each provider.
