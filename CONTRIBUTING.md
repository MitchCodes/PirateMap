# Contributing

Use Python 3.11 or newer and work in a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
python scripts/check_release.py
python -m build
python -m twine check dist/*
```

On Windows activate with `.venv\Scripts\Activate.ps1`. Tests use mocked providers
and must not need account credentials or paid inference. The tokenizer may download
its public encoding file on first use.

Add tests for changes to reservation accounting, stream cleanup, route eligibility,
and credential isolation. Keep third-party authentication ownership in its adapter;
do not duplicate rotating refresh tokens. Never add real accounts, transcripts,
deployment addresses, or secrets as fixtures.

Keep the root example files and `piratemap/templates/` copies identical. Update
README and CHANGELOG for user-visible changes. Open a pull request describing the
problem, behavior change, and validation. Contributions are under the MIT license.
